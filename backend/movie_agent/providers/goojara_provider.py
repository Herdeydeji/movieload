"""Goojara Content Provider – normalizes Goojara content to NormalizedContent."""

from __future__ import annotations

import re
import urllib.parse
from typing import List, Optional

from movie_agent.providers.base import ContentProvider, NormalizedContent
from movie_agent.scrapers.goojara_scraper import fetch_catalog, GOOJARA_PRIMARY


class GoojaraProvider(ContentProvider):
    """Fallback provider for movies and series from Goojara."""

    @property
    def name(self) -> str:
        return "goojara"

    @property
    def priority(self) -> int:
        return 3  # Fallback provider

    async def search(self, query: str, max_items: int = 25) -> List[NormalizedContent]:
        """Search Goojara and return normalized content objects."""
        items = await fetch_catalog(site_choice="19", max_items=max_items, search_query=query)
        results: List[NormalizedContent] = []
        for it in items:
            title = it.get("title", "")
            url = it.get("url", "")
            is_series = "series" in it.get("episodes", "").lower() or "/watch-series-" in url.lower()
            results.append(
                NormalizedContent(
                    id=f"goojara_{re.sub(r'[^a-zA-Z0-9]', '_', title.lower())}",
                    title=title,
                    type="series" if is_series else "movie",
                    poster=it.get("poster"),
                    year=it.get("year"),
                    episodes=it.get("episodes"),
                    source="Goojara",
                    source_id=url,
                    detail_url=url,
                )
            )
        return results

    async def get_catalog(self, page: int = 1, max_items: int = 25) -> List[NormalizedContent]:
        """Retrieve Goojara trending catalog items."""
        items = await fetch_catalog(site_choice="19", max_items=max_items, search_query="")
        results: List[NormalizedContent] = []
        for it in items:
            title = it.get("title", "")
            url = it.get("url", "")
            is_series = "series" in it.get("episodes", "").lower() or "/watch-series-" in url.lower()
            results.append(
                NormalizedContent(
                    id=f"goojara_{re.sub(r'[^a-zA-Z0-9]', '_', title.lower())}",
                    title=title,
                    type="series" if is_series else "movie",
                    poster=it.get("poster"),
                    year=it.get("year"),
                    episodes=it.get("episodes"),
                    source="Goojara",
                    source_id=url,
                    detail_url=url,
                )
            )
        return results

    async def is_available(self) -> bool:
        """Check if Goojara is currently reachable."""
        from movie_agent.network.client import check_source_health
        health = await check_source_health(GOOJARA_PRIMARY)
        return health.status in ("AVAILABLE", "AVAILABLE_WITH_REDIRECT", "PARTIAL")
