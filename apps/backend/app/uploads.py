"""Per-user upload paths (multi-user auth plan, Phase 3 Step 4).

``AUTH_ENABLED=true`` writes land in ``uploads/{user_id}/…``; each serve
path falls back to the flat legacy layout for files the §5.5 backfill has
not moved yet. ``AUTH_ENABLED=false`` keeps the legacy flat layout
byte-for-byte (plan §10).
"""

from pathlib import Path

from app.auth.context import get_user_id
from app.config import settings


def user_uploads_dir() -> Path:
    """The upload root for the current identity.

    Auth off (or no identity in context) → the legacy flat ``uploads/``;
    auth on → ``uploads/{user_id}``, so a reset/wipe can never touch another
    account's files.
    """
    root = Path(settings.data_dir) / "uploads"
    uid = get_user_id() if settings.auth_enabled else None
    return root / uid if uid else root


def legacy_uploads_dir() -> Path:
    """The pre-multi-user flat ``uploads/`` root (serve-path fallback)."""
    return Path(settings.data_dir) / "uploads"
