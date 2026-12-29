"""Pydantic schemas for multi-account email integration."""

from pydantic import BaseModel, EmailStr, Field


class EmailAccountCreateRequest(BaseModel):
    """Payload to create a new email account."""

    provider: str = Field(default="smtp", pattern="^(smtp|outlook|gmail)$")
    email: EmailStr
    display_name: str = ""
    is_default: bool = False
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    use_tls: bool = True
    password: str | None = None
    email_signature: str | None = Field(default=None, max_length=20000)


class EmailAccountUpdateRequest(BaseModel):
    """Payload to update an existing email account."""

    display_name: str | None = None
    is_default: bool | None = None
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    use_tls: bool | None = None
    password: str | None = None
    email_signature: str | None = Field(default=None, max_length=20000)


class EmailAccountResponse(BaseModel):
    """Safe public representation of an email account (secrets masked)."""

    account_id: str
    provider: str
    email: str
    display_name: str
    is_default: bool
    smtp_host: str | None = None
    smtp_port: int = 587
    use_tls: bool = True
    has_password: bool = False
    has_oauth: bool = False
    email_signature: str | None = None
    created_at: str = ""
    updated_at: str = ""
