"""Tests for MCP OAuth (PKCE, state management)."""

import pytest
from app.services.mcp.oauth.pkce import (
    generate_code_verifier,
    generate_code_challenge,
    generate_pkce_pair,
)
from app.services.mcp.oauth.state import (
    generate_oauth_state,
    validate_oauth_state,
    OAuthState,
    STATE_EXPIRY_SECONDS,
)
from app.services.mcp.errors import MCPOAuthError


class TestPKCE:
    """Test PKCE code_verifier and code_challenge generation."""

    def test_verifier_length(self):
        verifier = generate_code_verifier()
        assert 43 <= len(verifier) <= 128

    def test_verifier_custom_length(self):
        verifier = generate_code_verifier(length=64)
        assert len(verifier) == 64

    def test_verifier_characters(self):
        import string
        verifier = generate_code_verifier()
        valid_chars = set(string.ascii_letters + string.digits + "-._~")
        assert all(c in valid_chars for c in verifier)

    def test_challenge_length(self):
        _, challenge = generate_pkce_pair()
        # Base64url encoded SHA-256 is always 43 characters
        assert len(challenge) == 43

    def test_challenge_is_base64url(self):
        _, challenge = generate_pkce_pair()
        import base64
        # Should not raise
        decoded = base64.urlsafe_b64decode(challenge + "==")
        assert len(decoded) == 32  # SHA-256 is 32 bytes

    def test_pair_is_deterministic(self):
        verifier1, challenge1 = generate_pkce_pair()
        verifier2, challenge2 = generate_pkce_pair()
        # Different verifiers should produce different challenges
        assert verifier1 != verifier2
        assert challenge1 != challenge2

    def test_challenge_from_verifier(self):
        verifier = generate_code_verifier()
        challenge = generate_code_challenge(verifier)
        # Verify it's the correct SHA-256 hash
        import hashlib
        import base64
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        assert challenge == expected


class TestOAuthState:
    """State generation/validation — DB-backed single-use (auth plan §4.2)."""

    async def test_generate_and_validate(self, isolated_db):
        state = await generate_oauth_state(
            user_id="user1",
            server_id="mcp_server1",
            code_verifier="test_verifier_123",
            redirect_uri="http://localhost:3000/callback",
        )
        result = await validate_oauth_state(state, "user1", "mcp_server1")
        assert isinstance(result, OAuthState)
        assert result.state_id is not None
        assert result.user_id == "user1"
        assert result.server_id == "mcp_server1"
        assert result.code_verifier == "test_verifier_123"
        assert result.redirect_uri == "http://localhost:3000/callback"

    async def test_replay_rejected(self, isolated_db):
        """The regression this fix exists for: a consumed state must fail."""
        state = await generate_oauth_state(
            user_id="user1", server_id="mcp_server1",
            code_verifier="v", redirect_uri="http://localhost/cb",
        )
        first = await validate_oauth_state(state, "user1", "mcp_server1")
        assert isinstance(first, OAuthState)
        replay = await validate_oauth_state(state, "user1", "mcp_server1")
        assert isinstance(replay, str)
        assert "already been used" in replay

    async def test_wrong_user_rejected(self, isolated_db):
        state = await generate_oauth_state(
            user_id="user1",
            server_id="mcp_server1",
            code_verifier="verifier",
            redirect_uri="http://localhost:3000/callback",
        )
        result = await validate_oauth_state(state, "wrong_user", "mcp_server1")
        assert isinstance(result, str)
        assert "different user" in result

    async def test_wrong_server_rejected(self, isolated_db):
        state = await generate_oauth_state(
            user_id="user1",
            server_id="mcp_server1",
            code_verifier="verifier",
            redirect_uri="http://localhost:3000/callback",
        )
        result = await validate_oauth_state(state, "user1", "wrong_server")
        assert isinstance(result, str)
        assert "different server" in result

    async def test_expired_state_rejected(self, isolated_db):
        from app.auth.hashing import sha256_hex
        from app.auth.tokens import iso_after_seconds
        from app.crypto import encrypt
        import json

        raw = "expired-state-raw-value"
        payload = {
            "state_id": "sid",
            "user_id": "user1",
            "server_id": "mcp_server1",
            "code_verifier": "verifier",
            "redirect_uri": "http://localhost:3000/callback",
        }
        await isolated_db.create_auth_state(
            state_hash=sha256_hex(raw),
            kind="mcp_oauth",
            user_id="user1",
            server_id="mcp_server1",
            payload_enc=encrypt(json.dumps(payload)),
            expires_at=iso_after_seconds(-STATE_EXPIRY_SECONDS - 1),
        )
        result = await validate_oauth_state(raw, "user1", "mcp_server1")
        assert isinstance(result, str)
        assert "expired" in result

    async def test_unknown_state_rejected(self, isolated_db):
        result = await validate_oauth_state("invalid_state", "user1", "mcp_server1")
        assert isinstance(result, str)
        assert "not found" in result

    async def test_state_is_unique(self, isolated_db):
        state1 = await generate_oauth_state("user1", "mcp1", "v1", "http://localhost/cb")
        state2 = await generate_oauth_state("user1", "mcp1", "v1", "http://localhost/cb")
        assert state1 != state2

    async def test_state_preserves_all_data(self, isolated_db):
        verifier = "my_custom_verifier_12345"
        redirect = "https://example.com/callback"
        state = await generate_oauth_state("user1", "mcp1", verifier, redirect)
        result = await validate_oauth_state(state, "user1", "mcp1")
        assert isinstance(result, OAuthState)
        assert result.code_verifier == verifier
        assert result.redirect_uri == redirect
