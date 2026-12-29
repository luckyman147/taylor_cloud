"""Access-token JWT mint/verify (auth plan §4.1).

Anti-theater — each test must fail when its mechanism breaks:
- claims round-trip (sub/sid/two_fa) with a bounded 15-min exp
- tampered signature / wrong secret / expired / alg=none / missing claim
  ⇒ None (the middleware's whole gate rests on this)
- empty secret ⇒ nothing ever verifies (fail-closed)
"""

from datetime import datetime, timedelta, timezone
import base64
import json

import jwt as pyjwt
import pytest

from app.auth.tokens import JWT_ALGORITHM, mint_access_jwt, verify_access_jwt
from app.config import settings

SECRET = "unit-test-secret-0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch):
    monkeypatch.setattr(settings, "auth_jwt_secret", SECRET)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(part: str) -> bytes:
    pad = "=" * (-len(part) % 4)
    return base64.urlsafe_b64decode(part + pad)


class TestMintVerify:
    def test_full_session_roundtrip(self):
        token = mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=True)
        claims = verify_access_jwt(token)
        assert claims is not None
        assert claims["sub"] == "u-1"
        assert claims["sid"] == "s-1"
        assert claims["two_fa"] is True
        now = datetime.now(timezone.utc).timestamp()
        assert now < claims["exp"] <= now + 15 * 60 + 5  # ACCESS_TTL + leeway

    def test_partial_session_claim(self):
        token = mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=False)
        claims = verify_access_jwt(token)
        assert claims is not None
        assert claims["two_fa"] is False

    def test_tampered_payload_rejected(self):
        token = mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=True)
        header, payload, sig = token.split(".")
        body = json.loads(_b64url_decode(payload))
        body["two_fa"] = False  # privilege-escalation attempt in reverse
        forged = f"{header}.{_b64url(json.dumps(body).encode())}.{sig}"
        assert verify_access_jwt(forged) is None

    def test_wrong_secret_rejected(self, monkeypatch):
        token = mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=True)
        monkeypatch.setattr(settings, "auth_jwt_secret", SECRET + "-other")
        assert verify_access_jwt(token) is None

    def test_expired_rejected(self):
        past = datetime.now(timezone.utc) - timedelta(minutes=10)
        token = pyjwt.encode(
            {
                "sub": "u-1",
                "sid": "s-1",
                "two_fa": True,
                "iat": int(past.timestamp()),
                "exp": int((past + timedelta(seconds=50)).timestamp()),  # past + 50s
            },
            SECRET,
            algorithm=JWT_ALGORITHM,
        )
        assert verify_access_jwt(token) is None  # expired beyond the 5 s leeway

    def test_alg_none_rejected(self):
        header = _b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode())
        payload = _b64url(
            json.dumps(
                {"sub": "u-1", "sid": "s-1", "two_fa": True, "iat": 0, "exp": 4102444800}
            ).encode()
        )
        assert verify_access_jwt(f"{header}.{payload}.") is None

    def test_missing_required_claim_rejected(self):
        now = datetime.now(timezone.utc)
        token = pyjwt.encode(
            {
                "sub": "u-1",  # no sid
                "two_fa": True,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            SECRET,
            algorithm=JWT_ALGORITHM,
        )
        assert verify_access_jwt(token) is None

    def test_garbage_and_empty_inputs_rejected(self):
        assert verify_access_jwt("") is None
        assert verify_access_jwt("not.a.jwt") is None
        assert verify_access_jwt("a.b.c") is None

    def test_empty_secret_fails_closed(self, monkeypatch):
        token = mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=True)
        # Unconfigure the key: nothing verifies, and pyjwt refuses to sign.
        monkeypatch.setattr(settings, "auth_jwt_secret", "")
        assert verify_access_jwt(token) is None
        with pytest.raises(pyjwt.InvalidKeyError):  # type: ignore[attr-defined]
            mint_access_jwt(user_id="u-1", session_id="s-1", two_fa=True)
