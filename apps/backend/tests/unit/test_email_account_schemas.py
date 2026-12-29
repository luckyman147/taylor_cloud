import pytest
from app.schemas.email import (
    EmailAccountCreateRequest,
    EmailAccountUpdateRequest,
    EmailAccountResponse,
)

def test_email_account_create_schema():
    req = EmailAccountCreateRequest(
        provider="outlook",
        email="user@outlook.com",
        display_name="User Name",
        smtp_host="smtp-mail.outlook.com",
        smtp_port=587,
        password="app-password-123",
        is_default=True,
    )
    assert req.provider == "outlook"
    assert req.email == "user@outlook.com"
    assert req.is_default is True
    assert req.password == "app-password-123"

def test_email_account_update_schema():
    req = EmailAccountUpdateRequest(
        display_name="New Name",
        is_default=False,
    )
    assert req.display_name == "New Name"
    assert req.is_default is False

def test_email_account_response_hides_password():
    resp = EmailAccountResponse(
        account_id="acc-1",
        provider="outlook",
        email="user@outlook.com",
        display_name="User Name",
        has_password=True,
        has_oauth=False,
        is_default=True,
    )
    assert not hasattr(resp, "password")
    assert resp.has_password is True
    assert resp.has_oauth is False
