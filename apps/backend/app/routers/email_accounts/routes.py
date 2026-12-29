"""Router for managing sender email accounts."""

import smtplib
from typing import Any
from fastapi import APIRouter, HTTPException, status
from app.crypto import encrypt
from app.database import db
from app.schemas.email import (
    EmailAccountCreateRequest,
    EmailAccountResponse,
    EmailAccountUpdateRequest,
)
from app.services.email.resolver import resolve_delivery_config

router = APIRouter(prefix="/email/accounts", tags=["Email Accounts"])


@router.get("", response_model=list[EmailAccountResponse])
async def list_accounts() -> list[EmailAccountResponse]:
    """List all sender email accounts for the current user."""
    accounts = await db.list_email_accounts()
    return [EmailAccountResponse(**acc) for acc in accounts]


@router.post("", response_model=EmailAccountResponse, status_code=status.HTTP_201_CREATED)
async def create_account(payload: EmailAccountCreateRequest) -> EmailAccountResponse:
    """Create a new sender email account."""
    data: dict[str, Any] = payload.model_dump(exclude={"password"})
    if payload.password:
        data["encrypted_password"] = encrypt(payload.password)
    created = await db.create_email_account(data)
    return EmailAccountResponse(**created)


@router.put("/{account_id}", response_model=EmailAccountResponse)
async def update_account(
    account_id: str, payload: EmailAccountUpdateRequest
) -> EmailAccountResponse:
    """Update an existing sender email account."""
    data = payload.model_dump(exclude_unset=True, exclude={"password"})
    if payload.password is not None:
        data["encrypted_password"] = encrypt(payload.password) if payload.password else None
    updated = await db.update_email_account(account_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Email account not found.")
    return EmailAccountResponse(**updated)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(account_id: str) -> None:
    """Delete a sender email account."""
    deleted = await db.delete_email_account(account_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Email account not found.")


@router.post("/{account_id}/default", response_model=EmailAccountResponse)
async def set_default_account(account_id: str) -> EmailAccountResponse:
    """Set an email account as the primary sender default."""
    account = await db.set_default_email_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Email account not found.")
    return EmailAccountResponse(**account)


@router.post("/{account_id}/test")
async def test_account_connection(account_id: str) -> dict[str, str]:
    """Test SMTP connection and authentication for an email account."""
    try:
        cfg = await resolve_delivery_config(account_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Email account not found.")

    if not cfg.smtp_host or not cfg.sender_email:
        raise HTTPException(status_code=400, detail="Incomplete server configuration.")

    try:
        if cfg.smtp_port == 465:
            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=10) as s:
                if cfg.password:
                    s.login(cfg.sender_email, cfg.password)
        else:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as s:
                if cfg.use_tls:
                    s.starttls()
                if cfg.password:
                    s.login(cfg.sender_email, cfg.password)
        return {"status": "ok", "message": "Connection successful."}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Connection test failed: {exc}")
