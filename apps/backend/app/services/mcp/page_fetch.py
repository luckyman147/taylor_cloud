"""Page fetch adapter — fetches web pages and returns clean Markdown.

Replaces the former crawl4ai dependency: a plain ``httpx`` GET plus
bs4/markdownify extraction (both already in the dependency tree), so the
adapter needs no browser and no optional package. Every fetch is bounded —
callers rely on ``fetch_page``/``fetch_pages`` returning ``""``/``{}``
instead of hanging (regression cover for the crawl4ai rate-limiter stall
that froze chat web_search and enrichment research forever).
"""

from __future__ import annotations

import asyncio
import logging
import re

import httpx

from app.schemas.job_scraper import JobListing, JobSearchFilters
from app.services.mcp.base import BaseMCPAdapter

logger = logging.getLogger(__name__)

# Maximum characters to return per page to avoid overwhelming the LLM context.
_MAX_PAGE_CHARS = 4000

# Browser-like UA: plain python UAs get 403'd by many sites.
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_DROP_TAGS = (
    "script",
    "style",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "noscript",
)


def _to_markdown(html: str) -> str:
    """Strip boilerplate HTML and return capped, readable Markdown."""
    from bs4 import BeautifulSoup
    from markdownify import markdownify

    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup.find_all(list(_DROP_TAGS)):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    md = markdownify(str(root), heading_style="ATX")
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    # Pages without an <h1> (e.g. title-only landing pages) keep their
    # <title> as the heading so snippets/chat excerpts stay identifiable.
    if title and not md.startswith("# "):
        md = f"# {title}\n\n{md}"
    return md[:_MAX_PAGE_CHARS]


class PageFetchAdapter(BaseMCPAdapter):
    """Fetches web pages as clean Markdown over plain HTTP (no browser)."""

    name = "page_fetch"
    description = "Page Fetcher (web pages -> clean Markdown)"
    timeout = 30.0

    async def is_available(self) -> bool:
        return True

    async def search_jobs(
        self, keywords: str, filters: JobSearchFilters
    ) -> list[JobListing]:
        """A page fetcher, not a search engine."""
        return []

    async def _fetch_one(self, client: httpx.AsyncClient, url: str) -> str:
        resp = await asyncio.wait_for(client.get(url), timeout=self.timeout)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "").lower()
        if "html" not in ctype and not ctype.startswith("text/"):
            return ""
        return _to_markdown(resp.text)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT},
            timeout=httpx.Timeout(self.timeout),
        )

    async def fetch_page(self, url: str) -> str:
        """Fetch a single page and return clean Markdown content."""
        try:
            async with self._client() as client:
                md = await self._fetch_one(client, url)
                if md:
                    return md
        except TimeoutError:
            logger.warning(
                "page fetch timed out after %.0fs for %s", self.timeout, url
            )
        except Exception as exc:
            logger.warning("page fetch failed for %s: %s", url, exc)
        return ""

    async def fetch_pages(self, urls: list[str]) -> dict[str, str]:
        """Fetch multiple pages in parallel and return {url: markdown}."""
        if not urls:
            return {}

        async def _one(
            client: httpx.AsyncClient, url: str
        ) -> tuple[str, str] | None:
            try:
                md = await self._fetch_one(client, url)
                return (url, md) if md else None
            except Exception:
                return None

        try:
            async with self._client() as client:
                pairs = await asyncio.wait_for(
                    asyncio.gather(*(_one(client, u) for u in urls)),
                    timeout=self.timeout * 2,
                )
            return dict(p for p in pairs if p is not None)
        except TimeoutError:
            logger.warning(
                "page fetch timed out after %.0fs (%d urls)",
                self.timeout * 2,
                len(urls),
            )
        except Exception as exc:
            logger.warning("page fetch batch failed: %s", exc)
        return {}
