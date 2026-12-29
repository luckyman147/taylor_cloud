"""Integration tests for GitHub configuration endpoints."""

import pytest
from httpx import ASGITransport, AsyncClient
from app.config import settings
from app.main import app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class TestGitHubConfigApi:
    @pytest.mark.asyncio
    async def test_get_and_update_github_config(self, isolated_db, monkeypatch):
        """GET /github/config returns status and PUT /github/config updates it."""
        monkeypatch.setattr(settings, "github_client_id", "")
        monkeypatch.setattr(settings, "github_client_secret", "")
        async with _client() as client:
            get_resp = await client.get("/api/v1/github/config")
            assert get_resp.status_code == 200
            data = get_resp.json()
            assert "client_id" in data
            assert "has_client_secret" in data

            put_resp = await client.put(
                "/api/v1/github/config",
                json={"client_id": "gh-client-123", "client_secret": "gh-secret-456"},
            )
            assert put_resp.status_code == 200
            updated = put_resp.json()
            assert updated["client_id"] == "gh-client-123"
            assert updated["has_client_secret"] is True

            check_resp = await client.get("/api/v1/github/config")
            assert check_resp.status_code == 200
            assert check_resp.json()["client_id"] == "gh-client-123"
            assert check_resp.json()["has_client_secret"] is True

    @pytest.mark.asyncio
    async def test_auth_url_uses_configured_client_id(self, isolated_db, monkeypatch):
        """GET /github/auth-url uses client_id saved in config when settings is empty."""
        monkeypatch.setattr(settings, "github_client_id", "")
        monkeypatch.setattr(settings, "github_client_secret", "")
        async with _client() as client:
            await client.put(
                "/api/v1/github/config",
                json={"client_id": "gh-oauth-app-id", "client_secret": "secret"},
            )
            resp = await client.get("/api/v1/github/auth-url")
            assert resp.status_code == 200
            data = resp.json()
            assert data["url"] is not None
            assert "client_id=gh-oauth-app-id" in data["url"]
