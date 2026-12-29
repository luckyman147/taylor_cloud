"""OAuth state management — DB-backed, single-use (auth plan §4.2).

Each state is a random bearer value; its SHA-256 is the primary key of an
``auth_state`` row (``kind='mcp_oauth'``) that also carries the encrypted
PKCE verifier, ownership (user + server), and a 10-minute expiry.

> **A self-contained token cannot mark itself used.**

The old implementation kept usage state *inside* the encrypted blob and
``mark_state_used`` flipped a copy it never persisted — the replay check at
line 116 could therefore never fire (plan §4.2 proof). Usage now lives in
the DB row and is consumed atomically by ``validate_oauth_state`` itself
(conditional UPDATE; exactly one concurrent caller wins).
"""

from __future__ import annotations

import json
import logging
import secrets
from dataclasses import dataclass

from app.auth.hashing import sha256_hex
from app.auth.tokens import iso_after_seconds
from app.crypto import decrypt, encrypt

logger = logging.getLogger(__name__)

# State expires after 10 minutes
STATE_EXPIRY_SECONDS = 600


@dataclass
class OAuthState:
    """Validated OAuth state from the callback."""

    state_id: str
    user_id: str
    server_id: str
    code_verifier: str
    redirect_uri: str
    created_at: float
    used: bool = True  # always consumed by the time this object exists


async def generate_oauth_state(
    user_id: str,
    server_id: str,
    code_verifier: str,
    redirect_uri: str,
) -> str:
    """Mint a single-use OAuth state and persist its row.

    Returns the raw state string (goes into the provider redirect URL only).
    """
    from app.database import db

    state = secrets.token_urlsafe(32)
    payload = {
        "state_id": secrets.token_hex(16),
        "user_id": user_id,
        "server_id": server_id,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
    }
    await db.create_auth_state(
        state_hash=sha256_hex(state),
        kind="mcp_oauth",
        user_id=user_id,
        server_id=server_id,
        payload_enc=encrypt(json.dumps(payload)),
        expires_at=iso_after_seconds(STATE_EXPIRY_SECONDS),
    )
    return state


async def validate_oauth_state(
    state: str,
    expected_user_id: str,
    expected_server_id: str,
) -> OAuthState | str:
    """Atomically consume a state, then validate ownership + payload.

    The claim happens FIRST (single-use, plan §4.2): a replay returns an
    error even if every other field would still check out. Returns an
    :class:`OAuthState` on success, or an error message string.
    """
    from app.database import db

    if not state:
        return "State is required"
    state_hash = sha256_hex(state)

    claim = await db.claim_auth_state(state_hash)
    if claim != "claimed":
        return {
            "reused": "State has already been used",
            "expired": "State has expired (max 10 minutes)",
            "revoked": "State has been revoked",
        }.get(claim, "State not found")

    row = await db.get_auth_state(state_hash)
    if row is None or row.get("kind") != "mcp_oauth" or not row.get("payload_enc"):
        return "State not found"

    try:
        data = json.loads(decrypt(row["payload_enc"]) or "{}")
    except Exception as e:  # noqa: BLE001 - malformed payload must not 500
        return f"Invalid state format: {e}"

    if data.get("user_id") != expected_user_id:
        logger.warning(
            "OAuth state user mismatch: expected %s, got %s",
            expected_user_id, data.get("user_id"),
        )
        return "State belongs to a different user"

    if data.get("server_id") != expected_server_id:
        logger.warning(
            "OAuth state server mismatch: expected %s, got %s",
            expected_server_id, data.get("server_id"),
        )
        return "State belongs to a different server"

    return OAuthState(
        state_id=data["state_id"],
        user_id=data["user_id"],
        server_id=data["server_id"],
        code_verifier=data["code_verifier"],
        redirect_uri=data["redirect_uri"],
        created_at=0.0,  # expiry enforced by the auth_state row, not the payload
        used=True,
    )
