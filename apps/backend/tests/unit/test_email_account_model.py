import pytest
from app.models import EmailAccount

def test_email_account_model_fields():
    account = EmailAccount(
        account_id="acc-123",
        provider="outlook",
        email="test@outlook.com",
        display_name="Test User",
        is_default=True,
        smtp_host="smtp-mail.outlook.com",
        smtp_port=587,
        use_tls=True,
    )
    assert account.account_id == "acc-123"
    assert account.provider == "outlook"
    assert account.email == "test@outlook.com"
    assert account.display_name == "Test User"
    assert account.is_default is True
    assert account.smtp_host == "smtp-mail.outlook.com"
    assert account.smtp_port == 587
    assert account.use_tls is True
