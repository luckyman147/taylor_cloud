"""Unit/integration tests for password security, complexity, and OAuth password setup."""

import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app

EMAIL = "pwdsec@example.com"
USERNAME = "pwdsecuser"
PASSWORD = "Password123!_Valid"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_password_verify_and_complexity(auth_client):
    # Register user with initial password
    reg = await auth_client.post("/api/v1/auth/register", json={"email": EMAIL, "username": USERNAME, "password": PASSWORD})
    assert reg.status_code == 200

    # Login to obtain cookies
    login = await auth_client.post("/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD})
    assert login.status_code == 200

    # Verify password endpoint
    vf_ok = await auth_client.post("/api/v1/auth/password/verify", json={"password": PASSWORD})
    assert vf_ok.status_code == 200
    assert vf_ok.json() == {"valid": True, "has_password": True}

    vf_bad = await auth_client.post("/api/v1/auth/password/verify", json={"password": "wrongpassword123"})
    assert vf_bad.status_code == 200
    assert vf_bad.json() == {"valid": False, "has_password": True}

    # Reject changing to the same password
    same = await auth_client.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 400

    # Reject changing to a password missing complexity (e.g. no symbols)
    no_sym = await auth_client.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": "OnlyLettersAndDigits123"})
    assert no_sym.status_code == 400

    # Successfully change with a compliant complex password
    new_pwd = "BrandNewSecret999#!"
    ok_change = await auth_client.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": new_pwd})
    assert ok_change.status_code == 200


@pytest.mark.asyncio
async def test_oauth_user_sets_password_without_current(auth_client):
    from app.auth.sessions import issue_session, ACCESS_COOKIE, REFRESH_COOKIE
    from app.database import db

    # Provision user without password hash (e.g. from Google/GitHub/LinkedIn)
    user = await db.create_user(email="oauth@example.com", username="oauthuser", password_hash=None, role="member")
    access, refresh, _ = await issue_session(user, request=None, two_fa_passed=True, with_refresh=True)

    auth_client.cookies.set(ACCESS_COOKIE, access)
    auth_client.cookies.set(REFRESH_COOKIE, refresh)

    # /auth/me reports has_password is False
    me_resp = await auth_client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["has_password"] is False

    # Verify password returns has_password: False
    vf = await auth_client.post("/api/v1/auth/password/verify", json={"password": "any"})
    assert vf.status_code == 200
    assert vf.json() == {"valid": False, "has_password": False}

    # Setting password without current_password succeeds
    set_pwd = await auth_client.post("/api/v1/auth/password", json={"new_password": "FreshSecureSecret123!"})
    assert set_pwd.status_code == 200

    # User now has password
    me_after = await auth_client.get("/api/v1/auth/me")
    assert me_after.json()["user"]["has_password"] is True


