"""Integration tests for the LinkedIn MCP session endpoints.

Supervisor HTTP is mocked with respx; the DB is the real PostgreSQL test
database (``isolated_db``). With AUTH_ENABLED=false the guard resolves the
synthetic ``local`` user, so these tests exercise the same row-scoping the
production path uses.
"""

import httpx
import pytest
import respx

from app.config import settings
from app.crypto import decrypt_for_user
from app.database import db
from app.main import app

_BASE = "http://linkedin-mcp.test:8080"
_TOKEN = "test-admin-token"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


@pytest.fixture(autouse=True)
def _supervisor_env(monkeypatch):
    monkeypatch.setattr(settings, "linkedin_mcp_base_url", _BASE)
    monkeypatch.setattr(settings, "linkedin_mcp_admin_token", _TOKEN)


class TestLinkedInSessionApi:
    @respx.mock
    async def test_get_session_unconfigured(self, isolated_db):
        async with _client() as client:
            resp = await client.get("/api/v1/linkedin/session")
        assert resp.status_code == 200
        data = resp.json()
        assert data["configured"] is False
        assert data["updated_at"] is None

    @respx.mock
    async def test_put_session_seeds_supervisor_and_stores_encrypted(self, isolated_db):
        seed_route = respx.put(f"{_BASE}/admin/instances/local/cookies").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        async with _client() as client:
            put_resp = await client.put(
                "/api/v1/linkedin/session",
                json={"li_at": "AQli_at_value_abcdefghijklmnop", "jsessionid": "ajax:123"},
            )
            assert put_resp.status_code == 200
            assert put_resp.json()["configured"] is True

            get_resp = await client.get("/api/v1/linkedin/session")
            assert get_resp.json()["configured"] is True
            assert get_resp.json()["updated_at"] is not None

        # Supervisor received the plaintext cookies.
        assert seed_route.called
        sent = seed_route.calls.last.request
        assert b"AQli_at_value_abcdefghijklmnop" in sent.content
        assert b"ajax:123" in sent.content
        # Auth header carried the admin token.
        assert sent.headers["Authorization"] == f"Bearer {_TOKEN}"

        # DB stores ciphertext, not plaintext.
        row = await db.get_linkedin_session("local")
        assert row is not None
        assert "AQli_at_value_abcdefghijklmnop" not in row["li_at_enc"]
        assert decrypt_for_user("local", row["li_at_enc"]) == (
            "AQli_at_value_abcdefghijklmnop"
        )
        assert decrypt_for_user("local", row["jsessionid_enc"] or "") == "ajax:123"

    @respx.mock
    async def test_put_session_supervisor_down_stores_nothing(self, isolated_db):
        respx.put(f"{_BASE}/admin/instances/local/cookies").mock(
            return_value=httpx.Response(502, json={"error": "boom"})
        )
        async with _client() as client:
            put_resp = await client.put(
                "/api/v1/linkedin/session",
                json={"li_at": "AQli_at_value_abcdefghijklmnop"},
            )
            assert put_resp.status_code == 502

        # Push-first design: a failed push must not leave a stale row that
        # claims the session is usable.
        row = await db.get_linkedin_session("local")
        assert row is None

    @respx.mock
    async def test_put_session_validation(self, isolated_db):
        async with _client() as client:
            resp = await client.put(
                "/api/v1/linkedin/session", json={"li_at": "too-short"}
            )
        # pydantic min_length=20 rejects before any IO.
        assert resp.status_code == 422

    @respx.mock
    async def test_delete_session_unlinks_row_and_supervisor(self, isolated_db):
        respx.put(f"{_BASE}/admin/instances/local/cookies").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        delete_route = respx.delete(f"{_BASE}/admin/instances/local").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        async with _client() as client:
            await client.put(
                "/api/v1/linkedin/session",
                json={"li_at": "AQli_at_value_abcdefghijklmnop"},
            )
            del_resp = await client.delete("/api/v1/linkedin/session")
            assert del_resp.status_code == 200
            assert del_resp.json()["removed"] is True

            get_resp = await client.get("/api/v1/linkedin/session")
            assert get_resp.json()["configured"] is False

        assert delete_route.called
        row = await db.get_linkedin_session("local")
        assert row is None

    @respx.mock
    async def test_delete_session_when_supervisor_down_still_clears_row(self, isolated_db):
        respx.put(f"{_BASE}/admin/instances/local/cookies").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        respx.delete(f"{_BASE}/admin/instances/local").mock(
            side_effect=httpx.ConnectError("down")
        )
        async with _client() as client:
            await client.put(
                "/api/v1/linkedin/session",
                json={"li_at": "AQli_at_value_abcdefghijklmnop"},
            )
            del_resp = await client.delete("/api/v1/linkedin/session")
            # Best-effort unlink: DB row is the source of truth.
            assert del_resp.status_code == 200
        row = await db.get_linkedin_session("local")
        assert row is None


class TestLinkedInAdapterUrl:
    def test_url_and_headers_with_supervisor(self, monkeypatch):
        from app.services.mcp.linkedin import LinkedInAdapter

        monkeypatch.setattr(settings, "linkedin_mcp_base_url", _BASE)
        monkeypatch.setattr(settings, "linkedin_mcp_admin_token", _TOKEN)
        adapter = LinkedInAdapter()
        assert adapter._mcp_url() == f"{_BASE}/instances/local/mcp"
        assert adapter._mcp_headers() == {"Authorization": f"Bearer {_TOKEN}"}

    def test_url_falls_back_to_legacy_without_supervisor(self, monkeypatch):
        from app.services.mcp.linkedin import LinkedInAdapter

        monkeypatch.setattr(settings, "linkedin_mcp_base_url", "")
        adapter = LinkedInAdapter()
        assert adapter._mcp_url() == "http://localhost:3005/mcp"
        assert adapter._mcp_headers() == {}

    @respx.mock
    async def test_is_available_hits_healthz(self, monkeypatch):
        from app.services.mcp.linkedin import LinkedInAdapter

        monkeypatch.setattr(settings, "linkedin_mcp_base_url", _BASE)
        monkeypatch.setattr(settings, "linkedin_mcp_admin_token", _TOKEN)
        respx.get(f"{_BASE}/healthz").mock(return_value=httpx.Response(200, json={"ok": True}))
        adapter = LinkedInAdapter()
        assert await adapter.is_available() is True

    @respx.mock
    async def test_is_available_false_when_supervisor_unreachable(self, monkeypatch):
        from app.services.mcp.linkedin import LinkedInAdapter

        monkeypatch.setattr(settings, "linkedin_mcp_base_url", _BASE)
        monkeypatch.setattr(settings, "linkedin_mcp_admin_token", _TOKEN)
        respx.get(f"{_BASE}/healthz").mock(side_effect=httpx.ConnectError("down"))
        adapter = LinkedInAdapter()
        assert await adapter.is_available() is False
