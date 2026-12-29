"""Auth API integration tests (auth plan §11.4) — runs with AUTH on.

The suite default is AUTH off (conftest header); every test here opts in via
the ``auth_client`` fixture (isolated DB + ``AUTH_ENABLED=True`` + fresh
rate-limit windows).

Anti-theater bar: each assertion must fail when its mechanism breaks —
uniform bodies, cookie-only tokens, partial-session restrictions, claim-first
OAuth state, print-token scope.
"""

from httpx import ASGITransport, AsyncClient

import pyotp

from app.auth.hashing import (
    INVALID_2FA,
    INVALID_CREDENTIALS,
    RATE_LIMITED,
    TWO_FACTOR_REQUIRED,
)
from app.auth.sessions import ACCESS_COOKIE, LAST_LOGIN_COOKIE, REFRESH_COOKIE
from app.auth.tokens import mint_print_token
from app.config import settings
from app.main import app

EMAIL = "alice@example.com"
USERNAME = "alice"
PASSWORD = "correct horse battery 12"
NEW_PASSWORD = "another correct horse 99"


async def _register(client: AsyncClient, **overrides) -> dict:
    payload = {"email": EMAIL, "username": USERNAME, "password": PASSWORD}
    payload.update(overrides)
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


async def _fresh_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _enable_2fa(client: AsyncClient) -> tuple[str, list[str]]:
    """Enroll + activate TOTP on the current full session.

    Returns (secret, recovery_codes).
    """
    resp = await client.post("/api/v1/auth/2fa/enroll")
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await client.post(
        "/api/v1/auth/2fa/activate", json={"code": pyotp.TOTP(secret).now()}
    )
    assert resp.status_code == 200, resp.text
    return secret, resp.json()["codes"]


# ---------------------------------------------------------------------------
# AUTH_ENABLED=false behavior (the default every legacy test relies on)
# ---------------------------------------------------------------------------


class TestAuthDisabled:
    async def test_synthetic_local_user_and_open_guard(self, isolated_db):
        async with await _fresh_client() as client:
            resp = await client.get("/api/v1/auth/sessions")
            assert resp.status_code == 200  # guard is a no-op
            assert resp.json() == {"sessions": []}

            me = await client.get("/api/v1/auth/me")
            assert me.status_code == 200
            body = me.json()
            assert body["auth_enabled"] is False
            assert body["user"]["user_id"] == "local"
            assert settings.auth_enabled is False


# ---------------------------------------------------------------------------
# Register / login / logout
# ---------------------------------------------------------------------------


class TestRegister:
    async def test_register_signs_in_and_stays_cookie_only(self, auth_client):
        user = await _register(auth_client)

        assert user["role"] == "owner"  # first account on a fresh DB
        assert user["email"] == EMAIL  # stored casefolded
        assert auth_client.cookies.get(ACCESS_COOKIE)
        assert auth_client.cookies.get(REFRESH_COOKIE)

        # Tokens never appear in JSON bodies (plan §4.1).
        raw = (await auth_client.get("/api/v1/auth/me")).text
        assert ACCESS_COOKIE not in raw
        assert REFRESH_COOKIE not in raw

        me = await auth_client.get("/api/v1/auth/me")
        body = me.json()
        assert body["auth_enabled"] is True
        assert body["user"]["user_id"] == user["user_id"]

    async def test_duplicate_identity_conflicts_are_case_insensitive(self, auth_client):
        await _register(auth_client)

        # Same email, different username → 409 (email UNIQUE, casefolded).
        resp = await auth_client.post(
            "/api/v1/auth/register",
            json={"email": EMAIL.upper(), "username": "othername", "password": PASSWORD},
        )
        assert resp.status_code == 409

        # Same username, different email → 409.
        resp = await auth_client.post(
            "/api/v1/auth/register",
            json={"email": "bob@example.com", "username": USERNAME, "password": PASSWORD},
        )
        assert resp.status_code == 409

    async def test_validation_rejections(self, auth_client):
        cases = [
            {"email": EMAIL, "username": "ab", "password": PASSWORD},          # too short
            {"email": EMAIL, "username": "alice!", "password": PASSWORD},      # bad chars
            {"email": "not-an-email", "username": "alice", "password": PASSWORD},
            {"email": EMAIL, "username": "alice", "password": "short"},        # < 12 chars
        ]
        for payload in cases:
            resp = await auth_client.post("/api/v1/auth/register", json=payload)
            assert resp.status_code == 422, payload


class TestLogin:
    async def test_failures_are_uniform_and_reveal_nothing(self, auth_client):
        await _register(auth_client)

        ghost = await auth_client.post(
            "/api/v1/auth/login",
            json={"identifier": "ghost_user", "password": "whatever-12345"},
        )
        wrong = await auth_client.post(
            "/api/v1/auth/login",
            json={"identifier": USERNAME, "password": "wrong-password-123"},
        )
        assert ghost.status_code == wrong.status_code == 401
        assert ghost.json() == wrong.json() == {"detail": INVALID_CREDENTIALS}

    async def test_login_and_logout_session_lifecycle(self, auth_client):
        await _register(auth_client)
        out = await auth_client.post("/api/v1/auth/logout")
        assert out.status_code == 200
        assert auth_client.cookies.get(ACCESS_COOKIE) is None
        assert auth_client.cookies.get(REFRESH_COOKIE) is None

        anon_me = await auth_client.get("/api/v1/auth/me")
        assert anon_me.json()["user"] is None

        resp = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["two_fa_required"] is False
        assert auth_client.cookies.get(ACCESS_COOKIE)
        assert auth_client.cookies.get(REFRESH_COOKIE)

        me = await auth_client.get("/api/v1/auth/me")
        assert me.json()["user"]["username"] == USERNAME

    async def test_last_login_cookie_tracks_password_and_survives_logout(self, auth_client):
        """The readable rm_last_login hint drives the login page's "last used"
        tag: set on real logins only, never on register/failure, and it must
        outlive logout so the next /login visit can still show it."""
        await _register(auth_client)
        assert auth_client.cookies.get(LAST_LOGIN_COOKIE) is None  # register ≠ login

        wrong = await auth_client.post(
            "/api/v1/auth/login",
            json={"identifier": USERNAME, "password": "wrong-password-123"},
        )
        assert wrong.status_code == 401
        assert auth_client.cookies.get(LAST_LOGIN_COOKIE) is None  # no hint on failure

        resp = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert resp.status_code == 200
        assert auth_client.cookies.get(LAST_LOGIN_COOKIE) == "password"

        out = await auth_client.post("/api/v1/auth/logout")
        assert out.status_code == 200
        assert auth_client.cookies.get(ACCESS_COOKIE) is None
        assert auth_client.cookies.get(LAST_LOGIN_COOKIE) == "password"

    async def test_anonymous_guarded_route_gets_uniform_401(self, auth_client):
        resp = await auth_client.get("/api/v1/resumes")
        assert resp.status_code == 401
        assert resp.json() == {"detail": "Not authenticated"}

    async def test_attempt_window_blocks_after_five_failures(
        self, auth_client, isolated_db
    ):
        from app.auth import rate_limit

        await _register(auth_client)
        for _ in range(5):
            resp = await auth_client.post(
                "/api/v1/auth/login",
                json={"identifier": USERNAME, "password": "wrong-password-123"},
            )
            assert resp.status_code == 401

        blocked = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert blocked.status_code == 429
        assert blocked.json() == {"detail": RATE_LIMITED}
        assert int(blocked.headers["Retry-After"]) >= 1

        # Even the window is not the only barrier: after clearing it, the
        # account lockout on users.locked_until still refuses the login.
        rate_limit.reset_attempts("login_id", USERNAME)
        locked = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert locked.status_code == 429
        assert locked.json() == {"detail": RATE_LIMITED}
        assert 1 <= int(locked.headers["Retry-After"]) <= rate_limit.LOCKOUT_CAP_S

        user = await isolated_db.get_user_by_email(EMAIL)
        assert user["failed_attempts"] >= rate_limit.LOGIN_ACCOUNT_LIMIT
        assert user["locked_until"]


# ---------------------------------------------------------------------------
# 2FA (Google Authenticator / TOTP)
# ---------------------------------------------------------------------------


class TestTwoFactor:
    async def test_enroll_activate_cycle(self, auth_client):
        await _register(auth_client)

        bad = await auth_client.post("/api/v1/auth/2fa/activate", json={"code": "000000"})
        assert bad.status_code == 401
        assert bad.json() == {"detail": INVALID_2FA}

        _secret, codes = await _enable_2fa(auth_client)
        assert len(codes) == 10
        assert all(len(c.replace("-", "")) == 12 for c in codes)

        again = await auth_client.post("/api/v1/auth/2fa/enroll")
        assert again.status_code == 409

        remaining = await auth_client.get("/api/v1/auth/2fa/recovery-codes")
        assert remaining.status_code == 200
        assert remaining.json() == {"remaining": 10}

    async def test_enroll_is_idempotent_until_forced(self, auth_client):
        await _register(auth_client)

        first = await auth_client.post("/api/v1/auth/2fa/enroll")
        assert first.status_code == 200, first.text
        secret = first.json()["secret"]

        # Re-click / page refresh while pending → same secret, same QR.
        again = await auth_client.post("/api/v1/auth/2fa/enroll")
        assert again.status_code == 200, again.text
        assert again.json()["secret"] == secret

        # "Start over" rotates the pending secret.
        rotated = await auth_client.post("/api/v1/auth/2fa/enroll", json={"force": True})
        assert rotated.status_code == 200, rotated.text
        new_secret = rotated.json()["secret"]
        assert new_secret != secret

        # A code from the pre-rotation entry is rejected…
        stale = await auth_client.post(
            "/api/v1/auth/2fa/activate", json={"code": pyotp.TOTP(secret).now()}
        )
        assert stale.status_code == 401
        assert stale.json() == {"detail": INVALID_2FA}

        # …and the rotated secret activates normally.
        fresh = await auth_client.post(
            "/api/v1/auth/2fa/activate", json={"code": pyotp.TOTP(new_secret).now()}
        )
        assert fresh.status_code == 200, fresh.text
        assert len(fresh.json()["codes"]) == 10

    async def test_partial_session_is_restricted_until_verified(self, auth_client):
        await _register(auth_client)
        secret, _codes = await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")

        login = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert login.status_code == 200
        assert login.json()["two_fa_required"] is True
        assert auth_client.cookies.get(ACCESS_COOKIE)
        assert auth_client.cookies.get(REFRESH_COOKIE) is None  # no refresh yet

        # Partial session: app data is out of reach, /auth/me reads anonymous.
        guarded = await auth_client.get("/api/v1/resumes")
        assert guarded.status_code == 401
        assert guarded.json() == {"detail": TWO_FACTOR_REQUIRED}
        me = await auth_client.get("/api/v1/auth/me")
        assert me.json()["user"] is None

        # Sensitive /auth endpoints demand a full session.
        full_only = await auth_client.get("/api/v1/auth/sessions")
        assert full_only.status_code == 401

        bad_code = await auth_client.post(
            "/api/v1/auth/2fa/verify", json={"code": "000000"}
        )
        assert bad_code.status_code == 401
        assert bad_code.json() == {"detail": INVALID_2FA}

        ok = await auth_client.post(
            "/api/v1/auth/2fa/verify", json={"code": pyotp.TOTP(secret).now()}
        )
        assert ok.status_code == 200
        assert auth_client.cookies.get(REFRESH_COOKIE)  # upgrade issues refresh

        after = await auth_client.get("/api/v1/resumes/list")
        assert after.status_code == 200

    async def test_recovery_code_completes_login_once(self, auth_client):
        await _register(auth_client)
        _secret, codes = await _enable_2fa(auth_client)
        await auth_client.post("/api/v1/auth/logout")
        await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )

        ok = await auth_client.post("/api/v1/auth/2fa/verify", json={"code": codes[0]})
        assert ok.status_code == 200

        remaining = await auth_client.get("/api/v1/auth/2fa/recovery-codes")
        assert remaining.json() == {"remaining": 9}

    async def test_disable_requires_password_and_code(self, auth_client):
        await _register(auth_client)
        secret, _codes = await _enable_2fa(auth_client)

        wrong_pw = await auth_client.post(
            "/api/v1/auth/2fa/disable",
            json={"password": "wrong-password-123", "code": pyotp.TOTP(secret).now()},
        )
        assert wrong_pw.status_code == 401
        assert wrong_pw.json() == {"detail": INVALID_CREDENTIALS}

        ok = await auth_client.post(
            "/api/v1/auth/2fa/disable",
            json={"password": PASSWORD, "code": pyotp.TOTP(secret).now()},
        )
        assert ok.status_code == 200

        me = await auth_client.get("/api/v1/auth/me")
        assert me.json()["user"]["totp_enabled"] is False


# ---------------------------------------------------------------------------
# Password + sessions
# ---------------------------------------------------------------------------


class TestPasswordAndSessions:
    async def test_password_change_invalidates_old_password(self, auth_client):
        await _register(auth_client)
        resp = await auth_client.post(
            "/api/v1/auth/password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert resp.status_code == 200

        await auth_client.post("/api/v1/auth/logout")
        old = await auth_client.post(
            "/api/v1/auth/login", json={"identifier": USERNAME, "password": PASSWORD}
        )
        assert old.status_code == 401

        new = await auth_client.post(
            "/api/v1/auth/login",
            json={"identifier": USERNAME, "password": NEW_PASSWORD},
        )
        assert new.status_code == 200

    async def test_sessions_list_and_cross_client_revoke(self, auth_client):
        await _register(auth_client)  # session A lives in auth_client's jar

        client_b = await _fresh_client()
        async with client_b:
            login_b = await client_b.post(
                "/api/v1/auth/login",
                json={"identifier": USERNAME, "password": PASSWORD},
            )
            assert login_b.status_code == 200

            listed = await auth_client.get("/api/v1/auth/sessions")
            assert listed.status_code == 200
            sessions = listed.json()["sessions"]
            assert len(sessions) == 2
            current_ids = [s["session_id"] for s in sessions if s["current"]]
            assert len(current_ids) == 1
            other = next(s for s in sessions if not s["current"])

            rev = await auth_client.delete(f"/api/v1/auth/sessions/{other['session_id']}")
            assert rev.status_code == 200
            assert rev.json()["was_current"] is False

            # B's session (its whole family) is dead now.
            b_blocked = await client_b.get("/api/v1/auth/sessions")
            assert b_blocked.status_code == 401

            # Revoking someone else's session id → 404.
            missing = await auth_client.delete("/api/v1/auth/sessions/nope")
            assert missing.status_code == 404


# ---------------------------------------------------------------------------
# Google OAuth (claim-first state)
# ---------------------------------------------------------------------------


def _enable_google(monkeypatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-client-secret")


class TestGoogleOAuth:
    async def test_not_configured_returns_404(self, auth_client, monkeypatch):
        monkeypatch.setattr(settings, "google_client_id", "")
        monkeypatch.setattr(settings, "google_client_secret", "")
        resp = await auth_client.get("/api/v1/auth/google/start")
        assert resp.status_code == 404

    async def test_start_and_callback_provision_a_user(
        self, auth_client, monkeypatch, isolated_db
    ):
        _enable_google(monkeypatch)
        calls = {"n": 0}

        async def fake_exchange(request, code, verifier):
            calls["n"] += 1
            assert code == "fake-code"
            assert verifier  # PKCE verifier came from the state row
            return {
                "sub": "google-sub-1",
                "email": "Googler@Example.com",
                "email_verified": True,
            }

        monkeypatch.setattr("app.auth.google_oauth._exchange_code", fake_exchange)

        start = await auth_client.get("/api/v1/auth/google/start")
        assert start.status_code == 307
        location = start.headers["location"]
        assert location.startswith("https://accounts.google.com/")
        assert "state=" in location
        from urllib.parse import parse_qs, urlparse

        state = parse_qs(urlparse(location).query)["state"][0]
        assert auth_client.cookies.get("rm_oauth_state") == state

        cb = await auth_client.get(
            "/api/v1/auth/google/callback", params={"state": state, "code": "fake-code"}
        )
        assert cb.status_code == 307
        assert cb.headers["location"] == settings.frontend_url.rstrip("/") + "/"
        assert auth_client.cookies.get(ACCESS_COOKIE)
        assert calls["n"] == 1

        me = await auth_client.get("/api/v1/auth/me")
        assert me.json()["user"]["email"] == "googler@example.com"

        identity = await isolated_db.get_identity("google", "google-sub-1")
        assert identity is not None

        events = await isolated_db.list_auth_events(me.json()["user"]["user_id"])
        assert any(e["event"] == "login" and e["detail"] == "google" for e in events)


# ---------------------------------------------------------------------------
# Print token (plan §6.7): cookie-less, scoped, single-use
# ---------------------------------------------------------------------------


class TestPrintToken:
    async def test_scoped_get_via_header_and_query_param(self, auth_client):
        user = await _register(auth_client)
        uid = user["user_id"]

        # The render fetches with NO cookies — the token is the only identity.
        async with await _fresh_client() as anon:
            token = await mint_print_token(
                user_id=uid, route="/api/v1/resumes", entity_id="missing-resume"
            )
            resp = await anon.get(
                "/api/v1/resumes",
                params={"resume_id": "missing-resume"},
                headers={"X-Print-Token": token},
            )
            assert resp.status_code == 404  # guard passed; handler: no such resume

            # Query-param form (guard accepts both transports).
            token2 = await mint_print_token(
                user_id=uid, route="/api/v1/resumes", entity_id="missing-resume"
            )
            resp2 = await anon.get(
                "/api/v1/resumes",
                params={"resume_id": "missing-resume", "print_token": token2},
            )
            assert resp2.status_code == 404

            # No token at all → uniform 401.
            anon_only = await anon.get(
                "/api/v1/resumes", params={"resume_id": "missing-resume"}
            )
            assert anon_only.status_code == 401
            assert anon_only.json() == {"detail": "Not authenticated"}

    async def test_scope_mismatch_is_rejected(self, auth_client):
        user = await _register(auth_client)
        token = await mint_print_token(
            user_id=user["user_id"], route="/api/v1/resumes", entity_id="other-resume"
        )
        async with await _fresh_client() as anon:
            resp = await anon.get(
                "/api/v1/resumes",
                params={"resume_id": "missing-resume"},
                headers={"X-Print-Token": token},
            )
        assert resp.status_code == 401
        assert resp.json() == {"detail": "Not authenticated"}
