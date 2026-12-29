"""Email schemas package."""

from app.schemas.email.account import (
    EmailAccountCreateRequest,
    EmailAccountResponse,
    EmailAccountUpdateRequest,
)

__all__ = [
    "EmailAccountCreateRequest",
    "EmailAccountResponse",
    "EmailAccountUpdateRequest",
]
