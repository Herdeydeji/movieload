"""Secondary / Fallback Anime Provider: AniList GraphQL API.

Official, authorized, 100% legal open public GraphQL API providing rich
metadata, verified posters, alternative titles, episode counts, and genres.
Does not require authentication for public search queries.
"""

from __future__ import annotations
import asyncio
import logging
from typing import Any, List, Optional
import httpx

from movie_agent.anime_providers.base import AnimeProvider, AnimeResult

logger = logging.getLogger(__name__)

ANILIST_GRAPHQL_ENDPOINT = "https://graphql.anilist.co"

# Creating an httpx client loads the CA bundle (~3.7s here). Reuse one client
# for every AniList query instead of paying that cost on each poster lookup.
_ANILIST_CLIENT: Any = None
_ANILIST_CLIENT_LOCK = asyncio.Lock()


async def _get_anilist_client() -> httpx.AsyncClient:
    global _ANILIST_CLIENT
    if _ANILIST_CLIENT is not None:
        return _ANILIST_CLIENT
    async with _ANILIST_CLIENT_LOCK:
        if _ANILIST_CLIENT is None:
            _ANILIST_CLIENT = await asyncio.to_thread(
                httpx.AsyncClient,
                timeout=8.0,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "MovieLoad/2.0 (Anime Provider Service)",
                },
            )
    return _ANILIST_CLIENT

ANILIST_SEARCH_QUERY = """
query ($search: String, $page: Int, $perPage: Int) {
  Page(page: $page, perPage: $perPage) {
    media(search: $search, type: ANIME, sort: SEARCH_MATCH) {
      id
      title {
        romaji
        english
        native
      }
      coverImage {
        extraLarge
        large
        medium
      }
      episodes
      seasonYear
      description(asHtml: false)
      genres
      status
      siteUrl
    }
  }
}
"""

ANILIST_POPULAR_QUERY = """
query ($page: Int, $perPage: Int) {
  Page(page: $page, perPage: $perPage) {
    media(type: ANIME, sort: POPULARITY_DESC) {
      id
      title {
        romaji
        english
        native
      }
      coverImage {
        extraLarge
        large
        medium
      }
      episodes
      seasonYear
      description(asHtml: false)
      genres
      status
      siteUrl
    }
  }
}
"""


class AniListAnimeProvider(AnimeProvider):
    """Authorized fallback provider powered by AniList public GraphQL API."""

    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MovieLoad/2.0 (Anime Provider Service)",
        }

    @property
    def name(self) -> str:
        return "AniList"

    @property
    def priority(self) -> int:
        return 2

    async def availability(self) -> bool:
        try:
            client = await _get_anilist_client()
            res = await client.post(
                ANILIST_GRAPHQL_ENDPOINT,
                json={"query": "{ Media(id: 1) { id } }"}
            )
            return res.status_code == 200
        except Exception:
            return False

    def _normalize_media(self, m: dict) -> AnimeResult:
        m_id = str(m.get("id", ""))
        titles = m.get("title") or {}
        main_title = titles.get("english") or titles.get("romaji") or titles.get("native") or f"Anime #{m_id}"
        
        alt_titles = []
        for k in ("romaji", "english", "native"):
            val = titles.get(k)
            if val and val != main_title and val not in alt_titles:
                alt_titles.append(val)

        covers = m.get("coverImage") or {}
        poster = covers.get("large") or covers.get("extraLarge") or covers.get("medium")

        episodes = m.get("episodes")
        episodes_str = f"{episodes} Episodes" if episodes else "Feature / OVA"

        year = m.get("seasonYear")
        year_str = str(year) if year else None

        desc = m.get("description")
        if desc:
            desc = desc.replace("<br>", " ").replace("<i>", "").replace("</i>", "").strip()

        site_url = m.get("siteUrl") or f"https://anilist.co/anime/{m_id}"

        return AnimeResult(
            id=f"anilist:{m_id}",
            title=main_title,
            url=site_url,
            poster=poster,
            release_year=year_str,
            episodes=episodes_str,
            alternative_titles=alt_titles,
            description=desc,
            genres=m.get("genres") or [],
            status=m.get("status") or "Completed",
            provider="anilist",
            provider_id=m_id,
        )

    async def search(self, query: str, max_items: int = 20) -> List[AnimeResult]:
        clean_q = query.strip()
        if not clean_q:
            return await self.get_catalog(max_items=max_items)

        payload = {
            "query": ANILIST_SEARCH_QUERY,
            "variables": {
                "search": clean_q,
                "page": 1,
                "perPage": min(max_items, 25),
            }
        }
        try:
            client = await _get_anilist_client()
            resp = await client.post(ANILIST_GRAPHQL_ENDPOINT, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                items_raw = data.get("data", {}).get("Page", {}).get("media", [])
                return [self._normalize_media(it) for it in items_raw if it]
            else:
                logger.warning(f"[AniListProvider] GraphQL status {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            logger.error(f"[AniListProvider] Search error for '{clean_q}': {e}")
        return []

    async def get_catalog(self, page: int = 1, max_items: int = 25) -> List[AnimeResult]:
        payload = {
            "query": ANILIST_POPULAR_QUERY,
            "variables": {
                "page": page,
                "perPage": min(max_items, 30),
            }
        }
        try:
            client = await _get_anilist_client()
            resp = await client.post(ANILIST_GRAPHQL_ENDPOINT, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                items_raw = data.get("data", {}).get("Page", {}).get("media", [])
                return [self._normalize_media(it) for it in items_raw if it]
        except Exception as e:
            logger.error(f"[AniListProvider] Popular catalog error: {e}")
        return []
