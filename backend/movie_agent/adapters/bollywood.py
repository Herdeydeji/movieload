"""Bollywood adapter."""

from __future__ import annotations

import re
import logging
from bs4 import BeautifulSoup
from movie_agent.adapters.base import BaseSourceAdapter, SourceAdapter
from movie_agent.types import SourceHealth, DownloadCandidate, ResolvedMedia

logger = logging.getLogger(__name__)


class BollywoodAdapter(BaseSourceAdapter, SourceAdapter):
    _source_key = "6"
    _base_url = "https://mkvmoviespoint.art"
    _fallback_urls = ["https://mkvmoviespoint.com", "https://mkvmoviespoint.net", "https://newtoxic.com", "https://fzmovies.net"]

    @property
    def source_key(self) -> str: return self._source_key
    @property
    def capabilities(self): return {"search": True, "catalog": True, "detail_page": True, "series": False, "episodes": False, "quality_selection": False, "download_page": False, "direct_media": False, "requires_browser": True}
    @property
    def primary_url(self) -> str: return self._base_url
    @property
    def fallback_urls(self) -> list[str]: return self._fallback_urls

    async def health_check(self) -> SourceHealth:
        from movie_agent.network.client import check_source_health
        h = await check_source_health(self.primary_url)
        if h.status in ("AVAILABLE","AVAILABLE_WITH_REDIRECT","PARTIAL"): return h
        for fb in self._fallback_urls:
            fh = await check_source_health(fb)
            if fh.status in ("AVAILABLE","AVAILABLE_WITH_REDIRECT","PARTIAL"): return fh
        return h

    async def search(self, query: str):
        from movie_agent.scrapers.bollywood_scraper import fetch_catalog
        return await fetch_catalog(site_choice="6", max_items=40, search_query=query)

    async def get_catalog(self, page: int = 1):
        from movie_agent.scrapers.bollywood_scraper import fetch_catalog
        return await fetch_catalog(site_choice="6", max_items=40, search_query="")

    async def get_details(self, url: str):
        html = await self._fetch_page(url)
        if not html: return None
        soup = BeautifulSoup(html, "html.parser")
        title = None
        for sel in ["h1",".entry-title",".post-title",".movie-title","title"]:
            el = soup.select_one(sel)
            if el: title = el.get_text(" ").strip(); break
        if not title: return None
        return {"title": self._clean_title(title), "year": self._extract_year(title), "url": url, "episodes": []}

    async def get_episodes(self, series_url: str): return []

    async def get_download_candidates(self, episode):
        url = episode.get("url","") if isinstance(episode, dict) else getattr(episode,"url","")
        if not url: return []
        c = DownloadCandidate(url=url, source_url=url, host=self._extract_host(url), title=episode.get("title","Unknown") if isinstance(episode, dict) else getattr(episode,"title","Unknown"), confidence=0.5)
        return [c]

    async def resolve_download(self, candidate: DownloadCandidate):
        from movie_agent.network.url_classifier import inspect_candidate
        vr, info = await inspect_candidate(candidate.url)
        if not vr.is_media: return None
        return ResolvedMedia(original_url=candidate.source_url, final_url=candidate.url, content_type=vr.content_type, content_length=vr.content_length, extension=vr.extension, is_media=True, confidence=vr.confidence, validation=vr)
