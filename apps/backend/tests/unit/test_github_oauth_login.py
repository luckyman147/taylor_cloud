"""Unit tests for GitHub OAuth login flow (PKCE / single-use state)."""

from urllib.parse import parse_qs, urlparse
import pytest
from app.config import settings
from app.main import app
from httpx import ASGITransport, AsyncClient


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_github_oauth_login_start_and_callback(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, "github_client_id", "gh-test-id")
    monkeypatch.setattr(settings, "github_client_secret", "gh-test-sec")
    monkeypatch.setattr(settings, "auth_enabled", True)

    async with _client() as client:
        # Start flow
        start = await client.get("/api/v1/auth/github/start")
        assert start.status_code == 307
        loc = start.headers["location"]
        assert "github.com/login/oauth/authorize" in loc
        parsed = parse_qs(urlparse(loc).query)
        assert parsed["client_id"][0] == "gh-test-id"
        state = parsed["state"][0]
        cookie = start.cookies.get("rm_oauth_state")
        assert cookie == state

        # Mock exchange and userinfo
        async def fake_exchange(request, code):
            return {
                "id": 998877,
                "login": "octocat",
                "email": "octocat@github.test",
                "email_verified": True,
            }

        monkeypatch.setattr("app.auth.github_oauth._exchange_code", fake_exchange)

        # Callback
        cb = await client.get(
            "/api/v1/auth/github/callback",
            params={"state": state, "code": "valid-code"},
            cookies={"rm_oauth_state": state},
        )
        assert cb.status_code == 307
        assert "rm_at" in cb.cookies
        assert "rm_rt" in cb.cookies
        assert cb.cookies.get("rm_last_login") == "github"
