"""Pydantic schemas for the per-user LinkedIn MCP session."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LinkedInSessionUpsert(BaseModel):
    """Paste-from-browser LinkedIn session cookies.

    ``li_at`` is the session cookie (required); ``jsessionid`` is optional
    but recommended (LinkedIn pairs the two).
    """

    li_at: str = Field(min_length=20, max_length=4096, description="li_at cookie value")
    jsessionid: str = Field(default="", max_length=512, description="JSESSIONID cookie value")


class LinkedInSessionStatus(BaseModel):
    """Whether the caller has a LinkedIn session stored. Cookie values are
    never returned — only presence + freshness."""

    configured: bool = Field(description="A LinkedIn session is stored for this user")
    updated_at: str | None = Field(default=None, description="Last save (UTC ISO)")


class LinkedInSessionDeleteResponse(BaseModel):
    """Result of unlinking the LinkedIn session."""

    removed: bool = Field(description="A stored session was deleted")
