"""Primary Anime Provider: AniZone (anizone.to).

Queries AniZone directly via HTTP with proper search query parameters
and extracts high-resolution cover posters from Alpine.js state blocks.
"""

from __future__ import annotations
import json
import logging
import re
from typing import List, Optional
import httpx
from bs4 import BeautifulSoup

from movie_agent.anime_providers.base import AnimeProvider, AnimeResult

logger = logging.getLogger(__name__)


class AniZoneAnimeProvider(AnimeProvider):
    """Primary anime streaming provider using AniZone."""

    def __init__(self, base_url: str = "https://anizone.to", timeout: float = 12.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self._last_cursor: Optional[str] = None
        self._last_snapshot: Optional[dict] = None
        self._last_csrf: Optional[str] = None
        self._cookies: dict[str, str] = {}

    @property
    def name(self) -> str:
        return "AniZone"

    @property
    def priority(self) -> int:
        return 1

    async def availability(self) -> bool:
        try:
            async with httpx.AsyncClient(headers=self.headers, timeout=5.0, follow_redirects=True) as client:
                res = await client.get(f"{self.base_url}/anime")
                return res.status_code == 200
        except Exception:
            return False

    def _extract_items_from_html(self, html: str) -> List[AnimeResult]:
        results: List[AnimeResult] = []
        soup = BeautifulSoup(html, "html.parser")

        # 1. Primary extraction: Parse Alpine.js x-data JSON state containing items
        for el in soup.find_all(attrs={"x-data": True}):
            xdata = el.get("x-data", "")
            if "items:" in xdata and "JSON.parse" in xdata:
                m = re.search(r"JSON\.parse\(\s*'([^']+)'", xdata)
                if m:
                    try:
                        # JS-JSON escapes forward slashes as `\/`, which Python's
                        # unicode_escape decoder warns about. Unescape them first.
                        raw = m.group(1).replace(r"\/", "/").encode("utf-8").decode("unicode_escape")
                        parsed = json.loads(raw)
                        for it in parsed:
                            slug = it.get("slug") or ""
                            url = it.get("url") or f"{self.base_url}/anime/{slug}"
                            if url:
                                url = url.replace(r"\/", "/")
                                if url.startswith("http://"):
                                    url = "https://" + url[7:]
                            
                            cover = it.get("cover")
                            if cover:
                                cover = cover.replace(r"\/", "/")
                                if cover.startswith("http://"):
                                    cover = "https://" + cover[7:]

                            main_title = it.get("main_title") or slug
                            # Clean quotes from title
                            main_title = main_title.strip('"\' ')

                            title_list = it.get("title_list") or {}
                            alt_titles = [v for v in title_list.values() if v and v != main_title]

                            episodes_txt = "Complete" if it.get("is_ongoing") is False else "Ongoing"

                            res = AnimeResult(
                                id=f"anizone:{slug}",
                                title=main_title,
                                url=url,
                                poster=cover,
                                release_year=None,
                                episodes=episodes_txt,
                                alternative_titles=alt_titles,
                                type=it.get("type", "Anime"),
                                status="Ongoing" if it.get("is_ongoing") else "Completed",
                                provider="anizone",
                                provider_id=slug,
                            )
                            results.append(res)
                        if results:
                            return results
                    except Exception as err:
                        logger.warning(f"[AniZoneProvider] Failed parsing Alpine x-data: {err}")

        # 2. Fallback DOM extraction
        seen_urls = set()
        for a in soup.select('a[href*="/anime/"]'):
            href = a.get("href") or ""
            if not href or href in seen_urls:
                continue
            if any(bad in href for bad in ("/category/", "/tag/", "/genre/", "/page/")):
                continue
            
            slug = href.split("/anime/")[-1].strip("/").split("/")[0]
            if not slug or len(slug) < 3 or slug in ("tags", "random", "ongoing", "completed"):
                continue

            full_url = href if href.startswith("http") else f"{self.base_url}/anime/{slug}"
            seen_urls.add(href)

            img = a.select_one("img")
            poster = None
            if img:
                poster = img.get("src") or img.get("data-src") or img.get(":src")
                if poster and poster.startswith("anime."):
                    poster = None

            text = a.get_text(strip=True)
            if not text and img:
                text = img.get("alt") or ""
            if len(text) < 2:
                continue

            results.append(AnimeResult(
                id=f"anizone:{slug}",
                title=text,
                url=full_url,
                poster=poster,
                provider="anizone",
                provider_id=slug
            ))

        return results

    async def search(self, query: str, max_items: int = 20) -> List[AnimeResult]:
        clean_q = query.strip()
        if not clean_q:
            return await self.get_catalog(max_items=max_items)

        url = f"{self.base_url}/anime?search={httpx.URL('', params={'search': clean_q}).params['search']}"
        try:
            async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout, follow_redirects=True) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    items = self._extract_items_from_html(resp.text)
                    # Filter items where title or alt titles match search query terms
                    q_words = [w.lower() for w in re.findall(r"\w+", clean_q)]
                    matching = []
                    for it in items:
                        t_low = it.title.lower()
                        alt_low = " ".join(it.alternative_titles).lower()
                        if any(w in t_low or w in alt_low for w in q_words):
                            matching.append(it)
                    return (matching if matching else items)[:max_items]
        except Exception as e:
            logger.error(f"[AniZoneProvider] Search error for '{query}': {e}")
        return []

    async def get_catalog(self, page: int = 1, max_items: int = 25) -> List[AnimeResult]:
        import html as html_lib

        # Page 1 (or cold reset): fetch initial HTML page and cache Livewire cursor/state
        if page == 1 or not self._last_cursor:
            url = f"{self.base_url}/anime"
            try:
                async with httpx.AsyncClient(headers=self.headers, timeout=self.timeout, follow_redirects=True) as client:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        self._cookies = dict(resp.cookies)
                        csrf_m = re.search(r'name="csrf-token"\s+content="([^"]+)"', resp.text)
                        cursor_m = re.search(r"nextCursor:\s*'([^']+)'", resp.text)
                        snapshots = re.findall(r'wire:snapshot="([^"]+)"', resp.text)
                        if csrf_m:
                            self._last_csrf = csrf_m.group(1)
                        if cursor_m:
                            self._last_cursor = cursor_m.group(1)
                        if snapshots:
                            for s in snapshots:
                                s_obj = json.loads(html_lib.unescape(s))
                                if "pages.anime-index" in s_obj.get("memo", {}).get("name", ""):
                                    self._last_snapshot = s_obj
                                    break

                        items = self._extract_items_from_html(resp.text)
                        if page == 1:
                            return items[:max_items]
            except Exception as e:
                logger.error(f"[AniZoneProvider] Catalog fetch error: {e}")
                return []

        # For page > 1, call Livewire update with nextCursor
        if page > 1 and self._last_cursor and self._last_snapshot and self._last_csrf:
            try:
                lw_headers = dict(self.headers)
                lw_headers["X-CSRF-TOKEN"] = self._last_csrf
                lw_headers["X-Requested-With"] = "XMLHttpRequest"
                lw_headers["Content-Type"] = "application/json"

                payload = {
                    "_token": self._last_csrf,
                    "components": [{
                        "snapshot": json.dumps(self._last_snapshot),
                        "updates": {},
                        "calls": [{"path": "", "method": "loadPage", "params": [self._last_cursor]}]
                    }]
                }
                async with httpx.AsyncClient(headers=lw_headers, cookies=self._cookies, timeout=self.timeout) as client:
                    res = await client.post(f"{self.base_url}/livewire/update", json=payload)
                    if res.status_code == 200:
                        data = res.json()
                        comp = data.get("components", [{}])[0]
                        effects = comp.get("effects", {})
                        if "snapshot" in comp:
                            self._last_snapshot = json.loads(comp["snapshot"])
                        dispatches = effects.get("dispatches", [])
                        for d in dispatches:
                            if d.get("name") == "items-loaded":
                                params = d.get("params", {})
                                self._last_cursor = params.get("nextCursor")
                                raw_items = params.get("items", [])
                                results: List[AnimeResult] = []
                                for it in raw_items:
                                    slug = it.get("slug") or ""
                                    url = it.get("url") or f"{self.base_url}/anime/{slug}"
                                    if url.startswith("http://"):
                                        url = "https://" + url[7:]
                                    cover = it.get("cover")
                                    if cover:
                                        cover = cover.replace(r"\/", "/")
                                        if cover.startswith("http://"):
                                            cover = "https://" + cover[7:]
                                    main_title = (it.get("main_title") or slug).strip('"\' ')
                                    results.append(AnimeResult(
                                        id=f"anizone:{slug}",
                                        title=main_title,
                                        url=url,
                                        poster=cover,
                                        release_year=None,
                                        episodes="Complete" if it.get("is_ongoing") is False else "Ongoing",
                                        type=it.get("type", "Anime"),
                                        status="Ongoing" if it.get("is_ongoing") else "Completed",
                                        provider="anizone",
                                        provider_id=slug,
                                    ))
                                if results:
                                    return results[:max_items]
            except Exception as e:
                logger.warning(f"[AniZoneProvider] Livewire loadPage error: {e}")

        return []
