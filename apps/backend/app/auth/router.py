"""``/api/v1/auth/*`` endpoints (auth plan §8).

Design rules baked in here:
- **Uniform failures** — wrong password, unknown identifier, bad TOTP all
  return the same 401 body; rate limits return 429 + ``Retry-After``.
- **No account-existence oracle** — attempt counters fire for unknown
  identifiers too, and unknown identifiers still pay an argon2 verify
  (against a dummy hash) so timing matches.
- **Tokens never touch JSON bodies** — sessions arrive exclusively via
  ``Set-Cookie`` (refresh responses are cookie-only).
- **Audit** — every security-relevant transition writes ``auth_events``.
"""

import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app import crypto
from app.auth import rate_limit
from app.auth.deps import (
    LOCAL_USER,
    get_optional_user,
    request_context,
    resolve_session_user,
    require_full_user,
)
from app.auth.google_oauth import enabled as google_enabled
from app.auth.google_oauth import finish_login as google_finish_login, start_login as google_start_login
from app.auth import github_oauth, linkedin_oauth
from app.auth.hashing import (
    INVALID_CREDENTIALS,
    RATE_LIMITED,
    INVALID_2FA,
    hash_password,
    needs_rehash,
    sha256_hex,
    verify_password,
)
from app.auth.schemas import (
    AuthUserResponse,
    ChangePasswordRequest,
    EmailVerifyRequest,
    LoginRequest,
    LoginResponse,
    RecoveryRegenerateRequest,
    RegisterRequest,
    ResendVerificationRequest,
    TwoFaActivateRequest,
    TwoFaDisableRequest,
    TwoFaEnrollRequest,
    TwoFaVerifyRequest,
    VerifyPasswordRequest,
)
from app.auth.sessions import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    client_ip,
    client_ua,
    clear_auth_cookies,
    complete_two_fa,
    issue_session,
    public_user,
    refresh_expiry_for,
    set_auth_cookies,
    set_last_login_cookie,
)
from app.auth.totp import (
    generate_recovery_codes,
    generate_secret,
    normalize_recovery_code,
    otpauth_uri,
    verify_totp,
)
from app.auth.tokens import (
    ACCESS_TTL,
    REFRESH_ABSOLUTE_TTL,
    claim_token,
    hash_token,
    is_expired,
    iso_in,
    mint_access_jwt,
    mint_token,
    verify_access_jwt,
    verify_email_verify_token,
)
from app.auth.verification import platform_smtp_configured, send_verification_email
from app.config import settings
from app.database import db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Auth"])

_USERNAME_OK_HINT = "username must match ^[a-z0-9_]{3,32}$"

# Cached dummy hash: unknown identifiers still pay one argon2 verify so the
# response time matches a real (wrong) password.
_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    return _DUMMY_HASH


def _rate_gate(scope: str, key: str, limit: int, window_s: int, request: Request) -> None:
    allowed, retry_after = rate_limit.register_attempt(scope, key, limit, window_s)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=RATE_LIMITED,
            headers={"Retry-After": str(retry_after)},
        )


async def _require_full(request: Request) -> tuple[dict, dict]:
    """Handler-side full-session check (user, session_row).

    AUTH off ⇒ the synthetic local identity with a synthetic session row, so
    handlers that unpack ``session_row`` keep working for legacy/e2e runs.
    """
    if not settings.auth_enabled:
        return LOCAL_USER, {
            "session_id": "local",
            "family_id": "local",
            "two_fa_passed": True,
        }
    resolved = await resolve_session_user(request)
    if resolved is None or not resolved[1]["two_fa_passed"]:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return resolved


def _auth_user(user: dict) -> AuthUserResponse:
    return AuthUserResponse(**public_user(user))


async def _record_failure(
    user: dict | None, request: Request, detail: str, *, audit_event: str = "login_failed"
) -> None:
    ctx = request_context(request)
    if user is None:
        await db.record_auth_event(audit_event, detail=detail, **ctx)
        return
    count = await db.record_login_failure(user["user_id"])
    locked_until = rate_limit.lockout_until(count)
    if locked_until is not None:
        await db.update_user(user["user_id"], locked_until=locked_until)
        await db.record_auth_event("lockout", user_id=user["user_id"], detail=str(count), **ctx)
    await db.record_auth_event(audit_event, user_id=user["user_id"], detail=detail, **ctx)


def _raise_locked(locked_until: str | None) -> None:
    retry = rate_limit.locked_for_seconds(locked_until)
    raise HTTPException(
        status_code=429,
        detail=RATE_LIMITED,
        headers={"Retry-After": str(retry)},
    )


# ---------------------------------------------------------------------------
# Register / login / session lifecycle
# ---------------------------------------------------------------------------


@router.post("/auth/register")
async def register(payload: RegisterRequest, request: Request, response: Response) -> dict:
    """Create an account and sign in immediately (full session — no 2FA yet).

    With a platform SMTP configured (owner settings, plan §6) the account
    starts *unverified*: no cookies are issued and login stays closed until
    POST /auth/verify-email consumes the emailed link. Without SMTP nothing
    gates — the app never locks operators out of signups.
    """
    _rate_gate("register_ip", client_ip(request) or "unknown",
               rate_limit.REGISTER_IP_LIMIT, rate_limit.REGISTER_WINDOW_S, request)

    password_hash = hash_password(payload.password)
    email = str(payload.email).strip().casefold()
    try:
        # First account ever becomes the owner if boot backfill didn't run
        # (tests / fresh DBs); everyone after that is a member.
        role = "owner" if await db.count_users() == 0 else "member"
        user = await db.create_user(
            email=email, username=payload.username, password_hash=password_hash, role=role
        )
    except ValueError:
        raise HTTPException(status_code=409, detail="Account already exists") from None

    # Isolated settings store from day one: an empty row means the new
    # account reads env defaults, never the legacy config.json snapshot
    # (auth plan §7).
    await db.put_user_settings(user["user_id"], {})

    ctx = request_context(request)
    if settings.auth_enabled and await platform_smtp_configured():
        # Unverified: no session, no login event — the account wakes up at
        # /auth/verify-email. Best-effort send; resend covers SMTP hiccups.
        await send_verification_email(user)
        await db.record_auth_event(
            "register", user_id=user["user_id"], detail="unverified", **ctx
        )
        return {"user": _auth_user(user), "requires_verification": True}

    await db.update_user(user["user_id"], email_verified_at=iso_in(timedelta(0)))
    await db.record_auth_event("register", user_id=user["user_id"], detail="verified", **ctx)

    access, refresh, _sid = await issue_session(user, request, two_fa_passed=True, with_refresh=True)
    set_auth_cookies(response, access=access, refresh=refresh)
    await db.record_login_success(user["user_id"])
    await db.record_auth_event("login", user_id=user["user_id"], detail="password", **ctx)
    return {"user": _auth_user(user), "requires_verification": False}


@router.post("/auth/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request, response: Response) -> LoginResponse:
    """Password login → full session, or a partial session when 2FA is on."""
    ident = payload.identifier.strip().casefold()
    ip_key = client_ip(request) or "unknown"
    _rate_gate("login_ip", ip_key, rate_limit.LOGIN_IP_LIMIT, rate_limit.LOGIN_WINDOW_S, request)
    # Unknown identifiers hit the same account window (no existence oracle).
    _rate_gate("login_id", ident, rate_limit.LOGIN_ACCOUNT_LIMIT, rate_limit.LOGIN_WINDOW_S, request)

    user = await db.find_login_user(ident)
    if user is None:
        verify_password(_dummy_hash(), payload.password)  # timing equalization
        await _record_failure(None, request, "unknown_identifier")
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)

    if rate_limit.is_locked(user["locked_until"]):
        _raise_locked(user["locked_until"])

    if not user["password_hash"] or not verify_password(user["password_hash"], payload.password):
        await _record_failure(user, request, "bad_password")
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)

    # Password OK. Unverified + platform SMTP on → no session (plan §6).
    # After the password check so it can't become an existence oracle, and
    # outside the failure counters — the credentials were correct.
    if (
        settings.auth_enabled
        and not user.get("email_verified_at")
        and await platform_smtp_configured()
    ):
        raise HTTPException(status_code=403, detail={"code": "requires_verification"})

    if user["totp_enabled"]:
        access, _refresh, _sid = await issue_session(
            user, request, two_fa_passed=False, with_refresh=False
        )
        set_auth_cookies(response, access=access)
        return LoginResponse(two_fa_required=True, user=_auth_user(user))

    access, refresh, _sid = await issue_session(
        user, request, two_fa_passed=True, with_refresh=True
    )
    set_auth_cookies(response, access=access, refresh=refresh)
    set_last_login_cookie(response, "password")
    if user["password_hash"] and needs_rehash(user["password_hash"]):
        await db.update_user(user["user_id"], password_hash=hash_password(payload.password))
    await db.record_login_success(user["user_id"])
    rate_limit.reset_attempts("login_id", ident)
    await db.record_auth_event("login", user_id=user["user_id"], detail="password", **request_context(request))
    return LoginResponse(two_fa_required=False, user=_auth_user(user))


@router.post("/auth/verify-email")
async def verify_email(payload: EmailVerifyRequest, request: Request) -> dict:
    """Consume an emailed verification link → mark the account verified.

    Public (deps exempts all ``/api/v1/auth/*``), stateless-token,
    idempotent — clicking twice on an already-verified account still
    returns success (email clients prefetch links; plan §6).
    """
    _rate_gate("verify_ip", client_ip(request) or "unknown",
               rate_limit.VERIFY_IP_LIMIT, rate_limit.VERIFY_WINDOW_S, request)
    user_id = verify_email_verify_token(payload.token)
    user = await db.get_user_by_id(user_id) if user_id else None
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid or expired verification link")
    if not user.get("email_verified_at"):
        await db.update_user(user_id, email_verified_at=iso_in(timedelta(0)))
        await db.record_auth_event("email_verify", user_id=user_id, **request_context(request))
    return {"verified": True}


@router.post("/auth/resend-verification")
async def resend_verification(payload: ResendVerificationRequest, request: Request) -> dict:
    """Re-send the verification email. Always ``{"sent": true}`` — the
    response never reveals whether the address exists or is verified."""
    ip_key = client_ip(request) or "unknown"
    _rate_gate("resend_ip", ip_key, rate_limit.RESEND_IP_LIMIT, rate_limit.RESEND_WINDOW_S, request)
    ident = str(payload.email).strip().casefold()
    _rate_gate("resend_id", ident, rate_limit.RESEND_ACCOUNT_LIMIT, rate_limit.RESEND_WINDOW_S, request)
    user = await db.get_user_by_email(ident)
    if (
        user is not None
        and settings.auth_enabled
        and not user.get("email_verified_at")
        and await platform_smtp_configured()
    ):
        await send_verification_email(user)
        await db.record_auth_event(
            "email_resend", user_id=user["user_id"], **request_context(request)
        )
    return {"sent": True}


@router.post("/auth/2fa/verify")
async def two_fa_verify(payload: TwoFaVerifyRequest, request: Request, response: Response) -> dict:
    """Complete a partial session with a TOTP code or a recovery code."""
    resolved = await resolve_session_user(request)
    if resolved is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user, session_row = resolved
    if session_row["two_fa_passed"]:
        return {"user": _auth_user(user)}  # already complete — idempotent

    ctx = request_context(request)
    _rate_gate("2fa_id", user["user_id"], rate_limit.LOGIN_ACCOUNT_LIMIT, rate_limit.LOGIN_WINDOW_S, request)

    ok = False
    secret = crypto.decrypt_for_user(user["user_id"], user.get("totp_secret_enc") or "")
    if secret:
        ok = verify_totp(secret, payload.code)
    if not ok:
        # Recovery path shares the login attempt limiter (plan §3.3).
        normalized = normalize_recovery_code(payload.code)
        if len(normalized) == 12:
            claim = await db.claim_recovery_code(sha256_hex(normalized))
            ok = claim == "claimed"
            if claim == "reused":
                await db.record_auth_event("2fa_fail", user_id=user["user_id"],
                                           detail="recovery_reused", **ctx)

    if not ok:
        await _record_failure(user, request, "bad_code", audit_event="2fa_fail")
        raise HTTPException(status_code=401, detail=INVALID_2FA)

    upgraded = await complete_two_fa(session_row["session_id"], user)
    if upgraded is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    access, refresh = upgraded
    set_auth_cookies(response, access=access, refresh=refresh)
    set_last_login_cookie(response, "password")
    await db.record_login_success(user["user_id"])
    rate_limit.reset_attempts("2fa_id", user["user_id"])
    await db.record_auth_event("2fa_ok", user_id=user["user_id"], **ctx)
    return {"user": _auth_user(user)}


@router.post("/auth/refresh")
async def refresh(request: Request, response: Response) -> dict:
    """Rotate the refresh token; a *consumed* token means theft ⇒ family revoke."""
    ip_key = client_ip(request) or "unknown"
    _rate_gate("refresh_ip", ip_key, rate_limit.REFRESH_IP_LIMIT, rate_limit.REFRESH_WINDOW_S, request)

    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token_hash = hash_token(token)
    existing = await db.get_refresh_token(token_hash)

    new_refresh = mint_token()
    result = await claim_token(
        "refresh_tokens", "token_hash", token_hash, replaced_by=hash_token(new_refresh)
    )
    if result == "reused":
        # Plan §4.2: revoke the whole family, log it, generic 401 to the client.
        if existing is not None:
            await db.revoke_family(existing["family_id"])
        await db.record_auth_event(
            "refresh_reuse",
            user_id=existing["user_id"] if existing else None,
            **request_context(request),
        )
        raise HTTPException(status_code=401, detail="Not authenticated")
    if result != "claimed" or existing is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session_row = await db.get_session(existing["session_id"])
    if (
        session_row is None
        or session_row["revoked_at"]
        or not session_row["two_fa_passed"]
        or session_row["family_id"] != existing["family_id"]
    ):
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Absolute cap: no session lives past issue + 90 d, sliding or not.
    issued = datetime.fromisoformat(session_row["issued_at"])
    if issued + REFRESH_ABSOLUTE_TTL <= datetime.now(timezone.utc):
        await db.revoke_family(existing["family_id"])
        raise HTTPException(status_code=401, detail="Not authenticated")

    user = await db.get_user_by_id(existing["user_id"])
    if user is None or user["status"] != "active":
        raise HTTPException(status_code=401, detail="Not authenticated")

    new_access = mint_access_jwt(
        user_id=existing["user_id"], session_id=existing["session_id"], two_fa=True
    )
    await db.rotate_session_access(
        existing["session_id"], hash_token(new_access), iso_in(ACCESS_TTL)
    )
    await db.create_refresh_token(
        token_hash=hash_token(new_refresh),
        session_id=existing["session_id"],
        family_id=existing["family_id"],
        user_id=existing["user_id"],
        expires_at=refresh_expiry_for(session_row["issued_at"]),
    )
    set_auth_cookies(response, access=new_access, refresh=new_refresh)
    return {}  # cookie-only response — no token in the body (plan §4.1)


@router.post("/auth/rotate")
async def rotate_access(request: Request, response: Response) -> dict:
    """Strict access-token rotation (plan §4.1-§4.2).

    Called by the frontend middleware on gated navigations: the presented
    token is replaced — ``sessions.access_token_hash`` now points at the new
    JWT, so the old one dies immediately (except for the short grace window
    that keeps in-flight requests alive). Set-Cookie only, like refresh.
    """
    access = request.cookies.get(ACCESS_COOKIE)
    if not access or not request.cookies.get(REFRESH_COOKIE):
        # Both cookies are mandatory: a bare access token must not be able
        # to renew itself (theft amplification).
        raise HTTPException(status_code=401, detail="Not authenticated")

    claims = verify_access_jwt(access)
    if claims is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session_row = await db.get_session_for_access(
        hash_token(access), grace_s=settings.auth_token_grace_s
    )
    if (
        session_row is None
        or session_row["revoked_at"]
        or is_expired(session_row["expires_at"])
        or not session_row["two_fa_passed"]
    ):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if (
        claims.get("sid") != session_row["session_id"]
        or claims.get("sub") != session_row["user_id"]
    ):
        raise HTTPException(status_code=401, detail="Not authenticated")

    user = await db.get_user_by_id(session_row["user_id"])
    if user is None or user["status"] != "active":
        raise HTTPException(status_code=401, detail="Not authenticated")

    new_access = mint_access_jwt(
        user_id=user["user_id"], session_id=session_row["session_id"], two_fa=True
    )
    if not await db.rotate_session_access(
        session_row["session_id"], hash_token(new_access), iso_in(ACCESS_TTL)
    ):
        raise HTTPException(status_code=401, detail="Not authenticated")
    set_auth_cookies(response, access=new_access)
    return {}


@router.post("/auth/logout")
async def logout(request: Request, response: Response) -> dict:
    """Revoke this session's family and clear cookies (works from a partial session too)."""
    resolved = await resolve_session_user(request)
    if resolved is not None:
        _user, session_row = resolved
        await db.revoke_family(session_row["family_id"])
        await db.record_auth_event(
            "session_revoke", user_id=_user["user_id"], detail="logout",
            **request_context(request),
        )
    clear_auth_cookies(response)
    return {"ok": True}


@router.get("/auth/me")
async def me(user: dict | None = Depends(get_optional_user)) -> dict:
    """Current profile. ``auth_enabled=false`` reports the synthetic local user.

    ``google_enabled`` lets the login page decide whether to render the
    Google button without a second round-trip. ``has_resume`` drives the
    onboarding redirect rules (resume owners skip the wizard).
    """
    has_resume = False
    if user:
        has_resume = await db.user_has_resume(user["user_id"])
    return {
        "auth_enabled": settings.auth_enabled,
        "google_enabled": google_enabled(),
        "github_enabled": github_oauth.enabled(),
        "linkedin_enabled": linkedin_oauth.enabled(),
        "user": _auth_user(user) if user else None,
        "has_resume": has_resume,
    }


@router.post("/auth/onboarding/complete")
async def onboarding_complete(
    request: Request, user: dict = Depends(require_full_user)
) -> dict:
    """Mark the profile/onboarding wizard finished (plan §6 feature).

    Called when the user finishes or skips `/onboarding`; idempotent — an
    already-complete account gets no duplicate audit row.
    """
    ctx = request_context(request)
    if not user.get("is_completed"):
        await db.update_user(user["user_id"], is_completed=True)
        await db.record_auth_event(
            "onboarding_complete", user_id=user["user_id"], **ctx
        )
        user = {**user, "is_completed": True}
    return {"ok": True, "user": _auth_user(user)}


# ---------------------------------------------------------------------------
# 2FA lifecycle (Google Authenticator / TOTP)
# ---------------------------------------------------------------------------


@router.post("/auth/2fa/enroll")
async def two_fa_enroll(
    request: Request,
    payload: TwoFaEnrollRequest | None = None,
    user: dict = Depends(require_full_user),
) -> dict:
    """Return a pending TOTP secret (plan §3.3: rendered client-side as QR).

    Idempotent while pending: a refresh or re-click returns the SAME secret so
    an already-scanned QR keeps working. ``{"force": true}`` rotates it (the
    "start over" path) — old authenticator entries must be deleted then.
    """
    if user["totp_enabled"]:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    force = payload.force if payload else False

    secret = None
    if not force and user.get("totp_secret_enc"):
        secret = crypto.decrypt_for_user(user["user_id"], user["totp_secret_enc"])
        if secret:
            await db.record_auth_event("2fa_enroll", user_id=user["user_id"],
                                       detail="resent", **request_context(request))
            return {"secret": secret, "uri": otpauth_uri(secret, user["email"])}

    # First enrollment, a forced rotation, or an undecryptable stale row.
    secret = generate_secret()
    await db.update_user(
        user["user_id"], totp_secret_enc=crypto.encrypt_for_user(user["user_id"], secret)
    )
    await db.record_auth_event(
        "2fa_enroll", user_id=user["user_id"],
        detail="restarted" if (force and user.get("totp_secret_enc")) else "pending",
        **request_context(request),
    )
    return {"secret": secret, "uri": otpauth_uri(secret, user["email"])}


@router.post("/auth/2fa/activate")
async def two_fa_activate(
    payload: TwoFaActivateRequest, request: Request, user: dict = Depends(require_full_user)
) -> dict:
    """Verify the first code → enable TOTP → return 10 display-once recovery codes."""
    if user["totp_enabled"]:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    secret = crypto.decrypt_for_user(user["user_id"], user.get("totp_secret_enc") or "")
    if not secret:
        # Audit distinguishes a lost/stale secret from a wrong code — the
        # HTTP response stays uniform either way (backend rule).
        await _record_failure(user, request, "no_secret", audit_event="2fa_fail")
        raise HTTPException(status_code=401, detail=INVALID_2FA)
    if not verify_totp(secret, payload.code):
        await _record_failure(user, request, "bad_code", audit_event="2fa_fail")
        raise HTTPException(status_code=401, detail=INVALID_2FA)

    codes = generate_recovery_codes()
    await db.replace_recovery_codes(user["user_id"], [sha256_hex(normalize_recovery_code(c)) for c in codes])
    await db.update_user(user["user_id"], totp_enabled=True, failed_attempts=0, locked_until=None)
    await db.record_auth_event("2fa_enroll", user_id=user["user_id"], detail="activated",
                               **request_context(request))
    return {"codes": codes}


@router.post("/auth/2fa/disable")
async def two_fa_disable(
    payload: TwoFaDisableRequest, request: Request, user: dict = Depends(require_full_user)
) -> dict:
    """Turn off 2FA: requires password + current code (plan §3.3)."""
    if not user["totp_enabled"]:
        raise HTTPException(status_code=409, detail="Two-factor authentication is not enabled")
    if not user["password_hash"] or not verify_password(user["password_hash"], payload.password):
        await _record_failure(user, request, "bad_password")
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)
    secret = crypto.decrypt_for_user(user["user_id"], user.get("totp_secret_enc") or "")
    if not secret or not verify_totp(secret, payload.code):
        await _record_failure(user, request, "bad_code", audit_event="2fa_fail")
        raise HTTPException(status_code=401, detail=INVALID_2FA)

    await db.update_user(user["user_id"], totp_enabled=False, totp_secret_enc=None)
    await db.replace_recovery_codes(user["user_id"], [])
    await db.record_auth_event("2fa_disable", user_id=user["user_id"], **request_context(request))
    return {"ok": True}


@router.get("/auth/2fa/recovery-codes")
async def two_fa_recovery_codes(user: dict = Depends(require_full_user)) -> dict:
    """Codes are display-once — only the remaining count is ever returned."""
    if not user["totp_enabled"]:
        raise HTTPException(status_code=409, detail="Two-factor authentication is not enabled")
    return {"remaining": await db.count_unused_recovery_codes(user["user_id"])}


@router.post("/auth/2fa/recovery-codes/regenerate")
async def two_fa_recovery_regenerate(
    payload: RecoveryRegenerateRequest, request: Request, user: dict = Depends(require_full_user)
) -> dict:
    """Invalidate the old set and issue a new one (password + TOTP required)."""
    if not user["totp_enabled"]:
        raise HTTPException(status_code=409, detail="Two-factor authentication is not enabled")
    if not user["password_hash"] or not verify_password(user["password_hash"], payload.password):
        await _record_failure(user, request, "bad_password")
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)
    secret = crypto.decrypt_for_user(user["user_id"], user.get("totp_secret_enc") or "")
    if not secret or not verify_totp(secret, payload.code):
        await _record_failure(user, request, "bad_code", audit_event="2fa_fail")
        raise HTTPException(status_code=401, detail=INVALID_2FA)

    codes = generate_recovery_codes()
    await db.replace_recovery_codes(user["user_id"], [sha256_hex(normalize_recovery_code(c)) for c in codes])
    await db.record_auth_event("2fa_enroll", user_id=user["user_id"],
                               detail="recovery_codes_regenerated", **request_context(request))
    return {"codes": codes}


# ---------------------------------------------------------------------------
# Password + sessions
# ---------------------------------------------------------------------------


def _validate_password_complexity(pwd: str) -> None:
    if len(pwd) < 12:
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters")
    has_upper = bool(re.search(r"[A-Z]", pwd))
    has_lower = bool(re.search(r"[a-z]", pwd))
    has_digit = bool(re.search(r"[0-9]", pwd))
    has_symbol = bool(re.search(r"[^A-Za-z0-9]", pwd))
    if not (has_upper and has_lower and has_digit and has_symbol):
        raise HTTPException(status_code=400, detail="Password must contain uppercase, lowercase, number, and symbol")


@router.post("/auth/password/verify")
async def verify_current_password(
    payload: VerifyPasswordRequest, user: dict = Depends(require_full_user)
) -> dict:
    """Pre-flight check if the provided current password is valid."""
    if not user.get("password_hash"):
        return {"valid": False, "has_password": False}
    valid = verify_password(user["password_hash"], payload.password)
    return {"valid": valid, "has_password": True}


@router.post("/auth/password")
async def change_password(
    payload: ChangePasswordRequest, request: Request, user: dict = Depends(require_full_user)
) -> dict:
    """Change or set password (2FA code required when enabled) and revoke other sessions."""
    current, session_row = await _require_full(request)
    if user.get("password_hash"):
        if not payload.current_password or not verify_password(user["password_hash"], payload.current_password):
            await _record_failure(user, request, "bad_password")
            raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)
        if payload.new_password == payload.current_password:
            raise HTTPException(status_code=400, detail="New password cannot be the same as current password")

    _validate_password_complexity(payload.new_password)

    if user.get("totp_enabled"):
        secret = crypto.decrypt_for_user(user["user_id"], user.get("totp_secret_enc") or "")
        code_ok = bool(secret) and verify_totp(secret, payload.code or "")
        if not code_ok and payload.code:
            normalized = normalize_recovery_code(payload.code)
            code_ok = len(normalized) == 12 and await db.claim_recovery_code(sha256_hex(normalized)) == "claimed"
        if not code_ok:
            await _record_failure(user, request, "bad_code", audit_event="2fa_fail")
            raise HTTPException(status_code=401, detail=INVALID_2FA)

    await db.update_user(
        user["user_id"],
        password_hash=hash_password(payload.new_password),
        failed_attempts=0,
        locked_until=None,
    )
    # Device hygiene: every other session is logged out.
    await db.revoke_all_sessions_for_user(user["user_id"], except_session_id=session_row["session_id"])
    await db.record_auth_event("password_change", user_id=user["user_id"], **request_context(request))
    return {"ok": True}



@router.get("/auth/sessions")
async def list_sessions(request: Request, user: dict = Depends(require_full_user)) -> dict:
    _current, session_row = await _require_full(request)
    sessions = []
    for row in await db.list_active_sessions(user["user_id"]):
        sessions.append(
            {
                "session_id": row["session_id"],
                "issued_at": row["issued_at"],
                "expires_at": row["expires_at"],
                "ip": row["ip"],
                "user_agent": row["user_agent"],
                "two_fa_passed": row["two_fa_passed"],
                "current": row["session_id"] == session_row["session_id"],
            }
        )
    return {"sessions": sessions}


@router.delete("/auth/sessions/{session_id}")
async def revoke_session(
    session_id: str, request: Request, response: Response, user: dict = Depends(require_full_user)
) -> dict:
    _current, current_row = await _require_full(request)
    target = await db.get_session(session_id)
    if target is None or target["user_id"] != user["user_id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    await db.revoke_family(target["family_id"])
    await db.record_auth_event("session_revoke", user_id=user["user_id"], detail=session_id,
                               **request_context(request))
    if session_id == current_row["session_id"]:
        clear_auth_cookies(response)
    return {"ok": True, "was_current": session_id == current_row["session_id"]}


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------


@router.get("/auth/google/start")
async def google_start(request: Request) -> Response:
    if not google_enabled():
        raise HTTPException(status_code=404, detail="Google login is not configured")
    return await google_start_login(request)


@router.get("/auth/google/callback")
async def google_callback(request: Request) -> Response:
    if not google_enabled():
        raise HTTPException(status_code=404, detail="Google login is not configured")
    return await google_finish_login(request)


# ---------------------------------------------------------------------------
# GitHub OAuth
# ---------------------------------------------------------------------------


@router.get("/auth/github/start")
async def github_start(request: Request) -> Response:
    if not github_oauth.enabled():
        raise HTTPException(status_code=404, detail="GitHub login is not configured")
    return await github_oauth.start_login(request)


@router.get("/auth/github/callback")
async def github_callback(request: Request) -> Response:
    if not github_oauth.enabled():
        raise HTTPException(status_code=404, detail="GitHub login is not configured")
    return await github_oauth.finish_login(request)


# ---------------------------------------------------------------------------
# LinkedIn OAuth
# ---------------------------------------------------------------------------


@router.get("/auth/linkedin/start")
async def linkedin_start(request: Request) -> Response:
    if not linkedin_oauth.enabled():
        raise HTTPException(status_code=404, detail="LinkedIn login is not configured")
    return await linkedin_oauth.start_login(request)


@router.get("/auth/linkedin/callback")
async def linkedin_callback(request: Request) -> Response:
    if not linkedin_oauth.enabled():
        raise HTTPException(status_code=404, detail="LinkedIn login is not configured")
    return await linkedin_oauth.finish_login(request)


