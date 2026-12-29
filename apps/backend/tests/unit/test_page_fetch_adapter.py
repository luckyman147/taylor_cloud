"""PageFetchAdapter — every fetch must be bounded.

Regression cover for the old crawl4ai hang: a stalled site used to freeze
chat web_search and enrichment research forever because fetch_page and
fetch_pages had no effective timeout. The httpx reimplementation keeps the
same contract: timeouts/failures return "" / {}, results are capped at
_MAX_PAGE_CHARS, and non-HTML responses are dropped.

NOTE: @respx.mock is per-function — decorating the CLASS silently drops it
from pytest collection (respx returns the router instead of the class).
"""

from __future__ import annotations

import asyncio

import httpx
import respx

from app.services.mcp.page_fetch import PageFetchAdapter, _MAX_PAGE_CHARS


async def _stall(request: httpx.Request) -> httpx.Response:
    await asyncio.Event().wait()


class TestFetchBounded:
    @respx.mock
    async def test_fetch_page_times_out_instead_of_hanging(self):
        respx.get("https://stall.test/").mock(side_effect=_stall)
        adapter = PageFetchAdapter()
        adapter.timeout = 0.05
        assert await adapter.fetch_page("https://stall.test/") == ""

    @respx.mock
    async def test_fetch_pages_times_out_instead_of_hanging(self):
        respx.get(url__startswith="https://stall.test/").mock(side_effect=_stall)
        adapter = PageFetchAdapter()
        adapter.timeout = 0.05
        result = await adapter.fetch_pages(
            ["https://stall.test/a", "https://stall.test/b"]
        )
        assert result == {}

    async def test_fetch_pages_empty_urls_is_noop(self):
        assert await PageFetchAdapter().fetch_pages([]) == {}


class TestFetchResults:
    @respx.mock
    async def test_fetch_page_returns_truncated_markdown(self):
        respx.get("https://example.com/").mock(
            return_value=httpx.Response(200, text="x" * 10_000)
        )
        result = await PageFetchAdapter().fetch_page("https://example.com/")
        assert result == "x" * _MAX_PAGE_CHARS

    @respx.mock
    async def test_fetch_page_strips_boilerplate(self):
        html = (
            "<html><head><script>tracker()</script></head><body>"
            "<nav>HOME ABOUT</nav><main><h1>Real Title</h1>"
            "<p>Useful content here.</p></main>"
            "<footer>(c) nobody</footer></body></html>"
        )
        respx.get("https://example.com/").mock(
            return_value=httpx.Response(200, html=html)
        )
        result = await PageFetchAdapter().fetch_page("https://example.com/")
        assert "Real Title" in result
        assert "Useful content here." in result
        assert "tracker()" not in result
        assert "HOME ABOUT" not in result

    @respx.mock
    async def test_fetch_page_keeps_title_when_no_h1(self):
        html = (
            "<html><head><title>Only A Title</title></head>"
            "<body><p>Body text without any heading.</p></body></html>"
        )
        respx.get("https://example.com/").mock(
            return_value=httpx.Response(200, html=html)
        )
        result = await PageFetchAdapter().fetch_page("https://example.com/")
        assert result.startswith("# Only A Title")
        assert "Body text without any heading." in result

    @respx.mock
    async def test_fetch_page_failure_returns_empty(self):
        respx.get("https://example.com/").mock(
            side_effect=httpx.ConnectError("boom")
        )
        assert await PageFetchAdapter().fetch_page("https://example.com/") == ""

    @respx.mock
    async def test_fetch_page_non_2xx_returns_empty(self):
        respx.get("https://example.com/").mock(return_value=httpx.Response(500))
        assert await PageFetchAdapter().fetch_page("https://example.com/") == ""

    @respx.mock
    async def test_fetch_page_non_html_returns_empty(self):
        respx.get("https://example.com/doc.pdf").mock(
            return_value=httpx.Response(
                200,
                content=b"%PDF-1.4 not html",
                headers={"content-type": "application/pdf"},
            )
        )
        assert (
            await PageFetchAdapter().fetch_page("https://example.com/doc.pdf") == ""
        )

    @respx.mock
    async def test_fetch_pages_success_mapping(self):
        respx.get("https://a.com/").mock(
            return_value=httpx.Response(200, html="<main>page A</main>")
        )
        respx.get("https://b.com/").mock(
            return_value=httpx.Response(200, html="<main>page B</main>")
        )
        result = await PageFetchAdapter().fetch_pages(
            ["https://a.com/", "https://b.com/"]
        )
        assert result == {
            "https://a.com/": "page A",
            "https://b.com/": "page B",
        }

    @respx.mock
    async def test_fetch_pages_partial_failure_keeps_good_urls(self):
        respx.get("https://good.test/").mock(
            return_value=httpx.Response(200, html="<main>kept</main>")
        )
        respx.get("https://bad.test/").mock(
            side_effect=httpx.ConnectError("boom")
        )
        result = await PageFetchAdapter().fetch_pages(
            ["https://good.test/", "https://bad.test/"]
        )
        assert result == {"https://good.test/": "kept"}

    @respx.mock
    async def test_fetch_pages_failure_returns_empty(self):
        respx.get(url__startswith="https://a.com/").mock(
            side_effect=httpx.ConnectError("boom")
        )
        assert await PageFetchAdapter().fetch_pages(["https://a.com/"]) == {}
