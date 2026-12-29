"""Resolver for email delivery configurations across multiple accounts."""

import logging
from typing import Any

from app.config import get_api_keys_from_config, load_config_file
from app.crypto import decrypt
from app.database import db
from app.services.email_sender import EmailDeliveryConfig

logger = logging.getLogger(__name__)

PROVIDER_DEFAULT_HOSTS = {
    "outlook": "smtp-mail.outlook.com",
    "gmail": "smtp.gmail.com",
}


def _resolve_from_legacy() -> EmailDeliveryConfig:
    """Build SMTP delivery config from legacy settings + encrypted key store."""
    config = load_config_file()
    keys = get_api_keys_from_config()
    return EmailDeliveryConfig(
        smtp_host=str(config.get("smtp_host", "") or ""),
        smtp_port=int(config.get("smtp_port", 587) or 587),
        sender_email=str(config.get("sender_email", "") or ""),
        sender_name=config.get("sender_name") or None,
        password=keys.get("smtp", ""),
        use_tls=bool(config.get("use_tls", True)),
    )


def _get_val(account: Any, key: str, default: Any = None) -> Any:
    """Retrieve attribute or dict key uniformly."""
    if isinstance(account, dict):
        return account.get(key, default)
    return getattr(account, key, default)


async def resolve_delivery_config(
    account_id: str | None = None,
) -> EmailDeliveryConfig:
    """Resolve SMTP delivery config for an explicit account or the user default."""
    account = None
    if account_id:
        account = await db.get_email_account(account_id, include_secrets=True)
        if not account:
            raise ValueError(f"Email account '{account_id}' not found.")
    else:
        account = await db.get_default_email_account(include_secrets=True)

    if not account:
        return _resolve_from_legacy()

    provider = _get_val(account, "provider", "smtp")
    host = _get_val(account, "smtp_host") or PROVIDER_DEFAULT_HOSTS.get(provider, "")
    enc_pass = _get_val(account, "encrypted_password")
    password = decrypt(enc_pass) if enc_pass else ""

    return EmailDeliveryConfig(
        smtp_host=host,
        smtp_port=int(_get_val(account, "smtp_port", 587) or 587),
        sender_email=str(_get_val(account, "email", "")),
        sender_name=_get_val(account, "display_name") or None,
        password=password,
        use_tls=bool(_get_val(account, "use_tls", True)),
    )
