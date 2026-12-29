"""``require_user`` — the single auth seam (auth plan §4.3).

Attached router-level in ``app/main.py`` to every router (routers are mounted
bare there today). Inside, path-based rules decide what's reachable:

- **Public:** ``/api/v1/auth/*`` (each handler decides if it needs a user),
  ``GET /api/v1/health``. ``/status`` stays guarded. App-level routes
  (``/docs``, ``/openapi.json``) never pass through router dependencies.
- **Partial-2FA sessions** (password OK, code pending) count as anonymous on
  public routes and get a uniform 401 on every data route — only the
  ``/auth/2fa/*`` + ``/auth/logout`` handlers (behind the public prefix) can
  upgrade them.
- **``AUTH_ENABLED=false``** ⇒ synthetic ``local`` owner, zero queries — the
  ~93 legacy test files (bare ASGITransport, no cookies) and ``e2e_monitor``
  keep working untouched. Auth suites flip the flag per-test.

Every request overwrites the ContextVar (identity or None), so a reused
thread/task can never leak a previous request's user into this one.

**Print token (plan §6.7):** backend Chromium renders ``/print/*`` pages whose
fetches carry no cookies. A 60 s, single-use, route/entity-scoped token —
handed out only inside the print URL — authenticates exactly that GET when no
session cookie is present. It never widens anything: scope is asserted before
the user is resolved, and a replay dies in the atomic claim.
"""

import logging

from fastapi import HTTPException, Request

from app.auth.context import clear_current_user, set_current_user
from app.auth.sessions import ACCESS_COOKIE, client_ip, client_ua
from app.auth.tokens import claim_print_token, hash_token, is_expired, verify_access_jwt
from app.auth.hashing import TWO_FACTOR_REQUIRED
from app.config import settings
from app.database import db

logger = logging.getLogger(__name__)

AUTH_PREFIX = "/api/v1/auth/"
HEALTH_PATH = "/api/v1/health"
PRINT_TOKEN_HEADER = "X-Print-Token"
PRINT_TOKEN_QUERY = "print_token"

NOT_AUTHENTICATED = "Not authenticated"

# Synthetic identity for AUTH_ENABLED=false (tests / headless runs).
LOCAL_USER: dict = {
    "user_id": "local",
    "username": "local",
    "email": "local@localhost",
    "password_hash": None,
    "role": "owner",
    "status": "active",
    "totp_enabled": False,
    "totp_secret_enc": None,
    "failed_attempts": 0,
    "locked_until": None,
    "is_completed": False,
    "created_at": None,
    "last_login_at": None,
}


def is_public(method: str, path: str) -> bool:
    return path.startswith(AUTH_PREFIX) or (method == "GET" and path == HEALTH_PATH)


async def resolve_session_user(request: Request) -> tuple[dict, dict] | None:
    """Cookie → verify JWT → session row → user.

    Returns None for anonymous/expired/revoked/rotated-out. Signature
    verification rejects forged or expired cookies before any DB hit; the
    hash lookup then enforces **strict rotation** — only the current token
    (or the previous one inside the grace window) resolves.
    """
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        return None
    claims = verify_access_jwt(token)
    if claims is None:
        return None
    session_row = await db.get_session_for_access(
        hash_token(token), grace_s=settings.auth_token_grace_s
    )
    if session_row is None or session_row["revoked_at"] or is_expired(session_row["expires_at"]):
        return None
    # The cookie's claims and the session row must agree (defense in depth:
    # a token from another session can never resolve through a hash clash).
    if claims.get("sid") != session_row["session_id"] or claims.get("sub") != session_row["user_id"]:
        return None
    user = await db.get_user_by_id(session_row["user_id"])
    if user is None or user["status"] != "active":
        return None
    return user, session_row


async def _resolve_print_token(request: Request, token: str) -> dict | None:
    """Claim the print token and map it to its (active) user, or None.

    Scope rule must mirror :func:`app.auth.tokens.append_print_tokens`:
    ``route`` = request path, ``entity`` = ``resume_id`` query (data GETs) or
    the last path segment (avatar/profile GETs).
    """
    route = request.url.path
    entity = request.query_params.get("resume_id") or route.rsplit("/", 1)[-1]
    ok, reason, payload = await claim_print_token(token, route=route, entity_id=entity)
    if not ok or payload is None:
        logger.warning(
            "print token rejected: path=%s reason=%s", route, reason
        )
        return None
    user = await db.get_user_by_id(payload["user_id"])
    if user is None or user["status"] != "active":
        return None
    return user


async def require_user(request: Request) -> dict | None:
    """Router-level guard. Returns the user (or None on public routes).

    Raises 401 with a uniform body — callers never learn whether the token,
    the user, or the session was the problem.
    """
    path = request.url.path
    # A reused task/thread can carry the *previous* request's identity (ASGI
    # servers await keep-alive requests on one task) — clear it before any
    # DB read so session resolution never runs under a stale scope (plan §6).
    clear_current_user()

    if not settings.auth_enabled:
        set_current_user(LOCAL_USER)
        return LOCAL_USER

    resolved = await resolve_session_user(request)

    # Public routes first: a partial (password-only) session is simply "not
    # signed in" there (get_optional_user), never a hard 401 — /auth/me must
    # stay readable so the 2FA page can show who is logging in.
    if is_public(request.method, path):
        set_current_user(resolved[0] if resolved else None)
        return resolved[0] if resolved else None

    # Partial (password-only) sessions: 2FA endpoints + logout on the /auth/*
    # prefix (public, handled above); everything else is data ⇒ block.
    if resolved is not None and not resolved[1]["two_fa_passed"]:
        set_current_user(None)
        raise HTTPException(status_code=401, detail=TWO_FACTOR_REQUIRED)

    if resolved is None:
        # Cookie-less GET with a print token (PDF render) — scope-checked,
        # single-use. Anything else stays a uniform 401.
        token = request.headers.get(PRINT_TOKEN_HEADER) or request.query_params.get(
            PRINT_TOKEN_QUERY
        )
        if token and request.method == "GET":
            print_user = await _resolve_print_token(request, token)
            if print_user is not None:
                set_current_user(print_user)
                return print_user
        set_current_user(None)
        raise HTTPException(status_code=401, detail=NOT_AUTHENTICATED)

    set_current_user(resolved[0])
    return resolved[0]


async def require_full_user(request: Request) -> dict:
    """Handler-level dependency: a *complete* session is mandatory.

    For sensitive ``/auth/*`` handlers (enroll/disable/password/sessions)
    that live under the public prefix but must never run on a partial
    session or anonymously.
    """
    clear_current_user()
    if not settings.auth_enabled:
        set_current_user(LOCAL_USER)
        return LOCAL_USER
    resolved = await resolve_session_user(request)
    if resolved is None or not resolved[1]["two_fa_passed"]:
        set_current_user(None)
        raise HTTPException(status_code=401, detail=NOT_AUTHENTICATED)
    set_current_user(resolved[0])
    return resolved[0]


async def get_optional_user(request: Request) -> dict | None:
    """Resolve the session user if there is one; never raises.

    For endpoints that behave differently logged-in vs anonymous
    (``/auth/me``, Google start). Partial sessions count as "not signed in"
    here — only complete sessions are meaningful outside ``/auth/2fa/*``.
    """
    if not settings.auth_enabled:
        return LOCAL_USER
    resolved = await resolve_session_user(request)
    if resolved is None or not resolved[1]["two_fa_passed"]:
        return None
    return resolved[0]


def request_context(request: Request) -> dict:
    """Audit-event context (plan §4.4): never tokens — just ip/user-agent."""
    return {"ip": client_ip(request), "user_agent": client_ua(request)}
