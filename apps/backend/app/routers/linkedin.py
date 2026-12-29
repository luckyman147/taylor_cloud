"""Per-user LinkedIn MCP session (paste cookies → linkedin-mcp supervisor).

Cookie values are encrypted at rest (per-user DEK) and never returned by the
API — only presence + freshness. On save, the plaintext cookies are pushed
once to the supervisor (``PUT /admin/instances/{user}/cookies``), which
seeds the per-user auth root; the MCP adapter then connects to that user's
instance. With no supervisor configured (``LINKEDIN_MCP_BASE_URL`` empty),
saving is a local no-op stored for later.
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException

from app.auth.context import get_user_id
from app.config import settings
from app.crypto import encrypt_for_user
from app.database import db
from app.schemas.linkedin import (
    LinkedInSessionDeleteResponse,
    LinkedInSessionStatus,
    LinkedInSessionUpsert,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/linkedin", tags=["LinkedIn"])


def _require_user_id() -> str:
    user_id = get_user_id()
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user_id


def _supervisor_base() -> str:
    return settings.linkedin_mcp_base_url.rstrip("/")


def _supervisor_headers() -> dict[str, str]:
    token = settings.linkedin_mcp_admin_token
    if not token:
        raise HTTPException(status_code=503, detail="LinkedIn MCP is not configured.")
    return {"Authorization": f"Bearer {token}"}


async def _push_session(user_id: str, li_at: str, jsessionid: str) -> None:
    """Seed the supervisor with the caller's cookies. Raises on failure."""
    base = _supervisor_base()
    if not base:
        return
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.put(
            f"{base}/admin/instances/{user_id}/cookies",
            json={"li_at": li_at, "jsessionid": jsessionid},
            headers=_supervisor_headers(),
        )
    if resp.status_code >= 400:
        logger.error(
            "linkedin-mcp seed failed user=%s status=%s body=%s",
            user_id,
            resp.status_code,
            resp.text[:300],
        )
        raise HTTPException(
            status_code=502,
            detail="Could not activate the LinkedIn session on the MCP service. Try again.",
        )


async def _unlink_instance(user_id: str) -> None:
    """Best-effort removal of the user's MCP instance files."""
    base = _supervisor_base()
    if not base or not settings.linkedin_mcp_admin_token:
        return
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            await client.delete(
                f"{base}/admin/instances/{user_id}",
                headers=_supervisor_headers(),
            )
    except httpx.HTTPError as exc:
        # The DB row is the source of truth; stale files on the supervisor
        # are harmless (they get overwritten on the next save).
        logger.warning("linkedin-mcp unlink failed user=%s: %s", user_id, exc)


@router.get("/session", response_model=LinkedInSessionStatus)
async def get_session() -> LinkedInSessionStatus:
    """Whether the caller has a LinkedIn session stored (never the values)."""
    user_id = _require_user_id()
    row = await db.get_linkedin_session(user_id)
    return LinkedInSessionStatus(
        configured=row is not None,
        updated_at=(row or {}).get("updated_at"),
    )


@router.put("/session", response_model=LinkedInSessionStatus)
async def put_session(payload: LinkedInSessionUpsert) -> LinkedInSessionStatus:
    """Save (or replace) the caller's LinkedIn cookies and seed the MCP supervisor."""
    user_id = _require_user_id()
    li_at = payload.li_at.strip()
    if not li_at:
        raise HTTPException(status_code=422, detail="li_at is required.")
    jsessionid = payload.jsessionid.strip()
    # Activate on the supervisor first: if that fails nothing is stored, so
    # GET /session keeps reflecting what the MCP service can actually use.
    await _push_session(user_id, li_at, jsessionid)
    row = await db.save_linkedin_session(
        user_id,
        li_at_enc=encrypt_for_user(user_id, li_at),
        jsessionid_enc=encrypt_for_user(user_id, jsessionid) if jsessionid else None,
    )
    return LinkedInSessionStatus(configured=True, updated_at=row["updated_at"])


@router.delete("/session", response_model=LinkedInSessionDeleteResponse)
async def delete_session() -> LinkedInSessionDeleteResponse:
    """Unlink the caller's LinkedIn session (DB row + supervisor files)."""
    user_id = _require_user_id()
    removed = await db.delete_linkedin_session(user_id)
    await _unlink_instance(user_id)
    return LinkedInSessionDeleteResponse(removed=removed)
