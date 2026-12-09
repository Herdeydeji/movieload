"""Source adapter for Open Archive / Demo source (Option 7)."""
from __future__ import annotations

import asyncio
from typing import Any

from movie_agent.adapters.base import SourceAdapter
from movie_agent.types import (
    SourceHealth,
    SourceHealthStatus,
    SourceCapability,
    Episode,
    DownloadCandidate,
    ResolvedMedia,
)
from movie_agent.scrapers.archive_scraper import fetch_catalog, OPEN_MEDIA_CATALOG
from movie_agent.downloaders.media_validator import validate_bytes


class ArchiveAdapter(SourceAdapter):
    """Adapter for Open Archive / Demo (Option 7)."""

    source_key = "7"
    primary_url = "https://archive.org"
    fallback_urls: list[str] = []

    capabilities = SourceCapability(
        search=True,
        catalog=True,
        detail_page=True,
        series=True,
        episodes=True,
        requires_browser=False,
        catalog_scope="MIXED",
        genre_metadata_quality="STRONG",
    )

    async def health_check(self) -> SourceHealth:
        return SourceHealth(
            status="AVAILABLE",
            response_time=0.05,
            content_type="text/html",
            html_length=5000,
        )

    async def search(self, query: str) -> list[dict]:
        return await fetch_catalog("7", max_items=10, search_query=query)

    async def get_catalog(self, page: int = 1) -> list[dict]:
        return await fetch_catalog("7", max_items=10, search_query="")

    async def get_details(self, url: str) -> dict[str, Any] | None:
        for item in OPEN_MEDIA_CATALOG:
            if item["url"] == url or item["id"] in url:
                return {
                    "title": item["title"],
                    "year": item["year"],
                    "episodes": item["episodes"],
                    "genre": item["genre"],
                    "url": item["url"],
                    "media_url": item["media_url"],
                    "language": [item.get("language", "english")],
                    "country": [item.get("country", "usa")],
                }
        return None

    async def get_episodes(self, series_url: str) -> list[Episode]:
        detail = await self.get_details(series_url)
        if not detail:
            return []
        return [
            Episode(
                series_title=detail["title"],
                season=1,
                episode=1,
                title=detail["title"],
                url=detail["media_url"],
                episode_number="01",
            )
        ]

    async def get_download_candidates(self, episode: Any) -> list[DownloadCandidate]:
        ep_url = getattr(episode, "url", None) or (episode.get("url") if isinstance(episode, dict) else "")
        ep_title = getattr(episode, "title", None) or (episode.get("title") if isinstance(episode, dict) else "Episode")
        if not ep_url:
            return []
        media_url = getattr(episode, "media_url", None) or (episode.get("media_url") if isinstance(episode, dict) else None)
        if media_url:
            return [
                DownloadCandidate(
                    url=media_url,
                    source_url=ep_url,
                    title=ep_title,
                    host="open_media",
                    confidence=0.95,
                    content_length=1024 * 1024,
                )
            ]
        # If ep_url is already the direct media URL
        if ep_url.endswith(".mp4") or ep_url.endswith(".mkv"):
            return [
                DownloadCandidate(
                    url=ep_url,
                    source_url=ep_url,
                    title=ep_title,
                    host="open_media",
                    confidence=0.95,
                    content_length=1024 * 1024,
                )
            ]
        # Otherwise look up from catalog
        detail = await self.get_details(ep_url)
        if detail and detail.get("media_url"):
            return [
                DownloadCandidate(
                    url=detail["media_url"],
                    source_url=ep_url,
                    title=detail["title"],
                    host="open_media",
                    confidence=0.95,
                    content_length=1024 * 1024,
                )
            ]
        return []

    async def resolve_download(self, candidate: DownloadCandidate) -> ResolvedMedia | None:
        import httpx
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Range": "bytes=0-2047",
            }
            async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=headers) as client:
                r = await client.get(candidate.url)
                vr = validate_bytes(r.content[:2048], content_type=r.headers.get("content-type"))
                if vr.is_media:
                    return ResolvedMedia(
                        original_url=candidate.url,
                        final_url=str(r.url),
                        content_type=r.headers.get("content-type", "video/mp4"),
                        content_length=int(r.headers.get("content-length", 1024 * 1024)),
                        is_media=True,
                        confidence=vr.confidence,
                        validation=vr,
                    )
        except Exception:
            pass
        return None
