"""Scratch PostgreSQL database per sweep.

Phase 2.5 moved the store from SQLite (isolated via ``DATA_DIR``) to
PostgreSQL — a per-sweep database on the same server is now what keeps the
monitor away from the developer's real data. The child backend inherits
``DATABASE_URL`` from the environment, and the seed step writes to the same
scratch URL explicitly.
"""

from __future__ import annotations

import secrets

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import settings


def _name(url: str) -> str:
    db = make_url(url).database
    if not db:
        raise RuntimeError(f"e2e-monitor: DATABASE_URL has no database: {url}")
    return db


def _maintenance_engine():
    """Engine pointed at the ``postgres`` admin DB of the configured server."""
    url = make_url(settings.database_url).set(database="postgres")
    return create_engine(url.render_as_string(hide_password=False))


def scratch_url() -> str:
    """A DATABASE_URL pointing at a fresh per-sweep database name."""
    name = f"e2e_monitor_{secrets.token_hex(4)}"
    url = make_url(settings.database_url).set(database=name)
    return url.render_as_string(hide_password=False)


def create_scratch(url: str) -> None:
    """Create the scratch database (fresh connection; CREATE DATABASE can't
    run inside a transaction)."""
    engine = _maintenance_engine()
    try:
        with engine.connect() as conn:
            conn = conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(text(f'CREATE DATABASE "{_name(url)}"'))
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"e2e-monitor could not create its scratch database ({exc}). "
            "The DATABASE_URL user needs CREATEDB (in docker-compose that is "
            "the default superuser)."
        ) from exc
    finally:
        engine.dispose()


def drop_scratch(url: str) -> None:
    """Drop the scratch database; WITH (FORCE) severs lingering backends."""
    engine = _maintenance_engine()
    try:
        with engine.connect() as conn:
            conn = conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(text(f'DROP DATABASE IF EXISTS "{_name(url)}" WITH (FORCE)'))
    except Exception:  # noqa: BLE001
        pass  # teardown must never mask sweep results
    finally:
        engine.dispose()
