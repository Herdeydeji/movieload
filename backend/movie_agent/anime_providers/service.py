"""Multi-Provider Anime Service.

Orchestrates Primary (AniZone) and Secondary (AniList) providers:
  - If Primary returns results, immediately returns them without calling fallback.
  - If Primary is empty, times out, or errors, triggers Fallback.
  - Deduplicates results across normalized titles.
  - Formats data into MovieLoad's standard catalog structure.
"""

from __future__ import annotations
import asyncio
import logging
import re
from typing import List, Dict, Any, Optional

from movie_agent.anime_providers.base import AnimeResult, AnimeProvider
from movie_agent.anime_providers.anizone_provider import AniZoneAnimeProvider
from movie_agent.anime_providers.anilist_provider import AniListAnimeProvider

logger = logging.getLogger(__name__)


def _normalize_title_key(title: str) -> str:
    """Normalize title for fuzzy duplicate detection."""
    t = (title or "").lower().strip()
    t = re.sub(r"[\W_]+", "", t)
    return t


class MultiProviderAnimeService:
    """Orchestrates anime providers with fallback and deduplication."""

    def __init__(self, providers: Optional[List[AnimeProvider]] = None):
        if providers is not None:
            self.providers = sorted(providers, key=lambda p: p.priority)
        else:
            self.providers = [
                AniZoneAnimeProvider(),
                AniListAnimeProvider(),
            ]

    async def search(self, query: str, max_items: int = 25) -> List[Dict[str, Any]]:
        clean_q = query.strip()
        if not clean_q:
            return await self.get_catalog(max_items=max_items)

        logger.info(f"[MultiProviderAnimeService] Searching '{clean_q}'...")

        for provider in self.providers:
            try:
                logger.info(f"[MultiProviderAnimeService] Attempting provider: {provider.name}")
                results = await provider.search(clean_q, max_items=max_items)
                if results:
                    logger.info(f"[MultiProviderAnimeService] Provider {provider.name} returned {len(results)} results.")
                    return self._deduplicate_and_format(results, max_items=max_items)
                else:
                    logger.info(f"[MultiProviderAnimeService] Provider {provider.name} returned 0 results. Falling back...")
            except Exception as err:
                logger.warning(f"[MultiProviderAnimeService] Provider {provider.name} error: {err}. Falling back...")

        logger.info(f"[MultiProviderAnimeService] All providers returned 0 results for '{clean_q}'.")
        return []

    async def get_catalog(self, page: int = 1, max_items: int = 30) -> List[Dict[str, Any]]:
        for provider in self.providers:
            try:
                results = await provider.get_catalog(page=page, max_items=max_items)
                if results:
                    return self._deduplicate_and_format(results, max_items=max_items)
            except Exception as err:
                logger.warning(f"[MultiProviderAnimeService] Catalog error from {provider.name}: {err}")

        return []

    def _deduplicate_and_format(self, results: List[AnimeResult], max_items: int = 30) -> List[Dict[str, Any]]:
        seen_keys: set[str] = set()
        seen_urls: set[str] = set()
        formatted: List[Dict[str, Any]] = []

        for item in results:
            key = _normalize_title_key(item.title)
            u = item.url
            if key in seen_keys or u in seen_urls:
                continue
            seen_keys.add(key)
            seen_urls.add(u)
            formatted.append(item.to_catalog_dict())
            if len(formatted) >= max_items:
                break

        return formatted


anime_service = MultiProviderAnimeService()
