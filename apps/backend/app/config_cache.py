"""Shared config cache used by multiple routers.

This module owns the cached read of the effective non-secret configuration
so that routers (resumes, enrichment, config) and services can share it
without importing each other.

Multi-user (auth plan §7): the effective config is the caller's
``user_settings`` row, resolved through the ``current_user_id`` ContextVar.
Anonymous / auth-disabled contexts (background jobs, startup) resolve
``None`` and read the legacy ``config.json`` snapshot instead. A user
without a settings row also falls back to that snapshot — migration
happens on their first save, which writes the full merged map into their
row.
"""

import copy
import json
import logging
import time
from typing import Any

from app.auth.context import get_user_id
from app.config import settings

logger = logging.getLogger(__name__)

# Cache state — accessed without a lock because:
# 1. The app runs single-worker uvicorn (one thread, cooperative async).
# 2. The GIL protects dict/float assignment; worst-case TOCTOU is a
#    redundant disk/DB read (benign, same source, same result).
# 3. A threading.Lock would block the event loop; an asyncio.Lock would
#    require making load_config async and changing every caller.
#
# Entries are keyed by resolved user id (``None`` = legacy / anonymous),
# so one user's invalidation never disturbs another's.
_config_cache: dict[str | None, dict[str, Any]] = {}
_config_cache_time: dict[str | None, float] = {}
_CONFIG_CACHE_TTL: float = 300.0  # 5 minutes

_UNSET: Any = object()


def _resolve_uid(user_id: Any = _UNSET) -> str | None:
    """Explicit argument > ContextVar identity > ``None`` (legacy store)."""
    if user_id is not _UNSET:
        return user_id or None
    return get_user_id() or None


def invalidate_config_cache(user_id: Any = _UNSET) -> None:
    """Invalidate the config cache for one user (or the legacy slot).

    Call this after any write to that user's settings (or config.json).
    """
    uid = _resolve_uid(user_id)
    _config_cache.pop(uid, None)
    _config_cache_time.pop(uid, None)


def _read_config_json() -> dict[str, Any]:
    """Uncached read of the legacy config.json snapshot."""
    config_path = settings.config_path
    if not config_path.exists():
        return {}
    try:
        return json.loads(config_path.read_text())
    except (json.JSONDecodeError, OSError) as e:
        logger.error("Failed to load config: %s", e)
        return {}


def load_config(user_id: Any = _UNSET) -> dict[str, Any]:
    """Load the caller's effective configuration with a 5-minute TTL cache.

    Returns a deep copy so callers cannot corrupt the cached data. Users
    with a settings row read it; ``None`` identity and missing rows fall
    back to config.json.
    """
    uid = _resolve_uid(user_id)
    now = time.monotonic()
    ts = _config_cache_time.get(uid)
    if ts is not None and uid in _config_cache and (now - ts) < _CONFIG_CACHE_TTL:
        return copy.deepcopy(_config_cache[uid])

    if uid is None:
        data = _read_config_json()
    else:
        from app.database import db

        row = db.get_user_settings_sync(uid)
        data = row if row is not None else _read_config_json()

    _config_cache[uid] = data
    _config_cache_time[uid] = now
    return copy.deepcopy(data)


def get_content_language(user_id: Any = _UNSET) -> str:
    """Get the caller's configured content language from cached config."""
    config = load_config(user_id)
    return config.get("content_language", config.get("language", "en"))
