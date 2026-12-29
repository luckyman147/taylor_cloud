"""PostgreSQL engine/session plumbing for the SQLAlchemy data layer.

Every ``Database`` instance owns its own engines (one async for the document
tables, one sync for the encrypted ``api_keys`` table read on the synchronous
LLM hot path) built from these factories — both from the same ``DATABASE_URL``
(the ``postgresql+psycopg`` driver runs natively in sync *and* async mode).
Keeping construction here lets tests spin up fully isolated engines against a
disposable database.

Schema migrations are additive and idempotent, driven by SQLAlchemy's
dialect-neutral ``inspect()`` instead of SQLite ``PRAGMA`` statements so the
same code path serves dev, test, and production databases.
"""

from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, Inspector
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.import_utils import split_address_into_city_country
from app.models import Base

__all__ = ["Base", "make_async_engine", "make_sync_engine", "init_models_sync"]

# PostgreSQL pooling: the sync engine serves the LLM hot path (api_keys), the
# async engine every request's data access. pre_ping reconnects stale pooled
# connections (server restarts, idle eviction) instead of failing the request.
_SYNC_POOL = {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 10}
_ASYNC_POOL = {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20}


def make_async_engine(url: str) -> AsyncEngine:
    """Create the async engine (``postgresql+psycopg``) for the document tables."""
    return create_async_engine(url, future=True, **_ASYNC_POOL)


def make_sync_engine(url: str) -> Engine:
    """Create the sync engine used for the encrypted api_keys table.

    Key reads happen synchronously (``get_llm_config`` → ``load_config_file`` →
    ``resolve_api_key``), so a sync engine avoids threading async through
    ``llm.py``. It points at the same database as the async engine.
    """
    return create_engine(url, future=True, **_SYNC_POOL)


def _columns(inspector: Inspector, table: str) -> set[str]:
    """Column names of ``table`` (empty set when the table does not exist)."""
    try:
        return {column["name"] for column in inspector.get_columns(table)}
    except Exception:  # table absent — create_all above normally prevents this
        return set()


# Multi-user data scoping (auth plan §5.2): every user-data table gets a
# ``user_id`` column. ``api_keys`` is handled separately (composite PK swap).
_SCOPED_TABLES = (
    "resumes", "jobs", "improvements", "applications", "companies",
    "sent_emails", "chat_threads", "chat_messages", "chat_memories",
    "practice_sessions", "contacts", "career_profiles", "career_skills",
    "career_certifications", "career_education", "career_projects",
    "career_achievements", "career_entry_skills", "skill_resources",
    "scraped_jobs", "pending_actions", "mcp_credentials", "mcp_tools",
    "chat_evaluations", "email_accounts",
)

# Per-user UNIQUE rebuilds (auth plan §5.3): the old global rule leaked
# across users. Guards compare against inspector state so fresh databases
# (constraints created by ``create_all`` above) pass through untouched.
_PER_USER_UNIQUES = (
    ("chat_memories", ["statement"], "uq_chat_memories_user_statement"),
    ("companies", ["name"], "uq_companies_user_name"),
    ("contacts", ["name"], "uq_contacts_user_name"),
    ("career_skills", ["name"], "uq_career_skills_user_name"),
    ("skill_resources", ["skill"], "uq_skill_resources_user_skill"),
    ("career_entry_skills", ["entry_type", "entry_key", "skill_name"], "uq_career_entry_skill"),
)


def _ensure_scoped_schema(conn: Any, inspector: Inspector) -> None:
    """§5.2/§5.3 additive migrations for data scoping (idempotent)."""
    # 1. user_id columns + supporting indexes (24 tables + api_keys; the
    #    mcp_servers column already exists — its index may predate the
    #    model's index=True). api_keys gets the column but no standalone
    #    index: its composite PK already prefixes user_id.
    for table in (*_SCOPED_TABLES, "mcp_servers", "api_keys"):
        cols = _columns(inspector, table)
        if not cols:
            continue
        if "user_id" not in cols:
            # Nullable: rows stay NULL until the §5.5 backfill stamps them.
            # (api_keys is stamped to 'local' below before its PK swap.)
            conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id TEXT")
        if table != "api_keys":
            conn.exec_driver_sql(
                f"CREATE INDEX IF NOT EXISTS ix_{table}_user_id ON {table} (user_id)"
            )

    # 2. api_keys: composite PK (user_id, provider). The PK implies NOT NULL,
    #    so legacy rows are stamped first (§5.5 re-stamps 'local' → owner on
    #    the first auth-enabled boot, while `users` is still empty).
    if _columns(inspector, "api_keys"):
        pk = inspector.get_pk_constraint("api_keys") or {}
        if set(pk.get("constrained_columns") or ()) != {"user_id", "provider"}:
            conn.exec_driver_sql(
                "UPDATE api_keys SET user_id = 'local' WHERE user_id IS NULL"
            )
            pk_name = pk.get("name") or "api_keys_pkey"
            conn.exec_driver_sql(f'ALTER TABLE api_keys DROP CONSTRAINT IF EXISTS "{pk_name}"')
            conn.exec_driver_sql(
                "ALTER TABLE api_keys ADD PRIMARY KEY (user_id, provider)"
            )

    # 3. Per-user UNIQUE rebuilds: drop the global constraint/index (exact
    #    column match only — never touch unrelated uniques), then recreate
    #    with the user_id prefix. Same names as the model constraints, so
    #    fresh databases and migrated ones converge.
    for table, cols, uq_name in _PER_USER_UNIQUES:
        if not _columns(inspector, table):
            continue
        for uq in inspector.get_unique_constraints(table):
            if uq.get("column_names") == cols and uq.get("name"):
                conn.exec_driver_sql(
                    f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "{uq["name"]}"'
                )
        for ix in inspector.get_indexes(table):
            if ix.get("unique") and ix.get("column_names") == cols and ix.get("name"):
                conn.exec_driver_sql(f'DROP INDEX IF EXISTS "{ix["name"]}"')
        col_list = ", ".join(("user_id", *cols))
        conn.exec_driver_sql(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {uq_name} ON {table} ({col_list})"
        )

    # 4. One profile per user (plan §5.3) — enforced by the model on fresh
    #    databases; existing databases get the matching unique index.
    if _columns(inspector, "career_profiles"):
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_career_profiles_user "
            "ON career_profiles (user_id)"
        )

    # NOTE (Phase-3 kickoff 2026-10-05): resumes deliberately keeps
    # multi-master semantics (no per-user unique master index) — masters are
    # simply scoped by user_id like every other row.


def init_models_sync(engine: Engine) -> None:
    """Create all tables (idempotent) using a sync engine connection."""
    Base.metadata.create_all(engine)

    # ``create_all`` does not ALTER existing tables. Keep this additive
    # migration idempotent so older databases can load resumes safely.
    with engine.begin() as conn:
        inspector = inspect(conn)

        # Multi-master support: drop the partial unique index that enforced
        # the single-master invariant (removed from ``Resume.__table_args__``).
        conn.exec_driver_sql("DROP INDEX IF EXISTS ux_resumes_single_master")

        resume_cols = _columns(inspector, "resumes")
        if "interview_prep" not in resume_cols:
            conn.exec_driver_sql("ALTER TABLE resumes ADD COLUMN interview_prep TEXT")
        if "metadata_json" not in resume_cols:
            conn.exec_driver_sql("ALTER TABLE resumes ADD COLUMN metadata_json JSONB")

        # Add applied columns to scraped_jobs table
        scraped_cols = _columns(inspector, "scraped_jobs")
        if "applied" not in scraped_cols:
            conn.exec_driver_sql("ALTER TABLE scraped_jobs ADD COLUMN applied BOOLEAN DEFAULT FALSE")
        if "applied_resume_id" not in scraped_cols:
            conn.exec_driver_sql("ALTER TABLE scraped_jobs ADD COLUMN applied_resume_id TEXT")
        if "archived" not in scraped_cols:
            conn.exec_driver_sql("ALTER TABLE scraped_jobs ADD COLUMN archived BOOLEAN DEFAULT FALSE")
        if "metadata_json" not in scraped_cols:
            conn.exec_driver_sql("ALTER TABLE scraped_jobs ADD COLUMN metadata_json TEXT")

        # Add contact columns to companies table
        company_cols = _columns(inspector, "companies")
        company_added = False
        for col in ("phone", "address", "status", "description", "city", "country"):
            if col not in company_cols:
                conn.exec_driver_sql(f"ALTER TABLE companies ADD COLUMN {col} TEXT")
                company_added = True
        # One-time backfill: guess city/country from legacy free-text
        # addresses when the columns were just added (fresh databases get
        # them from the model and have no rows to backfill).
        if company_added and ("city" not in company_cols or "country" not in company_cols):
            stale = conn.exec_driver_sql(
                "SELECT company_id, address FROM companies "
                "WHERE address IS NOT NULL AND address != '' "
                "AND city IS NULL AND country IS NULL"
            ).mappings().all()
            for row in stale:
                city, country = split_address_into_city_country(row["address"])
                if city or country:
                    # conn.execute(text(...)) so SQLAlchemy renders :params
                    # for the target dialect (exec_driver_sql would pass
                    # ":city" through verbatim and psycopg would choke).
                    conn.execute(
                        text(
                            "UPDATE companies SET city = :city, country = :country "
                            "WHERE company_id = :cid"
                        ),
                        {"city": city, "country": country, "cid": row["company_id"]},
                    )

        # Add email column to contacts table
        contact_cols = _columns(inspector, "contacts")
        for col in ("email", "description", "linkedin_url", "website_url"):
            if col not in contact_cols:
                conn.exec_driver_sql(f"ALTER TABLE contacts ADD COLUMN {col} TEXT")

        # Rejection-learning columns on applications (career insights).
        application_cols = _columns(inspector, "applications")
        if "rejection_reason" not in application_cols:
            conn.exec_driver_sql("ALTER TABLE applications ADD COLUMN rejection_reason TEXT")
        if "interview_rounds" not in application_cols:
            conn.exec_driver_sql("ALTER TABLE applications ADD COLUMN interview_rounds INTEGER")

        # Career-profile columns (work experience + resume-import reference).
        profile_cols = _columns(inspector, "career_profiles")
        if profile_cols:
            for col in (
                "work_experience", "source_resume_id", "source_resume_title",
                "languages", "awards", "email_signature",
            ):
                if col not in profile_cols:
                    conn.exec_driver_sql(f"ALTER TABLE career_profiles ADD COLUMN {col} TEXT")
            # Pre-existing rows have NULL in the new columns after ALTER;
            # normalize so the API never sees a None where a list is expected.
            # Runs on every init (rows inserted between upgrades still need it).
            for column in ("work_experience", "languages", "awards"):
                conn.exec_driver_sql(
                    f"UPDATE career_profiles SET {column} = '[]' WHERE {column} IS NULL"
                )

        # GitHub-imported projects: languages (JSON list) + README snapshot.
        project_cols = _columns(inspector, "career_projects")
        if project_cols:
            if "languages" not in project_cols:
                conn.exec_driver_sql("ALTER TABLE career_projects ADD COLUMN languages TEXT")
            if "readme" not in project_cols:
                conn.exec_driver_sql("ALTER TABLE career_projects ADD COLUMN readme TEXT")
            conn.exec_driver_sql(
                "UPDATE career_projects SET languages = '[]' WHERE languages IS NULL"
            )

        # Career skills: embedding column for RAG.
        skill_cols = _columns(inspector, "career_skills")
        if "embedding" not in skill_cols:
            conn.exec_driver_sql("ALTER TABLE career_skills ADD COLUMN embedding TEXT")

        # Chat threads: skills column for base mode + skills architecture.
        thread_cols = _columns(inspector, "chat_threads")
        if "skills" not in thread_cols:
            conn.exec_driver_sql("ALTER TABLE chat_threads ADD COLUMN skills TEXT DEFAULT '[]'")
            # Migrate existing mode-based threads to new skills format
            conn.exec_driver_sql(
                "UPDATE chat_threads SET skills = '[\"coach\"]' WHERE mode = 'coach'"
            )
            conn.exec_driver_sql(
                "UPDATE chat_threads SET skills = '[\"recruiter\"]' WHERE mode = 'recruiter'"
            )
            conn.exec_driver_sql(
                "UPDATE chat_threads SET skills = '[\"resume_analyst\"]' WHERE mode = 'resume_analyst'"
            )
            # Reset mode to 'ask' for skill-based threads
            conn.exec_driver_sql(
                "UPDATE chat_threads SET mode = 'ask' WHERE mode IN ('coach', 'recruiter', 'resume_analyst')"
            )

        # Chat message versioning + persistent reasoning.
        chat_msg_cols = _columns(inspector, "chat_messages")
        if "parent_message_id" not in chat_msg_cols:
            conn.exec_driver_sql("ALTER TABLE chat_messages ADD COLUMN parent_message_id TEXT")
        if "version" not in chat_msg_cols:
            conn.exec_driver_sql("ALTER TABLE chat_messages ADD COLUMN version INTEGER DEFAULT 1")
        if "superseded" not in chat_msg_cols:
            conn.exec_driver_sql(
                "ALTER TABLE chat_messages ADD COLUMN superseded BOOLEAN DEFAULT FALSE"
            )
        if "stream_events_json" not in chat_msg_cols:
            conn.exec_driver_sql("ALTER TABLE chat_messages ADD COLUMN stream_events_json TEXT")

        # MCP ownership + per-type credential columns.
        mcp_server_cols = _columns(inspector, "mcp_servers")
        if "user_id" not in mcp_server_cols:
            conn.exec_driver_sql("ALTER TABLE mcp_servers ADD COLUMN IF NOT EXISTS user_id TEXT")
        if "server_kind" not in mcp_server_cols:
            conn.exec_driver_sql(
                "ALTER TABLE mcp_servers ADD COLUMN server_kind TEXT DEFAULT 'remote'"
            )
            # Backfill: builtin → managed, custom → remote
            conn.exec_driver_sql(
                "UPDATE mcp_servers SET server_kind = 'managed' WHERE server_type = 'builtin'"
            )
            conn.exec_driver_sql(
                "UPDATE mcp_servers SET server_kind = 'remote' WHERE server_type = 'custom'"
            )
        if "last_error_code" not in mcp_server_cols:
            conn.exec_driver_sql("ALTER TABLE mcp_servers ADD COLUMN last_error_code TEXT")

        # MCP per-type credential columns (additive, keep auth_config for migration).
        mcp_cred_cols = _columns(inspector, "mcp_credentials")
        for col in (
            "api_key_header_name", "encrypted_api_key", "encrypted_access_token",
            "encrypted_refresh_token", "encrypted_username", "encrypted_password",
            "encrypted_custom_headers", "oauth_authorization_url", "oauth_token_url",
            "oauth_client_id", "encrypted_client_secret", "oauth_scope",
            "token_expiry", "oauth_state_hash", "oauth_state_expires_at",
        ):
            if col not in mcp_cred_cols:
                conn.exec_driver_sql(f"ALTER TABLE mcp_credentials ADD COLUMN {col} TEXT")

        # Access-token rotation (plan §4.1): prev-hash + rotation timestamp
        # give in-flight requests a short grace window after a swap.
        session_cols = _columns(inspector, "sessions")
        if "prev_access_token_hash" not in session_cols:
            conn.exec_driver_sql("ALTER TABLE sessions ADD COLUMN prev_access_token_hash TEXT")
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_sessions_prev_access_token_hash "
                "ON sessions (prev_access_token_hash)"
            )
        if "access_rotated_at" not in session_cols:
            conn.exec_driver_sql("ALTER TABLE sessions ADD COLUMN access_rotated_at TEXT")

        # GitHub connection as a per-user field (plan §7): the legacy
        # plaintext data/github_token.json folds into the owner's column at
        # the first auth-enabled boot (auth/backfill.py).
        user_cols = _columns(inspector, "users")
        if "github_token_enc" not in user_cols:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN github_token_enc TEXT")
        if "github_login" not in user_cols:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN github_login TEXT")
        if "is_completed" not in user_cols:
            conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN is_completed BOOLEAN NOT NULL DEFAULT false"
            )

        # Multi-user data scoping (auth plan §5.2/§5.3).
        _ensure_scoped_schema(conn, inspector)
