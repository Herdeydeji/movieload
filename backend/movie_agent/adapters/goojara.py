"""Goojara Source Adapter – fallback provider for movies and series."""

from __future__ import annotations

import logging
import re
from bs4 import BeautifulSoup

from movie_agent.adapters.base import BaseSourceAdapter, SourceAdapter
from movie_agent.types import SourceHealth, DownloadCandidate, ResolvedMedia

logger = logging.getLogger(__name__)


class GoojaraAdapter(BaseSourceAdapter, SourceAdapter):
    """Adapter for scraping and resolving media from Goojara."""

    _source_key = "19"
    _base_url = "https://www.goojara.to"
    _fallback_urls = ["https://ww1.goojara.to", "https://goojara.ch"]

    @property
    def source_key(self) -> str:
        return self._source_key

    @property
    def capabilities(self):
        return {
            "search": True,
            "catalog": True,
            "detail_page": True,
            "series": True,
            "episodes": True,
            "quality_selection": False,
            "download_page": False,
            "direct_media": False,
            "requires_browser": True,
        }

    @property
    def primary_url(self) -> str:
        return self._base_url

    @property
    def fallback_urls(self) -> list[str]:
        return self._fallback_urls

    async def health_check(self) -> SourceHealth:
        from movie_agent.network.client import check_source_health
        h = await check_source_health(self.primary_url)
        if h.status in ("AVAILABLE", "AVAILABLE_WITH_REDIRECT", "PARTIAL"):
            return h
        for fb in self._fallback_urls:
            fh = await check_source_health(fb)
            if fh.status in ("AVAILABLE", "AVAILABLE_WITH_REDIRECT", "PARTIAL"):
                return fh
        return h

    async def search(self, query: str) -> list[dict]:
        from movie_agent.scrapers.goojara_scraper import fetch_catalog
        return await fetch_catalog(site_choice="19", max_items=40, search_query=query)

    async def get_catalog(self, page: int = 1) -> list[dict]:
        from movie_agent.scrapers.goojara_scraper import fetch_catalog
        return await fetch_catalog(site_choice="19", max_items=40, search_query="")

    async def get_details(self, url: str) -> dict | None:
        html = await self._fetch_page(url)
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")
        title = None
        for sel in ["h1", ".entry-title", ".post-title", ".movie-title", ".title", "title"]:
            el = soup.select_one(sel)
            if el:
                title = el.get_text(" ").strip()
                break

        if not title:
            return None

        clean_t = self._clean_title(title)
        year = self._extract_year(title)

        # Extract poster
        poster = None
        og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "og:image"})
        if og_img and og_img.get("content"):
            poster = og_img["content"]
        if not poster:
            img_el = soup.select_one(".poster img, .thumbnail img, article img")
            if img_el:
                poster = img_el.get("src") or img_el.get("data-src")

        # Extract synopsis
        from movie_agent.content_overview import is_valid_plot_summary, clean_plot_summary
        synopsis = ""
        p_el = soup.select_one(".description, .synopsis, .fdesc, article p, .post-content p")
        if p_el:
            synopsis = clean_plot_summary(p_el.get_text(strip=True))

        valid_syn = synopsis if is_valid_plot_summary(synopsis) else "Plot summary unavailable at the moment."

        # Extract episodes or video source links
        episodes = await self.get_episodes(url)

        return {
            "title": clean_t,
            "year": year,
            "url": url,
            "poster": poster,
            "synopsis": valid_syn,
            "episodes": episodes,
        }

    async def get_episodes(self, series_url: str) -> list[dict]:
        html = await self._fetch_page(series_url)
        if not html:
            return []

        soup = BeautifulSoup(html, "html.parser")
        episodes = []
        seen_hrefs = set()

        for idx, a in enumerate(soup.select("a[href*='/watch-'], a[href*='/e'], .episode-item a, .ep-item a"), 1):
            href = a.get("href")
            if not href or href in seen_hrefs:
                continue
            text = a.get_text(strip=True) or f"Episode {idx}"
            seen_hrefs.add(href)
            episodes.append({
                "text": text,
                "href": href,
                "episode_num": idx,
                "url": href,
            })

        if not episodes:
            # Single feature movie
            episodes.append({
                "text": "Full Feature",
                "href": series_url,
                "episode_num": 1,
                "url": series_url,
            })

        return episodes

    async def get_download_candidates(self, episode) -> list[DownloadCandidate]:
        url = episode.get("url", "") if isinstance(episode, dict) else getattr(episode, "url", "")
        if not url:
            return []
        return [
            DownloadCandidate(
                url=url,
                source_url=url,
                host=self._extract_host(url),
                title=episode.get("text", "Unknown") if isinstance(episode, dict) else getattr(episode, "title", "Unknown"),
                confidence=0.6,
            )
        ]

    async def resolve_download(self, candidate: DownloadCandidate) -> ResolvedMedia | None:
        from movie_agent.network.url_classifier import inspect_candidate
        vr, _ = await inspect_candidate(candidate.url)
        if not vr.is_media:
            return None
        return ResolvedMedia(
            original_url=candidate.source_url,
            final_url=candidate.url,
            content_type=vr.content_type,
            content_length=vr.content_length,
            extension=vr.extension,
            is_media=True,
            confidence=vr.confidence,
            validation=vr,
        )
