"""Platform SMTP + verification mail (Phase 6, plan §6/§7).

Email verification hard-blocks registration/login **only when a platform
SMTP is configured** — with no sender the app must never lock operators (or
a fresh dev box) out of signups. The platform sender is deliberately the
*owner's* ``user_settings`` row plus the *owner's* encrypted ``smtp`` api-key
row: a member's SMTP settings feed their outreach emails only, never system
mail, and an anonymous register/login can't be steered by anyone's config.
"""

import logging

from app.config import settings
from app.services.email_sender import EmailDeliveryConfig, OutgoingEmail, send_email

logger = logging.getLogger(__name__)


async def platform_smtp_config() -> EmailDeliveryConfig | None:
    """Owner-scoped SMTP config + password, or None when incomplete."""
    from app import crypto
    from app.database import db

    owner = await db.find_owner_user()
    if owner is None:
        return None
    uid = owner["user_id"]

    stored = await db.get_user_settings(uid) or {}
    password = ""
    for row in db.get_api_key_rows():
        if row.get("user_id") == uid and row.get("provider") == "smtp" and row.get("ciphertext"):
            try:
                password = crypto.decrypt_any(uid, row["ciphertext"]) or ""
            except Exception:  # noqa: BLE001 — a dead key just means unconfigured
                password = ""
            break

    cfg = EmailDeliveryConfig(
        smtp_host=str(stored.get("smtp_host", "") or ""),
        smtp_port=int(stored.get("smtp_port", 587) or 587),
        sender_email=str(stored.get("sender_email", "") or ""),
        sender_name=(stored.get("sender_name") or None),
        password=password,
        use_tls=bool(stored.get("use_tls", True)),
    )
    if not cfg.smtp_host or not cfg.sender_email or not cfg.password:
        return None
    return cfg


async def platform_smtp_configured() -> bool:
    """True when owner host + sender + password are all present."""
    return (await platform_smtp_config()) is not None


async def send_verification_email(user: dict) -> bool:
    """Best-effort verification mail. Never raises — registration must not
    500 on an SMTP hiccup; the account can always hit resend later."""
    from app.auth.tokens import mint_email_verify_token

    cfg = await platform_smtp_config()
    if cfg is None:
        return False

    token = mint_email_verify_token(str(user["user_id"]))
    link = f"{settings.frontend_url.rstrip('/')}/verify-email?token={token}"
    email = OutgoingEmail(
        to_email=str(user["email"]),
        subject="Verify your email address",
        body=(
            "Confirm your email address to activate your account.\n\n"
            f"Open this link to verify: {link}\n\n"
            "The link expires in 24 hours. If you didn't create an account, "
            "you can safely ignore this email."
        ),
    )
    try:
        await send_email(cfg, email)
        logger.info("Verification email sent to %s", user["email"])
        return True
    except Exception as exc:  # noqa: BLE001 — SMTP/network failures are expected
        logger.warning("Verification email to %s failed: %s", user["email"], exc)
        return False
