"""Request-scoped identity context (auth plan §8).

``current_user_id`` feeds the DB scoping layer (plan §6) — every read path
can read "who is asking" without threading it through ~173 facade methods.
The ContextVar is set by ``require_user`` in ``app/auth/deps.py`` (which also
clears it at entry), and the outermost ``_ClearUserScope`` middleware in
``app/main.py`` clears it once the response — including streamed bodies and
background tasks — has completed, so an identity never outlives its request.
"""

from contextvars import ContextVar, Token
from typing import Any

current_user_id: ContextVar[str | None] = ContextVar("current_user_id", default=None)
current_user: ContextVar[dict[str, Any] | None] = ContextVar("current_user", default=None)


def set_current_user(user: dict[str, Any] | None) -> Token:
    """Bind ``user`` (or clear on None) to this context. Returns the reset token."""
    current_user.set(user)
    return current_user_id.set(user.get("user_id") if user else None)


def clear_current_user() -> None:
    current_user.set(None)
    current_user_id.set(None)


def get_user_id() -> str | None:
    """The authenticated user's id, or None (anonymous / auth disabled)."""
    return current_user_id.get()
