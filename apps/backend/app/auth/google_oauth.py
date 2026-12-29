"""Google OAuth login — PKCE, single-use state (auth plan §3.2).

Flow: ``GET /auth/google/start`` mints ``state`` + a PKCE verifier, stores
them in the shared ``auth_state`` table (10 min TTL) and sets a
``SameSite=Lax`` state cookie so the top-level callback carries it → redirect
to Google → ``GET /auth/google/callback`` **claims the state first**
(single-use, before any code exchange), then exchanges the code.

Identity: ``identities`` row ``(provider='google', provider_subject)``
UNIQUE. First login auto-provisions a user (casefolded email, password
NULL); later logins link by provider+subject. An email collision with an
existing local account never silently takes over — the user must sign in
with their password first (linking UI is Phase 4), so the callback returns
the user to login with an explanatory error.

Google logins skip TOTP (Google asserts its own 2FA, plan §3.2 policy).
"""

import base64
import hashlib
import json
import re
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import Request, Response
from fastapi.responses import RedirectResponse

from app import crypto
from app.auth.sessions import issue_session, set_auth_cookies, set_last_login_cookie
from app.auth.tokens import AUTH_STATE_TTL, hash_token, iso_in, mint_token
from app.config import settings
from app.database import db

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
STATE_COOKIE = "rm_oauth_state"
PROVIDER = "google"

_USERNAME_OK = re.compile(r"^[a-z0-9_]{3,32}$")


def enabled() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def _redirect_uri(request: Request) -> str:
    """Callback URL exactly as the browser will see it.

    Behind the Next.js proxy the backend only sees ``Host: 127.0.0.1:8300``
    (the proxy runs with ``changeOrigin``) while the browser's origin arrives
    in ``x-forwarded-host``. Preferring that header keeps the callback on the
    frontend origin, so the session cookies land on the host the app runs on.
    """
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    host = host.split(",")[0].strip()
    if not host:
        return str(request.base_url).rstrip("/") + "/api/v1/auth/google/callback"
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{proto}://{host}/api/v1/auth/google/callback"


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _state_cookie(response: Response, state: str) -> None:
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=int(AUTH_STATE_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=bool(settings.auth_cookie_secure),
        path="/",
    )


def _frontend_error(frontend: str, code: str) -> RedirectResponse:
    return RedirectResponse(f"{frontend}/login?error={code}")


async def start_login(request: Request) -> RedirectResponse:
    """Mint state + PKCE row, set the state cookie, return the Google URL."""
    state = mint_token()
    verifier = secrets.token_urlsafe(64)  # 512-bit verifier
    await db.create_auth_state(
        state_hash=hash_token(state),
        kind="google_login",
        payload_enc=crypto.encrypt(json.dumps({"verifier": verifier})),
        expires_at=iso_in(AUTH_STATE_TTL),
    )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    redirect = RedirectResponse(f"{GOOGLE_AUTH_URL}?{urlencode(params)}")
    _state_cookie(redirect, state)
    return redirect


async def _exchange_code(request: Request, code: str, verifier: str) -> dict:
    """Exchange the authorization code + PKCE verifier for tokens, fetch userinfo."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": _redirect_uri(request),
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
        token_resp.raise_for_status()
        tokens = token_resp.json()
        userinfo_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            timeout=15.0,
        )
        userinfo_resp.raise_for_status()
        return userinfo_resp.json()


def _username_from_email(email: str) -> str:
    """A valid local username derived from the email local-part."""
    local = email.split("@", 1)[0]
    local = re.sub(r"[^a-z0-9_]", "", local.casefold())
    if len(local) < 3:
        local = f"user_{local}" if local else "user"
    return local[:32]


async def finish_login(request: Request) -> RedirectResponse:
    """Callback: claim state → exchange → provision/link → session cookies.

    Returns a redirect to the frontend (``/`` on success, ``/login?error=…``
    on failure).
    """
    frontend = settings.frontend_url.rstrip("/")

    state = request.query_params.get("state", "")
    code = request.query_params.get("code", "")
    cookie_state = request.cookies.get(STATE_COOKIE, "")
    if not state or not code or not cookie_state or not secrets.compare_digest(state, cookie_state):
        return _frontend_error(frontend, "google_invalid_state")

    # Single-use claim BEFORE the code exchange (plan §4.2) — a replay can
    # never reach Google with a live code.
    claim = await db.claim_auth_state(hash_token(state))
    if claim != "claimed":
        return _frontend_error(frontend, "google_invalid_state")

    row = await db.get_auth_state(hash_token(state))
    if row is None or row.get("kind") != "google_login" or not row.get("payload_enc"):
        return _frontend_error(frontend, "google_invalid_state")
    try:
        payload = json.loads(crypto.decrypt(row["payload_enc"]) or "{}")
        verifier = payload["verifier"]
    except (ValueError, KeyError):
        return _frontend_error(frontend, "google_invalid_state")

    try:
        userinfo = await _exchange_code(request, code, verifier)
    except (httpx.HTTPError, KeyError):
        return _frontend_error(frontend, "google_exchange_failed")

    subject = str(userinfo.get("sub") or "")
    email = str(userinfo.get("email") or "").strip().casefold()
    if not subject or not email or not userinfo.get("email_verified", True):
        return _frontend_error(frontend, "google_no_email")

    identity = await db.get_identity(PROVIDER, subject)
    user = None
    if identity is not None:
        user = await db.get_user_by_id(identity["user_id"])
    if user is None:
        user = await db.get_user_by_email(email)
        if user is None:
            base = _username_from_email(email)
        try:
            user = await db.create_user(email=email, username=base, password_hash=None, role="member")
        except ValueError:
            # Username local-part collision (bob@x vs bob@y): suffix retry.
            try:
                user = await db.create_user(
                    email=email,
                    username=f"{base[:24]}_{secrets.token_hex(2)}",
                    password_hash=None,
                    role="member",
                )
            except ValueError:
                return _frontend_error(frontend, "google_provision_failed")
    if identity is None:
        try:
            await db.create_identity(user["user_id"], PROVIDER, subject, email)
        except ValueError:
            pass  # raced with another callback; the row now exists
        await db.record_auth_event("oauth_link", user_id=user["user_id"], detail=PROVIDER)

    access, refresh, _session_id = await issue_session(
        user, request, two_fa_passed=True, with_refresh=True
    )
    # Login-time redirect rule: profile already completed -> dashboard,
    # anything else -> the complete-profile wizard (never the bare landing
    # page). `is_completed` is the single source of truth; the resume-owner
    # backfill stamps it at boot.
    done = bool(user.get("is_completed"))
    landing = "/dashboard" if done else "/onboarding"
    redirect = RedirectResponse(f"{frontend}{landing}")
    set_auth_cookies(redirect, access=access, refresh=refresh)
    set_last_login_cookie(redirect, "google")
    _state_cookie_cleanup(redirect)
    await db.record_login_success(user["user_id"])
    await db.record_auth_event("login", user_id=user["user_id"], detail="google")
    return redirect


def _state_cookie_cleanup(response: Response) -> None:
    response.delete_cookie(
        STATE_COOKIE,
        httponly=True,
        samesite="lax",
        secure=bool(settings.auth_cookie_secure),
        path="/",
    )
