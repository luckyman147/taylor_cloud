"""Request/response models for the auth endpoints (plan §8)."""

import re

from pydantic import BaseModel, EmailStr, Field, field_validator

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,32}$")


def _username(value: str) -> str:
    normalized = value.strip().casefold()
    if not USERNAME_RE.match(normalized):
        raise ValueError("username must match ^[a-z0-9_]{3,32}$")
    return normalized


class RegisterRequest(BaseModel):
    email: EmailStr
    username: str
    password: str = Field(min_length=12, max_length=128)

    @field_validator("username")
    @classmethod
    def _check_username(cls, v: str) -> str:
        return _username(v)


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class EmailVerifyRequest(BaseModel):
    """POST /auth/verify-email — the token arrives from the emailed link."""

    token: str = Field(min_length=16, max_length=4096)


class ResendVerificationRequest(BaseModel):
    """POST /auth/resend-verification — keyed by email, never echoes state."""

    email: EmailStr


class TwoFaVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class TwoFaActivateRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class TwoFaEnrollRequest(BaseModel):
    """Optional body for POST /auth/2fa/enroll.

    ``force`` rotates a pending (not yet activated) secret; the default
    re-returns the pending secret so a page refresh never invalidates an
    already-scanned QR code.
    """

    force: bool = False


class TwoFaDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=32)


class RecoveryRegenerateRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=32)


class ChangePasswordRequest(BaseModel):
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
    code: str | None = Field(default=None, min_length=6, max_length=32)


class VerifyPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class AuthUserResponse(BaseModel):
    user_id: str
    username: str
    email: str
    role: str
    status: str
    totp_enabled: bool
    is_completed: bool
    has_password: bool = True


class LoginResponse(BaseModel):
    two_fa_required: bool
    user: AuthUserResponse | None = None
