"""Unit tests for multi-account email delivery config resolver."""

import pytest
from unittest.mock import AsyncMock, patch

from app.crypto import encrypt
from app.models import EmailAccount
from app.services.email.resolver import resolve_delivery_config


@pytest.mark.asyncio
async def test_resolve_delivery_config_by_account_id():
    mock_account = EmailAccount(
        account_id="acc-123",
        provider="outlook",
        email="test@outlook.com",
        display_name="Test User",
        smtp_host=None,
        smtp_port=587,
        use_tls=True,
        encrypted_password=encrypt("secret-app-pass"),
        is_default=True,
    )
    with patch("app.services.email.resolver.db.get_email_account", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_account
        cfg = await resolve_delivery_config("acc-123")

    assert cfg.sender_email == "test@outlook.com"
    assert cfg.sender_name == "Test User"
    assert cfg.smtp_host == "smtp-mail.outlook.com"
    assert cfg.smtp_port == 587
    assert cfg.password == "secret-app-pass"
    assert cfg.use_tls is True


@pytest.mark.asyncio
async def test_resolve_delivery_config_default_account():
    mock_account = EmailAccount(
        account_id="acc-default",
        provider="gmail",
        email="default@gmail.com",
        display_name="Default Sender",
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        use_tls=True,
        encrypted_password=encrypt("gmail-token"),
        is_default=True,
    )
    with patch("app.services.email.resolver.db.get_default_email_account", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_account
        cfg = await resolve_delivery_config(None)

    assert cfg.sender_email == "default@gmail.com"
    assert cfg.smtp_host == "smtp.gmail.com"
    assert cfg.password == "gmail-token"


@pytest.mark.asyncio
async def test_resolve_delivery_config_fallback_legacy():
    with patch("app.services.email.resolver.db.get_default_email_account", new_callable=AsyncMock) as mock_get, \
         patch("app.services.email.resolver.load_config_file") as mock_cfg, \
         patch("app.services.email.resolver.get_api_keys_from_config") as mock_keys:
        mock_get.return_value = None
        mock_cfg.return_value = {
            "smtp_host": "legacy.host.com",
            "smtp_port": 587,
            "sender_email": "legacy@host.com",
            "sender_name": "Legacy Sender",
            "use_tls": True,
        }
        mock_keys.return_value = {"smtp": "legacy-pass"}

        cfg = await resolve_delivery_config(None)

    assert cfg.sender_email == "legacy@host.com"
    assert cfg.smtp_host == "legacy.host.com"
    assert cfg.password == "legacy-pass"
