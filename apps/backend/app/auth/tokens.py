"""Token minting, expiry, and the single-use claim (auth plan §4.1-4.2).

> **A self-contained token cannot mark itself used.**

So every single-use value (refresh rotation, OAuth state, recovery codes,
print tokens) carries only random value; usage state lives in a DB row and is
consumed through :func:`claim_token` — a single conditional ``UPDATE`` that
the database executes atomically (row-locked; exactly one concurrent caller
wins).

The **access token** is the exception in shape, not in spirit: an HS256 JWT
whose freshness is enforced by ``sessions.access_token_hash`` — rotation
swaps the stored hash, so an old JWT dies the moment a new one is minted.

``REUSED`` is the replay signal: callers revoke the whole family/session and
log ``auth_events=refresh_reuse``, but the **client always sees the same
generic 401**.
"""

import json
import secrets
from datetime import datetime, timedelta, timezone

from app.auth.hashing import sha256_hex
from app import crypto

ACCESS_TTL = timedelta(minutes=15)              # cookie rm_at
REFRESH_SLIDING_TTL = timedelta(days=30)        # cookie rm_rt sliding
REFRESH_ABSOLUTE_TTL = timedelta(days=90)       # hard cap from session issue
AUTH_STATE_TTL = timedelta(minutes=10)          # OAuth state / PKCE
EMAIL_VERIFY_TTL = timedelta(hours=24)          # emailed verify link (Phase 6)
PRINT_TOKEN_TTL_SECONDS = 60                    # backend-internal PDF render


def mint_token() -> str:
    """256-bit URL-safe token (access/refresh/state/print)."""
    return secrets.token_urlsafe(32)


def new_session_id() -> str:
    """32-hex identifier (session id / family id) — identifier, not a credential."""
    return secrets.token_hex(16)


def hash_token(token: str) -> str:
    """SHA-256 hex digest — what gets stored (indexed SELECT, preimage-safe)."""
    return sha256_hex(token)


def iso_in(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


def iso_after_seconds(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def is_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return True
    return expires_at <= datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Access token = HS256 JWT (plan §4.1). Identity travels in the cookie so the
# frontend middleware can verify it *locally* (no /auth/me proxy); the API
# guard still resolves the session row so revocation stays instant.
# ---------------------------------------------------------------------------

JWT_ALGORITHM = "HS256"
JWT_LEEWAY_S = 5


def mint_access_jwt(*, user_id: str, session_id: str, two_fa: bool) -> str:
    """Sign the access cookie: ``sub``/``sid``/``two_fa`` + iat/exp."""
    import jwt  # pyjwt: import late — tokens.py loads before app config

    from app.config import settings

    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": user_id,
            "sid": session_id,
            "two_fa": two_fa,
            # Unique per mint: iat/exp are second-granular, so without a jti
            # two mints inside the same second would be byte-identical.
            "jti": secrets.token_urlsafe(8),
            "iat": int(now.timestamp()),
            "exp": int((now + ACCESS_TTL).timestamp()),
        },
        settings.auth_jwt_secret,
        algorithm=JWT_ALGORITHM,
    )


def verify_access_jwt(token: str) -> dict | None:
    """Decode + verify the access cookie. Returns claims or None.

    Accepts HS256 only (algorithm-confusion safe), requires sub/sid/exp/iat,
    allows a small clock leeway. Garbage/expired/forged tokens never reach
    the database.
    """
    import jwt

    from app.config import settings

    secret = settings.auth_jwt_secret
    if not token or not secret:
        return None
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "sid", "exp", "iat"]},
            leeway=JWT_LEEWAY_S,
        )
    except jwt.InvalidTokenError:
        return None
    if not isinstance(claims.get("sub"), str) or not isinstance(claims.get("sid"), str):
        return None
    return claims


def mint_email_verify_token(user_id: str) -> str:
    """HS256 JWT that marks ``user_id``'s email as verifiable (Phase 6).

    Stateless by design: the link itself is the credential, so a second
    click is a harmless no-op (the account is already verified) instead of a
    single-use claim that would break email clients that prefetch links.
    """
    import jwt  # pyjwt: import late — tokens.py loads before app config

    from app.config import settings

    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": user_id,
            "purpose": "email_verify",
            "jti": secrets.token_urlsafe(8),
            "iat": int(now.timestamp()),
            "exp": int((now + EMAIL_VERIFY_TTL).timestamp()),
        },
        settings.auth_jwt_secret,
        algorithm=JWT_ALGORITHM,
    )


def verify_email_verify_token(token: str) -> str | None:
    """Validate an emailed verify link. Returns the ``user_id`` or None.

    Accepts HS256 only, requires sub/purpose/exp, allows clock leeway.
    Garbage/expired/forged/foreign-purpose tokens are rejected locally.
    """
    import jwt

    from app.config import settings

    secret = settings.auth_jwt_secret
    if not token or not secret:
        return None
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "purpose", "exp"]},
            leeway=JWT_LEEWAY_S,
        )
    except jwt.InvalidTokenError:
        return None
    if claims.get("purpose") != "email_verify":
        return None
    sub = claims.get("sub")
    return sub if isinstance(sub, str) else None


async def claim_token(
    table: str, column: str, value: str, *, replaced_by: str | None = None
) -> str:
    """Atomically consume a single-use row.

    Returns ``claimed | invalid | revoked | expired | reused`` — see
    ``Database.claim_row`` for the diagnosis rules (plan §4.2).
    """
    from app.database import db  # local import: tokens is imported very early

    return await db.claim_row(table, column, value, replaced_by=replaced_by)


# ---------------------------------------------------------------------------
# Print-scoped token (plan §6.7) — backend Chromium renders /print/* pages
# whose server-side fetches carry no cookies. One route-scoped, 60 s,
# single-use token rides along instead.
# ---------------------------------------------------------------------------


async def mint_print_token(*, user_id: str, route: str, entity_id: str) -> str:
    """Mint a print token bound to (user, route, entity id)."""
    from app.database import db

    token = mint_token()
    payload = crypto.encrypt(
        json.dumps({"user_id": user_id, "route": route, "entity": entity_id})
    )
    await db.create_auth_state(
        state_hash=hash_token(token),
        kind="print_token",
        user_id=user_id,
        payload_enc=payload,
        expires_at=iso_after_seconds(PRINT_TOKEN_TTL_SECONDS),
    )
    return token


async def claim_print_token(
    token: str, *, route: str, entity_id: str
) -> tuple[bool, str, dict | None]:
    """Consume a print token and assert its scope.

    Returns ``(ok, reason, payload)`` — payload only on success. ``reason`` is
    one of ``claimed | reused | expired | revoked | invalid | scope`` — callers
    log it but expose a generic 401 (no oracle, plan §4.2).
    """
    from app.database import db

    if not token:
        return False, "invalid", None
    token_hash = hash_token(token)
    result = await claim_token("auth_state", "state_hash", token_hash)
    if result != "claimed":
        return False, result, None
    row = await db.get_auth_state(token_hash)
    if row is None or row.get("kind") != "print_token" or not row.get("payload_enc"):
        return False, "invalid", None
    raw = crypto.decrypt(row["payload_enc"])
    try:
        payload = json.loads(raw) if raw else {}
    except ValueError:
        return False, "invalid", None
    if (
        payload.get("route") != route
        or payload.get("entity") != entity_id
        or payload.get("user_id") != row.get("user_id")
    ):
        return False, "scope", None
    return True, "claimed", payload


async def append_print_tokens(
    url: str, *, route: str, entity_id: str, avatar_route: str | None = None
) -> str:
    """Plan §6.7: append single-use, 60 s, route-scoped print tokens to a
    frontend ``/print/*`` URL before headless Chromium renders it.

    The print page's server-side fetches carry no cookies, so each guarded
    fetch it makes needs its own token: ``print_token`` for the data GET and
    (optionally) ``avatar_print_token`` for ``GET /api/v1/avatar/<file>``.
    No-op when auth is disabled (tests / e2e runs).
    """
    from app.auth.context import get_user_id
    from app.config import settings

    user_id = get_user_id()
    if not settings.auth_enabled or not user_id:
        return url
    token = await mint_print_token(user_id=user_id, route=route, entity_id=entity_id)
    sep = "&" if "?" in url else "?"
    url = f"{url}{sep}print_token={token}"
    if avatar_route and avatar_route.startswith("/"):
        avatar_token = await mint_print_token(
            user_id=user_id,
            route=avatar_route,
            entity_id=avatar_route.rsplit("/", 1)[-1],
        )
        url = f"{url}&avatar_print_token={avatar_token}"
    return url
