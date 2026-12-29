"""Integration tests for email accounts API endpoints."""

from unittest.mock import AsyncMock, patch
import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class TestEmailAccountsApi:
    @pytest.mark.asyncio
    async def test_email_accounts_crud_lifecycle(self, isolated_db):
        """Test full CRUD lifecycle for email accounts."""
        async with _client() as client:
            list_res = await client.get("/api/v1/email/accounts")
            assert list_res.status_code == 200
            assert list_res.json() == []

            create_res = await client.post(
                "/api/v1/email/accounts",
                json={
                    "provider": "outlook",
                    "email": "work@outlook.com",
                    "display_name": "Work Outlook",
                    "password": "secret-pass-123",
                    "is_default": True,
                },
            )
            assert create_res.status_code == 201
            acc1 = create_res.json()
            assert acc1["email"] == "work@outlook.com"
            assert acc1["provider"] == "outlook"
            assert acc1["has_password"] is True
            assert acc1["is_default"] is True
            assert "password" not in acc1
            acc1_id = acc1["account_id"]

            create_res2 = await client.post(
                "/api/v1/email/accounts",
                json={
                    "provider": "gmail",
                    "email": "personal@gmail.com",
                    "display_name": "Personal Gmail",
                    "password": "gmail-app-pass",
                    "is_default": False,
                },
            )
            assert create_res2.status_code == 201
            acc2_id = create_res2.json()["account_id"]

            def_res = await client.post(f"/api/v1/email/accounts/{acc2_id}/default")
            assert def_res.status_code == 200
            assert def_res.json()["is_default"] is True

            accounts = (await client.get("/api/v1/email/accounts")).json()
            assert len(accounts) == 2
            acc1_refreshed = next(a for a in accounts if a["account_id"] == acc1_id)
            assert acc1_refreshed["is_default"] is False

            upd_res = await client.put(
                f"/api/v1/email/accounts/{acc1_id}",
                json={"display_name": "Updated Outlook Name"},
            )
            assert upd_res.status_code == 200
            assert upd_res.json()["display_name"] == "Updated Outlook Name"

            del_res = await client.delete(f"/api/v1/email/accounts/{acc1_id}")
            assert del_res.status_code in (200, 204)

            remaining = (await client.get("/api/v1/email/accounts")).json()
            assert len(remaining) == 1
            assert remaining[0]["account_id"] == acc2_id

    @pytest.mark.asyncio
    async def test_send_email_uses_account_id(self, isolated_db):
        """Test sending email passing account_id picks that account's config."""
        async with _client() as client:
            create_res = await client.post(
                "/api/v1/email/accounts",
                json={
                    "provider": "outlook",
                    "email": "sender@outlook.com",
                    "display_name": "Sender Name",
                    "password": "pass",
                    "is_default": True,
                },
            )
            acc_id = create_res.json()["account_id"]

            with patch("app.routers.email.send_email", new_callable=AsyncMock) as mock_send:
                resp = await client.post(
                    "/api/v1/email/send",
                    data={
                        "company_email": "target@corp.com",
                        "company_name": "Target Corp",
                        "subject": "Hello",
                        "body": "Body text",
                        "account_id": acc_id,
                    },
                )
                assert resp.status_code == 200
                assert mock_send.await_count == 1
                cfg_called = mock_send.await_args[0][0]
                assert cfg_called.sender_email == "sender@outlook.com"
                assert cfg_called.smtp_host == "smtp-mail.outlook.com"
