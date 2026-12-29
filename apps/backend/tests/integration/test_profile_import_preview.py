"""Integration tests for POST /api/v1/profile/import-preview."""

from io import BytesIO
from unittest.mock import AsyncMock, patch
import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class TestProfileImportPreview:
    @pytest.mark.asyncio
    async def test_import_preview_503_when_llm_not_configured(self, isolated_db):
        """When LLM is not configured, importing a resume file must reject with 503."""
        with patch("app.routers.profile.is_llm_configured", return_value=False):
            file_content = b"%PDF-1.4 simulated resume content"
            files = {"file": ("resume.pdf", BytesIO(file_content), "application/pdf")}
            async with _client() as client:
                resp = await client.post("/api/v1/profile/import-preview", files=files)

        assert resp.status_code == 503
        data = resp.json()
        assert "This action cannot proceed" in data["detail"]
        assert "set your LLM provider first" in data["detail"]

    @pytest.mark.asyncio
    async def test_import_preview_succeeds_when_llm_configured(self, isolated_db):
        """When LLM is configured, import preview returns parsed ProfileBundle."""
        with (
            patch("app.routers.profile.is_llm_configured", return_value=True),
            patch("app.services.parser.parse_document", new_callable=AsyncMock) as mock_doc,
            patch("app.services.parser.parse_resume_to_json", new_callable=AsyncMock) as mock_json,
        ):
            mock_doc.return_value = "# Jane Doe\nSoftware Engineer"
            mock_json.return_value = {
                "personalInfo": {"name": "Jane Doe", "email": "jane@example.com"},
                "workExperience": [],
                "skills": ["Python", "FastAPI"],
                "education": [],
                "projects": [],
                "certifications": [],
            }
            file_content = b"%PDF-1.4 simulated resume content"
            files = {"file": ("resume.pdf", BytesIO(file_content), "application/pdf")}
            async with _client() as client:
                resp = await client.post("/api/v1/profile/import-preview", files=files)

            assert resp.status_code == 200
            data = resp.json()
            assert data["profile"]["name"] == "Jane Doe"
            assert data["profile"]["email"] == "jane@example.com"
