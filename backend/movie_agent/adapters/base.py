"""Source adapter interface and base utilities."""

from __future__ import annotations

import abc
import logging
import re
from typing import Any

# Re-export types for adapter compatibility
from movie_agent.types import (  # noqa: F401
    SourceHealth, SourceCapability, CatalogItem, Series, Episode,
    DownloadCandidate, ValidationResult, AgentError, URLClassification,
    DownloadJob, ResolvedMedia, URLType, SourceHealthStatus,
)

logger = logging.getLogger(__name__)


class SourceAdapter(abc.ABC):
    """Abstract base for all site adapters."""

    @property
    @abc.abstractmethod
    def source_key(self) -> str: ...

    @property
    @abc.abstractmethod
    def capabilities(self) -> Any: ...

    @property
    @abc.abstractmethod
    def primary_url(self) -> str: ...

    @property
    @abc.abstractmethod
    def fallback_urls(self) -> list[str]: ...

    @abc.abstractmethod
    async def health_check(self) -> Any: ...

    @abc.abstractmethod
    async def search(self, query: str) -> list[dict]: ...

    @abc.abstractmethod
    async def get_catalog(self, page: int = 1) -> list[dict]: ...

    @abc.abstractmethod
    async def get_details(self, url: str) -> Any: ...

    @abc.abstractmethod
    async def get_episodes(self, series_url: str) -> list[Any]: ...

    @abc.abstractmethod
    async def get_download_candidates(self, episode: Any) -> list[Any]: ...

    async def _fetch_page(self, url: str) -> str:
        from playwright.async_api import async_playwright
        from movie_agent.config import is_ad_url
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
            page = await context.new_page()
            await context.route("**/*", lambda route, req: route.abort() if is_ad_url(req.url) else route.continue_())
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await page.wait_for_timeout(2500)
                return await page.content()
            finally:
                await browser.close()


class BaseSourceAdapter:
    """Mixin with shared parsing helpers."""

    def _extract_year(self, text: str) -> str:
        m = re.search(r"\b(202[0-9]|201[0-9])\b", text)
        return m.group(1) if m else "2026"

    def _extract_episodes(self, text: str) -> str:
        m = re.search(r"(Episode\s*\d+(\s*&\s*\d+)?|\d+\s*(eps|episodes|ep)|S\d+E\d+)", text, re.IGNORECASE)
        return m.group(0) if m else "Complete"

    def _clean_title(self, text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    def _normalize_episode_number(self, text: str) -> tuple[int, int] | None:
        m = re.search(r"[Ss](\d+)[Ee](\d+)", text)
        if m: return int(m.group(1)), int(m.group(2))
        m = re.search(r"(?:Episode\s*|EP|E)(\d+)", text, re.IGNORECASE)
        if m: return 1, int(m.group(1))
        m = re.search(r"(\d+)[xX](\d+)", text)
        if m: return int(m.group(1)), int(m.group(2))
        m2 = re.search(r"/(\d+)(?:\.html)?$", text)
        if m2:
            try: return 1, int(m2.group(1))
            except: pass
        return None

    def _extract_host(self, url: str) -> str:
        from urllib.parse import urlparse
        return urlparse(url).hostname or ""

    def _classify_url_type(self, url: str):
        try:
            from movie_agent.network.url_classifier import classify_url
            return classify_url(url)
        except Exception:
            return {"url_type": "UNKNOWN", "confidence": 0.3, "reason": None}
