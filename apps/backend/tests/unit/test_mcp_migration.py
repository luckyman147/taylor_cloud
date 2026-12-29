"""Tests for MCP database migration (ADDITIVE columns, backfill)."""

import pytest
from sqlalchemy import inspect as sa_inspect, text

from app.db_engine import init_models_sync, make_sync_engine


def _column_names(engine, table: str) -> set[str]:
    with engine.connect() as conn:
        return {c["name"] for c in sa_inspect(conn).get_columns(table)}


def _has_table(engine, table: str) -> bool:
    with engine.connect() as conn:
        return sa_inspect(conn).has_table(table)


@pytest.fixture
def fresh_db(scratch_database):
    """A database created from the current models (create_all path)."""
    engine = make_sync_engine(str(scratch_database))
    init_models_sync(engine)

    yield engine

    engine.dispose()


@pytest.fixture
def old_schema_db(scratch_database):
    """A database with the old schema (no new MCP columns)."""
    engine = make_sync_engine(str(scratch_database))

    # Create old schema tables
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE mcp_servers (
                server_id TEXT PRIMARY KEY,
                name TEXT,
                display_name TEXT,
                url TEXT,
                transport TEXT,
                server_type TEXT,
                enabled BOOLEAN,
                status TEXT,
                error_message TEXT,
                tools_json TEXT,
                last_connected_at TEXT,
                health_last_success TEXT,
                health_last_failure TEXT,
                health_consecutive_failures INTEGER,
                health_avg_latency_ms DOUBLE PRECISION,
                health_total_calls INTEGER,
                health_success_calls INTEGER,
                created_at TEXT,
                updated_at TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE mcp_credentials (
                credential_id TEXT PRIMARY KEY,
                server_id TEXT,
                auth_type TEXT,
                auth_config TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """))
        # Insert test data
        conn.execute(text("""
            INSERT INTO mcp_servers VALUES (
                'mcp_test1', 'test_server', 'Test', 'http://test.com',
                'streamable-http', 'custom', TRUE, 'unknown', NULL, NULL,
                NULL, NULL, NULL, 0, 0.0, 0, 0, '2024-01-01', '2024-01-01'
            )
        """))

    yield engine

    engine.dispose()


class TestFreshDBMigration:
    """Test migration on a fresh database."""

    def test_mcp_servers_has_user_id(self, fresh_db):
        assert "user_id" in _column_names(fresh_db, "mcp_servers")

    def test_mcp_servers_has_server_kind(self, fresh_db):
        assert "server_kind" in _column_names(fresh_db, "mcp_servers")

    def test_mcp_servers_has_last_error_code(self, fresh_db):
        assert "last_error_code" in _column_names(fresh_db, "mcp_servers")

    def test_mcp_credentials_has_per_type_columns(self, fresh_db):
        cols = _column_names(fresh_db, "mcp_credentials")
        assert "encrypted_api_key" in cols
        assert "encrypted_access_token" in cols
        assert "oauth_client_id" in cols

    def test_mcp_tools_table_exists(self, fresh_db):
        assert _has_table(fresh_db, "mcp_tools")

    def test_mcp_tools_has_required_columns(self, fresh_db):
        cols = _column_names(fresh_db, "mcp_tools")
        assert "id" in cols
        assert "server_id" in cols
        assert "public_name" in cols
        assert "input_schema" in cols
        assert "enabled" in cols


class TestAlterTableMigration:
    """Test ALTER TABLE migration on existing database."""

    def test_adds_user_id_column(self, old_schema_db):
        init_models_sync(old_schema_db)
        assert "user_id" in _column_names(old_schema_db, "mcp_servers")

    def test_adds_server_kind_column(self, old_schema_db):
        init_models_sync(old_schema_db)
        assert "server_kind" in _column_names(old_schema_db, "mcp_servers")

    def test_backfills_server_kind_from_custom(self, old_schema_db):
        init_models_sync(old_schema_db)
        with old_schema_db.connect() as conn:
            row = conn.execute(text(
                "SELECT server_kind FROM mcp_servers WHERE server_id='mcp_test1'"
            )).fetchone()
            assert row[0] == "remote"

    def test_preserves_existing_data(self, old_schema_db):
        init_models_sync(old_schema_db)
        with old_schema_db.connect() as conn:
            row = conn.execute(text(
                "SELECT name, url FROM mcp_servers WHERE server_id='mcp_test1'"
            )).fetchone()
            assert row[0] == "test_server"
            assert row[1] == "http://test.com"

    def test_adds_credential_columns(self, old_schema_db):
        init_models_sync(old_schema_db)
        cols = _column_names(old_schema_db, "mcp_credentials")
        assert "encrypted_api_key" in cols
        assert "oauth_token_url" in cols

    def test_creates_mcp_tools_table(self, old_schema_db):
        init_models_sync(old_schema_db)
        assert _has_table(old_schema_db, "mcp_tools")

    def test_idempotent_migration(self, old_schema_db):
        """Running migration twice should not fail."""
        init_models_sync(old_schema_db)
        init_models_sync(old_schema_db)
        with old_schema_db.connect() as conn:
            row = conn.execute(text(
                "SELECT name FROM mcp_servers WHERE server_id='mcp_test1'"
            )).fetchone()
            assert row[0] == "test_server"
