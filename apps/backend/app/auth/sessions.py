"""Session lifecycle + auth cookies (auth plan §4.1, §3.1).

Two shapes:
- **Partial session** (password OK, 2FA pending): ``two_fa_passed=False``,
  access cookie only — no refresh token exists, so the browser cannot keep a
  partial session alive past 15 min. The guard lets it reach only
  ``/auth/2fa/*`` and ``/auth/logout``.
- **Full session**: access + refresh cookies. On 2FA completion the access
  token is **re-minted** (the ``two_fa`` claim flips to true and the old
  partial JWT dies in the hash swap), then a refresh token is minted.

Access tokens are HS256 JWTs signed with ``AUTH_JWT_SECRET`` — the frontend
middleware verifies them locally; ``sessions.access_token_hash`` decides which
one is currently alive (strict rotation).

Cookies: ``HttpOnly; SameSite=Lax; Path=/`` (``Secure`` when
``AUTH_COOKIE_SECURE``). Token responses are **Set-Cookie only** — no token
ever appears in a JSON body or reaches JavaScript.
"""

import logging

from fastapi import Request, Response

from app.auth.tokens import (
    ACCESS_TTL,
    REFRESH_ABSOLUTE_TTL,
    REFRESH_SLIDING_TTL,
    hash_token,
    iso_in,
    mint_access_jwt,
    mint_token,
    new_session_id,
)
from app.config import settings
from app.database import db

logger = logging.getLogger(__name__)

ACCESS_COOKIE = "rm_at"
REFRESH_COOKIE = "rm_rt"
LAST_LOGIN_COOKIE = "rm_last_login"
LAST_LOGIN_TTL_DAYS = 400

SAFE_USER_FIELDS = ("user_id", "username", "email", "role", "totp_enabled", "status", "created_at", "is_completed")


def client_ip(request: Request | None) -> str | None:
    return request.client.host if request and request.client else None


def client_ua(request: Request | None) -> str | None:
    if not request:
        return None
    ua = request.headers.get("user-agent")
    return ua[:255] if ua else None


def public_user(user: dict) -> dict:
    """Profile fields safe for HTTP responses (never password/totp secrets)."""
    data = {k: user.get(k) for k in SAFE_USER_FIELDS}
    data["has_password"] = bool(user.get("password_hash"))
    return data


def _cookie_secure() -> bool:
    return bool(settings.auth_cookie_secure)


def set_auth_cookies(response: Response, *, access: str | None = None, refresh: str | None = None) -> None:
    """Attach auth cookies (either, or both — at 2FA completion both, since
    the partial access JWT is replaced by its full-session twin)."""
    if access is not None:
        response.set_cookie(
            ACCESS_COOKIE,
            access,
            max_age=int(ACCESS_TTL.total_seconds()),
            httponly=True,
            samesite="lax",
            secure=_cookie_secure(),
            path="/",
        )
    if refresh is not None:
        response.set_cookie(
            REFRESH_COOKIE,
            refresh,
            max_age=int(REFRESH_SLIDING_TTL.total_seconds()),
            httponly=True,
            samesite="lax",
            secure=_cookie_secure(),
            path="/",
        )


def set_last_login_cookie(response: Response, method: str) -> None:
    """Remember which login method succeeded, for the login page's "last used"
    tag. Deliberately **not** HttpOnly (the frontend reads it via
    document.cookie) and deliberately not cleared on logout — it must survive
    sign-out so the next visit to /login can show it. Display hint only, never
    a security signal."""
    response.set_cookie(
        LAST_LOGIN_COOKIE,
        method,
        max_age=LAST_LOGIN_TTL_DAYS * 24 * 60 * 60,
        httponly=False,
        samesite="lax",
        secure=_cookie_secure(),
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(name, httponly=True, samesite="lax", secure=_cookie_secure(), path="/")
        response.set_cookie(name, "", max_age=0, expires="Thu, 01 Jan 1970 00:00:00 GMT", httponly=True, samesite="lax", secure=_cookie_secure(), path="/")


async def issue_session(
    user: dict,
    request: Request,
    *,
    two_fa_passed: bool,
    with_refresh: bool,
) -> tuple[str, str | None, str]:
    """Create a session row and mint tokens.

    Returns ``(access_token, refresh_token|None, session_id)``.
    """
    session_id = new_session_id()
    family_id = new_session_id()
    access = mint_access_jwt(
        user_id=user["user_id"], session_id=session_id, two_fa=two_fa_passed
    )
    refresh = mint_token() if with_refresh else None
    await db.create_session(
        session_id=session_id,
        user_id=user["user_id"],
        access_token_hash=hash_token(access),
        family_id=family_id,
        two_fa_passed=two_fa_passed,
        expires_at=iso_in(ACCESS_TTL),
        user_agent=client_ua(request),
        ip=client_ip(request),
    )
    if refresh is not None:
        await db.create_refresh_token(
            token_hash=hash_token(refresh),
            session_id=session_id,
            family_id=family_id,
            user_id=user["user_id"],
            # Sliding 30 d, never past the session's absolute cap (checked at
            # rotation against issued_at + 90 d).
            expires_at=iso_in(REFRESH_SLIDING_TTL),
        )
    return access, refresh, session_id


async def complete_two_fa(session_id: str, user: dict) -> tuple[str, str] | None:
    """CAS partial → full, re-mint the access token, first refresh token.

    The swap (``rotate_session_access``) kills the partial JWT immediately
    and stores one whose ``two_fa`` claim is true. Returns
    ``(access_token, refresh_token)``, or None when the CAS lost (already
    completed / revoked).
    """
    if not await db.upgrade_session_2fa(session_id):
        return None
    session_row = await db.get_session(session_id)
    if session_row is None:
        return None
    access = mint_access_jwt(user_id=user["user_id"], session_id=session_id, two_fa=True)
    await db.rotate_session_access(session_id, hash_token(access), iso_in(ACCESS_TTL))
    refresh = mint_token()
    await db.create_refresh_token(
        token_hash=hash_token(refresh),
        session_id=session_id,
        family_id=session_row["family_id"],
        user_id=user["user_id"],
        expires_at=iso_in(REFRESH_SLIDING_TTL),
    )
    return access, refresh


def refresh_expiry_for(issued_at: str) -> str:
    """Sliding 30 d, hard-capped at issue + 90 d absolute."""
    from datetime import datetime, timedelta, timezone

    issued = datetime.fromisoformat(issued_at)
    absolute = issued + REFRESH_ABSOLUTE_TTL
    sliding = datetime.now(timezone.utc) + REFRESH_SLIDING_TTL
    return (sliding if sliding < absolute else absolute).isoformat()
