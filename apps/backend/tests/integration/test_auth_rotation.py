"""Strict access rotation — ``POST /auth/rotate`` (auth plan §4.1-§4.2).

Anti-theater — each test must fail when its mechanism breaks:
- rotation 200 ⇒ new rm_at (same sid) and the OLD token stops resolving
  (grace 0) — strict means one live access token per session
- grace window: the replaced token still resolves inside it, dead after
- both cookies required: a bare access token cannot renew itself
- partial sessions and revoked sessions never rotate
- 2FA completion re-mints the access cookie (``two_fa`` claim flips true,
  the partial JWT dies in the same swap)
"""

from httpx import ASGITransport, AsyncClient
import pyotp

from app.auth.sessions import ACCESS_COOKIE, REFRESH_COOKIE
from app.auth.tokens import verify_access_jwt
from app.config import settings
from app.main import app

EMAIL = "rot@example.com"
USERNAME = "rotuser"
PASSWORD = "correct horse battery 12"


async def _fresh_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _register(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": EMAIL, "username": USERNAME, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


async def _enable_2fa(client: AsyncClient) -> tuple[str, list[str]]:
    resp = await client.post("/api/v1/auth/2fa/enroll")
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await client.post(
        "/api/v1/auth/2fa/activate", json={"code": pyotp.TOTP(secret).now()}
    )
    assert resp.status_code == 200, resp.text
    return secret, resp.json()["codes"]


async def _client_with_token(token: str) -> AsyncClient:
    """Client presenting ONLY the given access cookie (plus rm_rt marker)."""
    client = await _fresh_client()
    client.cookies.set(ACCESS_COOKIE, token)
    client.cookies.set(REFRESH_COOKIE, "presence-only")
    return client


class TestRotateEndpoint:
    async def test_rotate_issues_new_token_and_kills_old(self, auth_client, monkeypatch):
        await _register(auth_client)
        old = auth_client.cookies.get(ACCESS_COOKIE)
        old_claims = verify_access_jwt(old)
        assert old_claims is not None

        resp = await auth_client.post("/api/v1/auth/rotate")
        assert resp.status_code == 200, resp.text
        new = auth_client.cookies.get(ACCESS_COOKIE)
        assert new and new != old

        new_claims = verify_access_jwt(new)
        assert new_claims is not None
        assert new_claims["sid"] == old_claims["sid"]  # same session, new token
        assert new_claims["sub"] == old_claims["sub"]
        assert new_claims["two_fa"] is True

        # Strict: outside the grace window the old token resolves nowhere.
        monkeypatch.setattr(settings, "auth_token_grace_s", 0)
        async with await _client_with_token(old) as stale:
            data = await stale.get("/api/v1/resumes/list")
            assert data.status_code == 401
            rotate = await stale.post("/api/v1/auth/rotate")
            assert rotate.status_code == 401

        # The current cookie the client now holds still works.
        alive = await auth_client.get("/api/v1/auth/me")
        assert alive.status_code == 200
        assert alive.json()["user"]["user_id"] == old_claims["sub"]

    async def test_grace_window_honors_prev_then_dies(self, auth_client, monkeypatch):
        await _register(auth_client)
        old = auth_client.cookies.get(ACCESS_COOKIE)
        resp = await auth_client.post("/api/v1/auth/rotate")
        assert resp.status_code == 200, resp.text

        # Inside the grace window (default 5 s): still resolvable.
        async with await _client_with_token(old) as racing:
            data = await racing.get("/api/v1/resumes/list")
            assert data.status_code == 200

        # Window closed: same token is dead (strictness preserved).
        monkeypatch.setattr(settings, "auth_token_grace_s", 0)
        async with await _client_with_token(old) as late:
            data = await late.get("/api/v1/resumes/list")
            assert data.status_code == 401

    async def test_repeated_rotation_stays_alive(self, auth_client):
        await _register(auth_client)
        for _ in range(3):
            resp = await auth_client.post("/api/v1/auth/rotate")
            assert resp.status_code == 200, resp.text
        me = await auth_client.get("/api/v1/auth/me")
        assert me.status_code == 200

    async def test_rotate_requires_both_cookies(self, auth_client, isolated_db):
        # Anonymous: nothing at all.
        anon = await auth_client.post("/api/v1/auth/rotate")
        assert anon.status_code == 401

        # Partial session (access only, no rm_rt): cannot self-renew.
        await _register(auth_client)
        secret, _codes = await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")
        login = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert login.json()["two_fa_required"] is True
        assert auth_client.cookies.get(ACCESS_COOKIE)
        assert auth_client.cookies.get(REFRESH_COOKIE) is None
        partial = await auth_client.post("/api/v1/auth/rotate")
        assert partial.status_code == 401

    async def test_rotate_rejects_tampered_token(self, auth_client, monkeypatch):
        await _register(auth_client)
        token = auth_client.cookies.get(ACCESS_COOKIE)
        monkeypatch.setattr(settings, "auth_jwt_secret", "some-other-secret-00000000000000000000")
        async with await _client_with_token(token) as forged:
            resp = await forged.post("/api/v1/auth/rotate")
            assert resp.status_code == 401

    async def test_revoked_session_cannot_rotate(self, auth_client, isolated_db):
        from app.database import db

        await _register(auth_client)
        token = auth_client.cookies.get(ACCESS_COOKIE)
        claims = verify_access_jwt(token)
        assert claims is not None
        assert await db.revoke_session(claims["sid"]) is True

        async with await _client_with_token(token) as dead:
            rotate = await dead.post("/api/v1/auth/rotate")
            assert rotate.status_code == 401
            data = await dead.get("/api/v1/resumes/list")
            assert data.status_code == 401  # guard rejects too (revoked row)

    async def test_refresh_mints_jwt_access(self, auth_client):
        await _register(auth_client)
        old = auth_client.cookies.get(ACCESS_COOKIE)
        resp = await auth_client.post("/api/v1/auth/refresh")
        assert resp.status_code == 200, resp.text
        new = auth_client.cookies.get(ACCESS_COOKIE)
        assert new and new != old
        claims = verify_access_jwt(new)
        assert claims is not None and claims["two_fa"] is True
        me = await auth_client.get("/api/v1/auth/me")
        assert me.status_code == 200


class TestTwoFaReissue:
    async def test_verify_reissues_access_with_full_claim(self, auth_client, monkeypatch):
        await _register(auth_client)
        secret, _codes = await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")
        login = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert login.json()["two_fa_required"] is True
        partial_jwt = auth_client.cookies.get(ACCESS_COOKIE)
        assert verify_access_jwt(partial_jwt)["two_fa"] is False

        ok = await auth_client.post(
            "/api/v1/auth/2fa/verify", json={"code": pyotp.TOTP(secret).now()}
        )
        assert ok.status_code == 200, ok.text

        full_jwt = auth_client.cookies.get(ACCESS_COOKIE)
        assert full_jwt != partial_jwt  # re-minted, not upgraded in place
        claims = verify_access_jwt(full_jwt)
        assert claims is not None and claims["two_fa"] is True
        assert auth_client.cookies.get(REFRESH_COOKIE)  # first refresh issued

        # The partial JWT died with the swap (grace window aside, its hash
        # now sits in prev — and even inside grace it fails the claim gate
        # on data routes).
        monkeypatch.setattr(settings, "auth_token_grace_s", 0)
        async with await _client_with_token(partial_jwt) as stale:
            data = await stale.get("/api/v1/resumes/list")
            assert data.status_code == 401
