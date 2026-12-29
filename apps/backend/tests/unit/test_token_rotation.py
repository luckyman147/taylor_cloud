"""Refresh rotation, replay, and single-use claims (auth plan §11.4).

Anti-theater — every test here must fail when its mechanism breaks:
- concurrent refresh race: exactly one 200 (atomic claim)
- reused refresh ⇒ family revoked + ``auth_events.refresh_reuse``
- Google state replay never reaches the code exchange
- recovery codes / 2FA upgrade / print tokens are single-use
- no raw token or recovery code exists in any DB column
"""

import asyncio
from urllib.parse import parse_qs, urlparse

from httpx import ASGITransport, AsyncClient
import pyotp

from app.auth.hashing import INVALID_2FA, sha256_hex
from app.auth.sessions import ACCESS_COOKIE, REFRESH_COOKIE
from app.auth.tokens import hash_token, mint_print_token
from app.auth.totp import normalize_recovery_code
from app.config import settings
from app.main import app

EMAIL = "rotate@example.com"
USERNAME = "rotate"
PASSWORD = "correct horse battery 12"


async def _fresh_client(headers: dict | None = None) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers or {}
    )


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


def _cookie_from_set_cookie(resp, name: str) -> str | None:
    for header in resp.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header.split("=", 1)[1].split(";", 1)[0]
    return None


async def _refresh_client(raw_refresh: str) -> AsyncClient:
    """Fresh cookie-less client that sends ONLY the given refresh token."""
    return await _fresh_client(headers={"Cookie": f"{REFRESH_COOKIE}={raw_refresh}"})


# ---------------------------------------------------------------------------
# Refresh rotation
# ---------------------------------------------------------------------------


class TestRefreshRotation:
    async def test_concurrent_refresh_exactly_one_200(
        self, auth_client, isolated_db
    ):
        user = await _register(auth_client)
        raw = auth_client.cookies.get(REFRESH_COOKIE)
        assert raw

        c1 = await _refresh_client(raw)
        c2 = await _refresh_client(raw)
        async with c1, c2:
            r1, r2 = await asyncio.gather(
                c1.post("/api/v1/auth/refresh"),
                c2.post("/api/v1/auth/refresh"),
            )

        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 401], statuses

        winner = r1 if r1.status_code == 200 else r2
        assert winner.json() == {}  # cookie-only response, no tokens in body
        new_raw = _cookie_from_set_cookie(winner, REFRESH_COOKIE)
        assert new_raw and new_raw != raw

        events = await isolated_db.list_auth_events(user["user_id"])
        assert any(e["event"] == "refresh_reuse" for e in events)

        # The loser's replay detection revoked the WHOLE family — the winner's
        # freshly minted refresh is dead too (theft response, plan §4.2).
        c3 = await _refresh_client(new_raw)
        async with c3:
            r3 = await c3.post("/api/v1/auth/refresh")
        assert r3.status_code == 401

    async def test_reused_refresh_revokes_family_and_access(
        self, auth_client, isolated_db
    ):
        user = await _register(auth_client)
        raw = auth_client.cookies.get(REFRESH_COOKIE)

        c1 = await _refresh_client(raw)
        async with c1:
            ok = await c1.post("/api/v1/auth/refresh")
        assert ok.status_code == 200
        new_raw = _cookie_from_set_cookie(ok, REFRESH_COOKIE)
        assert new_raw and new_raw != raw

        # Replay the consumed token: uniform 401 + family revocation.
        c2 = await _refresh_client(raw)
        async with c2:
            replay = await c2.post("/api/v1/auth/refresh")
        assert replay.status_code == 401
        assert replay.json() == {"detail": "Not authenticated"}

        events = await isolated_db.list_auth_events(user["user_id"])
        assert any(e["event"] == "refresh_reuse" for e in events)

        # Rotated-away token no longer works either (family is gone).
        c3 = await _refresh_client(new_raw)
        async with c3:
            after = await c3.post("/api/v1/auth/refresh")
        assert after.status_code == 401

        # Session itself was revoked ⇒ the old access cookie reads anonymous.
        me = await auth_client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["user"] is None

    async def test_refresh_without_cookie_is_401(self, auth_client):
        async with await _fresh_client() as client:
            resp = await client.post("/api/v1/auth/refresh")
        assert resp.status_code == 401
        assert resp.json() == {"detail": "Not authenticated"}


# ---------------------------------------------------------------------------
# Google OAuth state replay — claim BEFORE exchange (plan §4.2)
# ---------------------------------------------------------------------------


class TestGoogleStateReplay:
    async def test_replay_never_reaches_the_code_exchange(
        self, auth_client, monkeypatch
    ):
        monkeypatch.setattr(settings, "google_client_id", "cid")
        monkeypatch.setattr(settings, "google_client_secret", "csec")
        calls = {"n": 0}

        async def fake_exchange(request, code, verifier):
            calls["n"] += 1
            return {"sub": "s-replay", "email": "replay@example.com", "email_verified": True}

        monkeypatch.setattr("app.auth.google_oauth._exchange_code", fake_exchange)

        start = await auth_client.get("/api/v1/auth/google/start")
        assert start.status_code == 307
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]

        cb1 = await auth_client.get(
            "/api/v1/auth/google/callback", params={"state": state, "code": "the-code"}
        )
        assert cb1.status_code == 307
        assert cb1.headers["location"] in (
            settings.frontend_url.rstrip("/") + "/",
            settings.frontend_url.rstrip("/") + "/onboarding",
        )
        assert calls["n"] == 1

        # Replay WITH a restored state cookie (the first callback cleared it) —
        # if the single-use claim were broken, the exchange below would fire.
        async with await _fresh_client(
            headers={"Cookie": f"rm_oauth_state={state}"}
        ) as replay_client:
            cb2 = await replay_client.get(
                "/api/v1/auth/google/callback",
                params={"state": state, "code": "the-code"},
            )
        assert cb2.status_code == 307
        assert "error=google_invalid_state" in cb2.headers["location"]
        assert calls["n"] == 1  # replay died before touching Google


# ---------------------------------------------------------------------------
# Other single-use claims
# ---------------------------------------------------------------------------


class TestSingleUseClaims:
    async def test_recovery_code_is_burned_on_first_use(
        self, auth_client, isolated_db
    ):
        await _register(auth_client)
        _secret, codes = await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")

        await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        first = await auth_client.post(
            "/api/v1/auth/2fa/verify", json={"code": codes[0]}
        )
        assert first.status_code == 200

        # Same code again (fresh partial session) → uniform 401, not a burn-in.
        await auth_client.post("/api/v1/auth/logout")
        await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        again = await auth_client.post(
            "/api/v1/auth/2fa/verify", json={"code": codes[0]}
        )
        assert again.status_code == 401
        assert again.json() == {"detail": INVALID_2FA}

        remaining = await isolated_db.count_unused_recovery_codes(
            (await isolated_db.get_user_by_email(EMAIL))["user_id"]
        )
        assert remaining == 9  # exactly one burn, first use

    async def test_two_fa_session_upgrade_is_single_win(
        self, auth_client, isolated_db
    ):
        user = await _register(auth_client)
        await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")
        await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )

        partial = [
            s
            for s in await isolated_db.list_active_sessions(user["user_id"])
            if not s["two_fa_passed"]
        ]
        assert partial, "login with TOTP on must issue a partial session"
        sid = partial[0]["session_id"]

        first = await isolated_db.upgrade_session_2fa(sid)
        second = await isolated_db.upgrade_session_2fa(sid)
        assert first is True
        assert second is False

    async def test_print_token_replay_is_rejected(self, auth_client):
        user = await _register(auth_client)
        token = await mint_print_token(
            user_id=user["user_id"], route="/api/v1/resumes", entity_id="missing-resume"
        )
        async with await _fresh_client() as render:
            r1 = await render.get(
                "/api/v1/resumes",
                params={"resume_id": "missing-resume"},
                headers={"X-Print-Token": token},
            )
            assert r1.status_code == 404  # guard passed the first time

            r2 = await render.get(
                "/api/v1/resumes",
                params={"resume_id": "missing-resume"},
                headers={"X-Print-Token": token},
            )
            assert r2.status_code == 401
            assert r2.json() == {"detail": "Not authenticated"}


# ---------------------------------------------------------------------------
# Storage: raw secrets never land in any column
# ---------------------------------------------------------------------------


async def _dump_all_tables(db) -> str:
    from sqlalchemy import text

    engine = db._sync_engine  # sync side shares the test database
    with engine.connect() as conn:
        tables = [
            row[0]
            for row in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ]
        parts = []
        for table in tables:
            rows = conn.execute(text(f'SELECT * FROM "{table}"')).fetchall()
            parts.append(f"-- {table}: {rows}")
    return "\n".join(parts)


class TestNoRawSecretsAtRest:
    async def test_tokens_and_codes_are_hashed_or_encrypted(
        self, auth_client, isolated_db
    ):
        await _register(auth_client)
        secret, codes = await _enable_2fa(auth_client)

        raw_access = auth_client.cookies.get(ACCESS_COOKIE)
        raw_refresh = auth_client.cookies.get(REFRESH_COOKIE)
        assert raw_access and raw_refresh

        dump = await _dump_all_tables(isolated_db)

        # The digests ARE stored (sanity: we are looking at the right data)…
        assert hash_token(raw_access) in dump
        assert hash_token(raw_refresh) in dump
        normalized_code = normalize_recovery_code(codes[0])
        assert sha256_hex(normalized_code) in dump

        # …but the raw secrets are nowhere.
        assert raw_access not in dump
        assert raw_refresh not in dump
        assert codes[0] not in dump
        assert normalized_code not in dump
        assert secret not in dump
        # And the TOTP secret only exists in encrypted form.
        user = await isolated_db.get_user_by_email(EMAIL)
        assert user["totp_secret_enc"] and user["totp_secret_enc"].startswith("v1:")
