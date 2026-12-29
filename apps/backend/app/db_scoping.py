"""Read/write choke point for multi-user data scoping (auth plan §6.1).

One ``do_orm_execute`` listener adds ``with_loader_criteria(Model.user_id ==
current_user)`` to every ORM SELECT/UPDATE/DELETE that touches a user-data
table, so all ~173 ``database.py`` facade methods are scoped without being
edited one by one. Verified semantics (SQLAlchemy 2.0.36): criteria apply to
plain selects, ``session.get()``, count/max aggregates, and ORM-enabled
``UPDATE``/``DELETE`` — cross-user mutations become rowcount-0 no-ops.

Deliberate carve-outs:

- **§5.1 auth tables** (users, identities, sessions, refresh_tokens,
  recovery_codes, auth_state, auth_events, user_keys, user_settings) are
  *never* scoped: login/state/rotation flows must resolve rows across users
  and *before* identity is known (the guard resolves the session before it
  sets the ContextVar). Every accessor there takes an explicit ``user_id``.
- **``AUTH_ENABLED=false``** disables scoping entirely: the legacy suite,
  ``e2e_monitor`` and local single-user dev keep byte-for-byte behavior
  (plan §10: false ⇒ synthetic ``local`` user, zero scoping queries).
- **No identity in context** (lifespan backfill, RAG startup index) runs
  unscoped — those paths stamp owners explicitly (plan §5.5).
"""

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from app.auth.context import get_user_id
from app.config import settings
from app.models import Base

# Plan §5.2: "stays global — tool_usage_stats, and all §5.1 tables".
_UNSCOPED_TABLES = frozenset(
    {
        "tool_usage_stats",
        "users",
        "identities",
        "sessions",
        "refresh_tokens",
        "recovery_codes",
        "auth_state",
        "auth_events",
        "user_keys",
        "user_settings",
    }
)

SCOPED_MODELS = tuple(
    mapper.class_
    for mapper in Base.registry.mappers
    if "user_id" in mapper.local_table.columns
    and mapper.local_table.name not in _UNSCOPED_TABLES
)


@event.listens_for(Session, "do_orm_execute")
def _scope_to_current_user(execute_state) -> None:
    """Attach per-model ownership criteria (plan §6.1)."""
    if not settings.auth_enabled:
        return
    user_id = get_user_id()
    if user_id is None:
        return
    if not (
        execute_state.is_select or execute_state.is_update or execute_state.is_delete
    ):
        return
    statement = execute_state.statement
    for model in SCOPED_MODELS:
        # Criteria for models absent from the statement are inert no-ops.
        statement = statement.options(
            with_loader_criteria(
                model, lambda cls: cls.user_id == user_id, include_aliases=True
            )
        )
    execute_state.statement = statement
