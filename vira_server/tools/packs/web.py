"""Web search, browse and research tools."""

from __future__ import annotations

import html
import re
from typing import Awaitable, Callable
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from vira_server.core.contracts import StrictModel, ValidationError
from vira_server.platform.settings import ServerSettings
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.tool import BaseTool

_LINK = re.compile(
    r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_SCRIPT = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")
_TITLE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
_NO_RESULTS = re.compile(
    r"(?i)(?:no results|no-results|result--no-result)"
)

Fetcher = Callable[[str, dict[str, str]], Awaitable[tuple[int, str, str]]]


class WebResult(StrictModel):
    title: str
    url: str
    snippet: str = ""


class WebPage(StrictModel):
    url: str
    status: int
    title: str = ""
    text: str = ""
    truncated: bool = False


class WebService:
    def __init__(self, settings: ServerSettings, fetcher: Fetcher | None = None) -> None:
        self.settings = settings
        self.fetcher = fetcher or self._fetch

    async def _fetch(self, url: str, headers: dict[str, str]) -> tuple[int, str, str]:
        async with httpx.AsyncClient(
            timeout=self.settings.web_timeout_seconds,
            follow_redirects=True,
        ) as client:
            response = await client.get(url, headers=headers)
            return (
                response.status_code,
                response.text[: self.settings.web_max_bytes],
                response.headers.get("content-type", ""),
            )

    async def search(self, query: str, limit: int = 8) -> list[WebResult]:
        if not query.strip():
            raise ValidationError("search query is required")
        headers = {"user-agent": self.settings.web_user_agent}
        status, body, _ = await self.fetcher(
            self.settings.web_search_url,
            headers,
        )
        if status >= 400:
            raise ValidationError(f"web search failed with status {status}")
        results: list[WebResult] = []
        for href, label in _LINK.findall(body):
            url = _clean_url(href)
            if not url:
                continue
            title = _text(label)
            if title and url not in {item.url for item in results}:
                results.append(WebResult(title=title, url=url))
            if len(results) >= limit:
                break
        if not results and not _NO_RESULTS.search(body):
            raise ValidationError(
                "web search returned an unexpected response "
                f"with status {status}"
            )
        return results

    async def browse(self, url: str) -> WebPage:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError("url must be an absolute http or https URL")
        headers = {"user-agent": self.settings.web_user_agent}
        status, body, content_type = await self.fetcher(url, headers)
        title = ""
        match = _TITLE.search(body)
        if match:
            title = _text(match.group(1))
        text = _to_text(body)
        truncated = len(body) >= self.settings.web_max_bytes
        if "html" not in content_type.lower() and body:
            text = body
        return WebPage(
            url=url,
            status=status,
            title=title,
            text=text[: self.settings.web_max_bytes],
            truncated=truncated,
        )

    async def research(self, query: str, limit: int = 3) -> list[dict]:
        results = await self.search(query, limit)
        pages = []
        for result in results:
            try:
                page = await self.browse(result.url)
            except Exception as exc:
                pages.append({
                    "title": result.title,
                    "url": result.url,
                    "status": 0,
                    "text": str(exc),
                })
                continue
            pages.append({
                "title": page.title or result.title,
                "url": page.url,
                "status": page.status,
                "text": page.text[:2000],
            })
        return pages


def _text(value: str) -> str:
    return _SPACE.sub(" ", html.unescape(_TAG.sub(" ", value))).strip()


def _to_text(body: str) -> str:
    cleaned = _SCRIPT.sub(" ", body)
    return _text(cleaned)


def _clean_url(href: str) -> str:
    if href.startswith("//duckduckgo.com/l/"):
        query = parse_qs(urlparse("https:" + href).query)
        return unquote((query.get("uddg") or [""])[0])
    if href.startswith("/l/"):
        query = parse_qs(urlparse(href).query)
        return unquote((query.get("uddg") or [""])[0])
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return ""


class SearchInput(StrictModel):
    query: str
    limit: int = 8


class SearchOutput(StrictModel):
    results: list[WebResult]


class SearchTool(BaseTool[SearchInput, SearchOutput]):
    metadata = ToolMetadata(
        name="web.search",
        title="Web search",
        description="Search the web and return result titles and URLs.",
        when_to_use="Use when a question needs current or external information.",
        capabilities=("web.read",),
    )
    input_model = SearchInput
    output_model = SearchOutput

    def __init__(self, web: WebService) -> None:
        self.web = web

    async def execute(self, value: SearchInput, context: ToolContext) -> SearchOutput:
        return SearchOutput(results=await self.web.search(value.query, value.limit))


class BrowseInput(StrictModel):
    url: str


class BrowseOutput(StrictModel):
    page: WebPage


class BrowseTool(BaseTool[BrowseInput, BrowseOutput]):
    metadata = ToolMetadata(
        name="web.browse",
        title="Browse page",
        description="Fetch a web page and return its readable text.",
        when_to_use="Use when a search result needs to be read in detail.",
        capabilities=("web.read",),
    )
    input_model = BrowseInput
    output_model = BrowseOutput

    def __init__(self, web: WebService) -> None:
        self.web = web

    async def execute(self, value: BrowseInput, context: ToolContext) -> BrowseOutput:
        return BrowseOutput(page=await self.web.browse(value.url))


class ResearchInput(StrictModel):
    query: str
    limit: int = 3


class ResearchResult(StrictModel):
    title: str
    url: str
    status: int = 0
    text: str = ""


class ResearchOutput(StrictModel):
    pages: list[ResearchResult]


class ResearchTool(BaseTool[ResearchInput, ResearchOutput]):
    metadata = ToolMetadata(
        name="web.research",
        title="Web research",
        description="Search and read several pages for a research answer.",
        when_to_use="Use when several sources must be compared.",
        capabilities=("web.read",),
    )
    input_model = ResearchInput
    output_model = ResearchOutput

    def __init__(self, web: WebService) -> None:
        self.web = web

    async def execute(self, value: ResearchInput, context: ToolContext) -> ResearchOutput:
        pages = await self.web.research(value.query, value.limit)
        return ResearchOutput(pages=[ResearchResult(**page) for page in pages])


def tools(web: WebService):
    return (SearchTool(web), BrowseTool(web), ResearchTool(web))


MANIFEST = ToolPackManifest(
    pack_id="web",
    title="Web",
    description="Search, browse and research the public web.",
    tools=("web.search", "web.browse", "web.research"),
    read_only_tools=("web.search", "web.browse", "web.research"),
)
