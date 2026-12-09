"""FastAPI REST endpoints for MovieLoad Web Application."""

from __future__ import annotations
import asyncio
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from movie_agent.config import (
    ALLOW_LEGACY_SERVER_DOWNLOADS,
    CATALOG_PER_SOURCE_TIMEOUT,
    CATALOG_POSTER_CONCURRENCY,
    CATALOG_POSTER_MAX_ITEMS,
    CATALOG_POSTER_TIMEOUT,
    CATALOG_REQUEST_TIMEOUT,
    CATALOG_SINGLE_SITE_TIMEOUT,
    CATALOG_SOURCE_CONCURRENCY,
    CATALOG_TOTAL_BUDGET,
    DEVICE_DOWNLOADS,
    DOWNLOADS_BASE,
    SITE_REGISTRY,
)
from movie_agent.server.device_download import (
    DeviceDownloadError,
    broker as device_broker,
    normalized_media_bytes as normalize_device_media,
    sanitize_filename as device_sanitize_filename,
    stream_zip as device_stream_zip,
)
from movie_agent.server.task_runner import task_runner
from movie_agent.server.ws import ws_manager

router = APIRouter(prefix="/api")

GENRES_CONFIG = [
    {"id": 0, "name": "All", "group": "main", "domain": "Multi-Source", "badge": "All Catalogues", "icon": "sparkles"},
    {"id": 1, "name": "KDRAMA", "group": "regional", "domain": "thenkiri.com", "badge": "Korean Drama", "icon": "film"},
    {"id": 2, "name": "CDRAMA", "group": "regional", "domain": "dramakey.com", "badge": "Chinese Drama", "icon": "tv"},
    {"id": 3, "name": "Hollywood", "group": "regional", "domain": "thenkiri.com / newtoxic.com / goojara.to", "badge": "Western Movies", "icon": "clapperboard"},
    {"id": 4, "name": "Nollywood", "group": "regional", "domain": "9jarocks.net / fzmovies.net", "badge": "Nigerian Cinema", "icon": "video"},
    {"id": 18, "name": "Nollywood Series", "group": "regional", "domain": "9jarocks.net", "badge": "Nollywood TV", "icon": "tv"},
    {"id": 6, "name": "Bollywood", "group": "regional", "domain": "thenkiri.com / mkvmoviespoint", "badge": "Indian Cinema", "icon": "flame"},
    {"id": 8, "name": "Action", "group": "genre", "domain": "thenkiri.com", "badge": "High Octane Action", "icon": "flame"},
    {"id": 9, "name": "Comedy", "group": "genre", "domain": "thenkiri.com", "badge": "Laugh Out Loud", "icon": "laugh"},
    {"id": 10, "name": "Romance", "group": "genre", "domain": "thenkiri.com", "badge": "Love & Passion", "icon": "heart"},
    {"id": 11, "name": "Thriller", "group": "genre", "domain": "thenkiri.com", "badge": "Edge of Seat", "icon": "shield"},
    {"id": 12, "name": "Horror", "group": "genre", "domain": "thenkiri.com", "badge": "Supernatural & Terror", "icon": "ghost"},
    {"id": 13, "name": "Sci-Fi", "group": "genre", "domain": "thenkiri.com", "badge": "Futuristic & Space", "icon": "rocket"},
    {"id": 14, "name": "Fantasy", "group": "genre", "domain": "thenkiri.com", "badge": "Magic & Myth", "icon": "wand"},
    {"id": 15, "name": "Crime", "group": "genre", "domain": "thenkiri.com", "badge": "Mystery & Mob", "icon": "briefcase"},
    {"id": 16, "name": "Adventure", "group": "genre", "domain": "thenkiri.com", "badge": "Epic Expeditions", "icon": "compass"},
    {"id": 17, "name": "Mystery", "group": "genre", "domain": "thenkiri.com", "badge": "Enigmas & Clues", "icon": "help-circle"},
    {"id": 7, "name": "Cartoon", "group": "genre", "domain": "thenkiri.com / archive.org", "badge": "Cartoons & Animation", "icon": "palette"},
    {"id": 5, "name": "Anime", "group": "genre", "domain": "anizone.to", "badge": "Japanese Animation", "icon": "sparkles"},
    {"id": 19, "name": "Goojara", "group": "genre", "domain": "goojara.to", "badge": "Fallback Movies & Series", "icon": "film"},
]

SITE_GENRE_NAMES: Dict[int, str] = {g["id"]: g["name"] for g in GENRES_CONFIG}


class DownloadRequest(BaseModel):
    title: str
    folder_name: str
    genre: str
    episodes: List[Dict[str, Any]]
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    year: Optional[str] = None
    synopsis: Optional[str] = None
    detail_url: Optional[str] = None


class DownloadCheckRequest(BaseModel):
    title: str
    folder_name: str
    episodes: List[Dict[str, Any]] = []


class DevicePrepareRequest(BaseModel):
    """Resolve exactly one episode and receive a short-lived streaming ticket."""

    title: str
    year: Optional[str] = None
    genre: str = ""
    is_series: bool = False
    episode: Dict[str, Any]
    episode_num: int = 1
    episode_title: str = ""
    variant: str = ""


class DeviceReleaseRequest(BaseModel):
    ticket_ids: List[str] = []


class VerificationClickRequest(BaseModel):
    session_id: str
    x_pct: float
    y_pct: float


@router.get("/genres")
async def get_genres() -> Dict[str, Any]:
    """Get supported genres and their source configurations."""
    return {"genres": GENRES_CONFIG}


# Global in-memory catalog cache: cache_key -> (timestamp, items)
CATALOG_CACHE: Dict[str, tuple[float, List[Dict[str, Any]]]] = {}
CATALOG_LOCKS: Dict[str, asyncio.Lock] = {}
DETAILS_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}
DETAILS_LOCKS: Dict[str, asyncio.Lock] = {}
INGESTION_TIMESTAMPS: Dict[str, float] = {}
CACHE_TTL_SECONDS = 300  # 5 minutes

POSTER_CACHE: Dict[str, str] = {}
# Remember poster misses so repeated library loads don't re-hit slow metadata APIs.
POSTER_NEGATIVE_CACHE: Dict[str, float] = {}
POSTER_NEGATIVE_TTL = 300.0

# Building an httpx.AsyncClient costs ~3.7s here (certificate bundle loading).
# One shared client avoids paying that once per poster / per library request.
_POSTER_CLIENT: Any = None
_POSTER_CLIENT_LOCK = asyncio.Lock()


async def _get_poster_client():
    global _POSTER_CLIENT
    if _POSTER_CLIENT is not None:
        return _POSTER_CLIENT
    async with _POSTER_CLIENT_LOCK:
        if _POSTER_CLIENT is None:
            import httpx
            _POSTER_CLIENT = await asyncio.to_thread(httpx.AsyncClient, timeout=3.0)
    return _POSTER_CLIENT


async def resolve_poster_for_title(title: str, genre: str = "") -> Optional[str]:
    """Resolve high-res movie or drama poster artwork from public metadata services."""
    if not title:
        return None
    from movie_agent.content_identity import normalize_title
    clean_t = normalize_title(title)
    if not clean_t or len(clean_t) < 2:
        return None
    cache_k = f"{clean_t.lower()}:{genre.lower()}"
    if cache_k in POSTER_CACHE:
        return POSTER_CACHE[cache_k]
    negative_at = POSTER_NEGATIVE_CACHE.get(cache_k)
    if negative_at and (time.time() - negative_at) < POSTER_NEGATIVE_TTL:
        return None

    # 1. If Anime, check AniList
    if "anime" in (genre or "").lower():
        try:
            from movie_agent.anime_providers.anilist_provider import AniListAnimeProvider
            ap = AniListAnimeProvider()
            res = await ap.search(clean_t, max_items=1)
            if res and res[0].poster:
                POSTER_CACHE[cache_k] = res[0].poster
                POSTER_NEGATIVE_CACHE.pop(cache_k, None)
                return res[0].poster
        except Exception:
            pass

    # 2. Try TVMaze (for TV shows, dramas, anime)
    try:
        client = await _get_poster_client()
        r = await client.get("https://api.tvmaze.com/singlesearch/shows", params={"q": clean_t})
        if r.status_code == 200:
            img_data = r.json().get("image") or {}
            poster = img_data.get("original") or img_data.get("medium")
            if poster:
                POSTER_CACHE[cache_k] = poster
                POSTER_NEGATIVE_CACHE.pop(cache_k, None)
                return poster
    except Exception:
        pass

    # 3. Try iTunes Search API
    try:
        client = await _get_poster_client()
        r = await client.get("https://itunes.apple.com/search", params={"term": clean_t, "media": "movie", "limit": 1})
        if r.status_code == 200:
            results = r.json().get("results") or []
            if results:
                art = results[0].get("artworkUrl100")
                if art:
                    poster = re.sub(r"\d+x\d+bb", "600x600bb", art)
                    POSTER_CACHE[cache_k] = poster
                    POSTER_NEGATIVE_CACHE.pop(cache_k, None)
                    return poster
    except Exception:
        pass

    POSTER_NEGATIVE_CACHE[cache_k] = time.time()
    return None


@router.get("/catalog")
async def get_catalog(
    site: int = Query(default=0, ge=0, le=30),
    query: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=100),
) -> Dict[str, Any]:
    """Fetch movie/series catalog for a selected genre and search term with caching, locking, and pagination."""
    clean_q = (query or "").strip()
    cache_key = f"{site}:{clean_q.lower()}:p{page}"
    now = time.time()

    # 1. Check valid cache
    if cache_key in CATALOG_CACHE:
        cached_time, cached_items = CATALOG_CACHE[cache_key]
        if (now - cached_time) < CACHE_TTL_SECONDS and cached_items:
            return {
                "site": site,
                "query": clean_q,
                "page": page,
                "has_more": len(cached_items) >= (12 if clean_q else 16),
                "total": len(cached_items),
                "items": cached_items,
                "cached": True
            }

    # 2. In-flight lock to prevent duplicate concurrent browser launches
    if cache_key not in CATALOG_LOCKS:
        CATALOG_LOCKS[cache_key] = asyncio.Lock()

    async with CATALOG_LOCKS[cache_key]:
        # Re-check cache after acquiring lock
        if cache_key in CATALOG_CACHE:
            cached_time, cached_items = CATALOG_CACHE[cache_key]
            if (now - cached_time) < CACHE_TTL_SECONDS and cached_items:
                return {
                    "site": site,
                    "query": clean_q,
                    "page": page,
                    "has_more": len(cached_items) >= (4 if clean_q else 8),
                    "total": len(cached_items),
                    "items": cached_items,
                    "cached": True
                }

        from movie import fetch_catalog
        from movie_agent.scrapers.base import is_nav_or_menu_title, is_query_relevant
        from movie_agent.content_identity import is_item_valid_for_genre, deduplicate_catalog_items

        try:
            if site == 0:
                # "ALL" CATALOGUE: bounded fan-out under ONE request deadline.
                # A hung host can no longer consume the whole proxy budget: we
                # keep what finished, cancel the rest and await their cleanup.
                if clean_q:
                    # Search prioritises the primary genre sources.
                    target_sites = [1, 2, 3, 4, 5, 6, 7]
                else:
                    target_sites = [1, 2, 3, 4, 8, 9, 10, 11, 18, 5, 7, 6]

                sem = asyncio.Semaphore(CATALOG_SOURCE_CONCURRENCY)

                async def fetch_one_site(s_id: int):
                    async with sem:
                        try:
                            g_name = SITE_GENRE_NAMES.get(s_id, "Movie")
                            items_raw = await asyncio.wait_for(
                                fetch_catalog(
                                    str(s_id),
                                    max_items=15 if clean_q else 12,
                                    search_query=clean_q,
                                    page=page,
                                ),
                                timeout=CATALOG_PER_SOURCE_TIMEOUT,
                            )
                            clean_items = []
                            for it in (items_raw or []):
                                t_raw = it.get("title") or ""
                                t_lower = t_raw.lower().strip()
                                u_lower = (it.get("url") or "").lower().strip()
                                if len(t_lower) < 3 or not u_lower or is_nav_or_menu_title(t_raw):
                                    continue
                                if u_lower in ("#", "/", "") or u_lower.startswith("javascript:") or u_lower.endswith("-menu/") or "/menu/" in u_lower:
                                    continue
                                if clean_q and not is_query_relevant(t_raw, clean_q):
                                    continue
                                if t_lower in ("c-dramas", "c-drama", "how to download", "home", "menu", "search", "categories"):
                                    continue
                                if any(bad in u_lower for bad in ("/chinese-drama-menu-dramakey", "/how-to-download")):
                                    continue
                                item_dict = dict(it)
                                item_dict["genre"] = g_name
                                item_dict["site"] = s_id
                                if item_dict.get("url") and item_dict["url"] not in INGESTION_TIMESTAMPS:
                                    INGESTION_TIMESTAMPS[item_dict["url"]] = now - len(clean_items)
                                clean_items.append(item_dict)
                            return clean_items
                        except asyncio.CancelledError:
                            # Let the request-level deadline unwind cleanly;
                            # fetch_html_with_fallback closes its browser in a
                            # finally block, so no Playwright process is left.
                            raise
                        except Exception as err:
                            print(f"[All Catalog] Site {s_id} fetch error: {err}")
                            return []

                tasks = {s: asyncio.create_task(fetch_one_site(s)) for s in target_sites}
                done, pending = await asyncio.wait(
                    list(tasks.values()), timeout=CATALOG_REQUEST_TIMEOUT
                )
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

                results = []
                for s_id in target_sites:
                    task = tasks[s_id]
                    if (
                        task in done
                        and not task.cancelled()
                        and task.exception() is None
                    ):
                        value = task.result()
                        results.append(value if isinstance(value, list) else [])
                    else:
                        results.append([])

                # Populate individual genre caches if fetching default catalog
                if not clean_q:
                    for s_id, s_res in zip(target_sites, results):
                        if isinstance(s_res, list) and s_res:
                            CATALOG_CACHE[f"{s_id}::p{page}"] = (now, s_res)

                # Round-robin interleave results from each genre for rich variety
                genre_buckets = [r for r in results if isinstance(r, list) and r]
                interleaved_items = []
                seen_urls: set[str] = set()
                seen_titles: set[str] = set()
                max_bucket_len = max(len(b) for b in genre_buckets) if genre_buckets else 0

                for i in range(max_bucket_len):
                    for bucket in genre_buckets:
                        if i < len(bucket):
                            it = bucket[i]
                            u = it.get("url", "")
                            t = (it.get("title") or "").lower().strip()
                            norm_t = re.sub(r"[\W_]+", "", t)
                            if u not in seen_urls and norm_t not in seen_titles:
                                seen_urls.add(u)
                                seen_titles.add(norm_t)
                                interleaved_items.append(it)

                items = deduplicate_catalog_items(interleaved_items)
            else:
                raw_items = await asyncio.wait_for(
                    fetch_catalog(str(site), max_items=max(limit, 35), search_query=clean_q if clean_q else "", page=page),
                    timeout=CATALOG_SINGLE_SITE_TIMEOUT
                )
                filtered_items = []
                g_name = SITE_GENRE_NAMES.get(site, "Movie")
                for idx, it in enumerate(raw_items or []):
                    t_raw = it.get("title") or ""
                    t_lower = t_raw.lower().strip()
                    u_lower = (it.get("url") or "").lower().strip()
                    if len(t_lower) < 3 or not u_lower or is_nav_or_menu_title(t_raw):
                        continue
                    if u_lower in ("#", "/", "") or u_lower.startswith("javascript:") or u_lower.endswith("-menu/") or "/menu/" in u_lower:
                        continue
                    if clean_q and not is_query_relevant(t_raw, clean_q):
                        continue
                    if t_lower in ("c-dramas", "c-drama", "how to download", "home", "menu", "search", "categories", "visit series page", "visit drama page", "skip to content"):
                        continue
                    if any(bad in u_lower for bad in ("/chinese-drama-menu-dramakey", "/how-to-download")):
                        continue
                    # Strict genre isolation: prevent cross-genre contamination
                    if not is_item_valid_for_genre(it, g_name):
                        continue
                    item_dict = dict(it)
                    item_dict["genre"] = g_name
                    item_dict["site"] = site
                    if item_dict.get("url") and item_dict["url"] not in INGESTION_TIMESTAMPS:
                        INGESTION_TIMESTAMPS[item_dict["url"]] = now - idx
                    filtered_items.append(item_dict)

                # Deduplicate catalog items so no movie or drama appears more than once
                items = deduplicate_catalog_items(filtered_items)

            # Automated Fallback to Goojara when primary search yields 0 items.
            # It only runs when there is budget left -- otherwise it would push
            # an already slow request past the proxy limit.
            remaining_budget = CATALOG_TOTAL_BUDGET - (time.time() - now)
            if (
                not items
                and clean_q
                and remaining_budget > 2.0
                and site in (0, 3, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 19)
            ):
                try:
                    from movie_agent.scrapers.goojara_scraper import fetch_catalog as fetch_goojara
                    fb_raw = await asyncio.wait_for(
                        fetch_goojara(site_choice="19", max_items=20, search_query=clean_q),
                        timeout=min(12.0, remaining_budget - 1.0),
                    )
                    g_name = SITE_GENRE_NAMES.get(site, "Movie")
                    for idx, it in enumerate(fb_raw or []):
                        t_raw = it.get("title") or ""
                        if not is_query_relevant(t_raw, clean_q):
                            continue
                        item_dict = dict(it)
                        item_dict["genre"] = g_name
                        item_dict["site"] = site or 19
                        item_dict["catalogue_note"] = "Fallback Source (Goojara)"
                        items.append(item_dict)
                    items = deduplicate_catalog_items(items)
                except Exception as fb_err:
                    print(f"[Catalog Search Fallback] Goojara fallback error: {fb_err}")

            if items:
                # Enrich missing posters with bounded concurrency and a hard
                # deadline. Each lookup can hit three metadata APIs, so an
                # unbounded gather is both a memory and a latency hazard.
                poster_sem = asyncio.Semaphore(CATALOG_POSTER_CONCURRENCY)

                async def _enrich_poster(item_dict):
                    if not item_dict.get("poster"):
                        try:
                            async with poster_sem:
                                p = await resolve_poster_for_title(
                                    item_dict.get("title", ""),
                                    item_dict.get("genre", ""),
                                )
                            if p:
                                item_dict["poster"] = p
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            pass

                poster_tasks = [
                    asyncio.create_task(_enrich_poster(it))
                    for it in items[:CATALOG_POSTER_MAX_ITEMS]
                ]
                if poster_tasks:
                    _, pending_posters = await asyncio.wait(
                        poster_tasks, timeout=CATALOG_POSTER_TIMEOUT
                    )
                    for task in pending_posters:
                        task.cancel()
                    if pending_posters:
                        await asyncio.gather(*pending_posters, return_exceptions=True)
                CATALOG_CACHE[cache_key] = (time.time(), items)

            return {
                "site": site,
                "query": clean_q,
                "page": page,
                "has_more": len(items) >= (4 if clean_q else 8),
                "total": len(items),
                "items": items,
                "cached": False
            }
        except Exception as e:
            # If fetch failed but we have stale cache, serve it
            if cache_key in CATALOG_CACHE:
                _, stale_items = CATALOG_CACHE[cache_key]
                if stale_items:
                    return {
                        "site": site,
                        "query": clean_q,
                        "page": page,
                        "has_more": len(stale_items) >= (4 if clean_q else 8),
                        "total": len(stale_items),
                        "items": stale_items,
                        "cached": True,
                        "warning": f"Serving cached catalog: {e}"
                    }
            # Graceful response instead of 500 error
            return {
                "site": site,
                "query": clean_q,
                "page": page,
                "has_more": False,
                "total": 0,
                "items": [],
                "error": f"Remote source is currently slow or unreachable. Please try again: {e}"
            }


@router.get("/search/ai")
async def ai_search(
    query: str = Query(..., min_length=1),
    genre: int = Query(default=0, ge=0, le=18),
    limit: int = Query(default=24, ge=1, le=50)
) -> Dict[str, Any]:
    """Intelligent AI-assisted movie search and discovery endpoint.
    Handles misspellings, natural language descriptions, actor/plot queries, and intent ranking.
    """
    from movie_agent.ai.search_engine import ai_search_engine
    return await ai_search_engine.search(query=query, genre_id=genre, limit=limit)


@router.post("/search/conversation")
async def conversational_search(request: Request) -> Dict[str, Any]:
    """Conversational AI movie discovery agent with multi-turn memory and plot overview matching."""
    from movie_agent.ai.conversational_agent import (
        conversational_agent,
        ConversationalSearchRequest,
        ChatMessage
    )
    body = await request.json()
    chat_req = ConversationalSearchRequest(
        session_id=body.get("session_id", "default"),
        message=body.get("message", ""),
        genre_id=body.get("genre_id", 0),
        history=[ChatMessage(**h) for h in body.get("history", [])]
    )
    resp = await conversational_agent.process_turn(chat_req)
    return resp.model_dump()


@router.get("/details")
async def get_details(url: str = Query(...)) -> Dict[str, Any]:
    """Inspect drama/series page and extract all episode download links (Fast HTTP-first)."""
    import httpx
    from bs4 import BeautifulSoup
    from movie import sort_and_verify_episodes, fetch_page_links

    # 0. Library item details handling
    if url.startswith("library://"):
        folder_name = url.replace("library://", "").strip("/ ")
        folder_path = Path(DOWNLOADS_BASE) / folder_name
        if folder_path.exists() and folder_path.is_dir():
            media_files = [f for f in folder_path.iterdir() if f.is_file() and f.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi")]
            meta_file = folder_path / ".series_metadata.json"
            meta_data = None
            if meta_file.exists():
                try:
                    with open(meta_file, "r", encoding="utf-8") as mf:
                        meta_data = json.load(mf)
                except Exception:
                    pass

            from movie import extract_episode_num

            # If remote detail_url is preserved in metadata, attempt online resolution to get full original catalogue
            detail_url = (meta_data.get("detail_url") or meta_data.get("source_url")) if meta_data else None
            if detail_url and detail_url != url:
                try:
                    online_details = await get_details(detail_url)
                    if online_details and online_details.get("episodes"):
                        # Attach local playback stream URLs and local filenames for all downloaded episodes
                        for ep in online_details["episodes"]:
                            ep_n = ep.get("episode_num")
                            for mf in media_files:
                                if extract_episode_num(mf.name) == ep_n:
                                    ep["stream_url"] = (
                                        f"/api/stream/{quote(folder_name, safe='')}/{quote(mf.name, safe='')}"
                                    )
                                    ep["local_file"] = mf.name
                                    break
                        if meta_data:
                            if meta_data.get("poster") and not online_details.get("poster"):
                                online_details["poster"] = meta_data.get("poster")
                            if meta_data.get("synopsis") and not online_details.get("synopsis"):
                                online_details["synopsis"] = meta_data.get("synopsis")
                        return online_details
                except Exception as e:
                    print(f"[Library Details] Fallback to disk scan: {e}")

            # Local fallback: Extract true natural episode numbers from filenames
            title = meta_data.get("title") if meta_data else folder_name.replace("_", " ")
            episodes = []
            for mf in media_files:
                ep_num = extract_episode_num(mf.name)
                episodes.append({
                    "text": f"Episode {ep_num}" if ep_num != 9999 else mf.stem,
                    "href": f"/api/download-file/{quote(folder_name, safe='')}/{quote(mf.name, safe='')}",
                    "episode_num": ep_num,
                    "stream_url": f"/api/stream/{quote(folder_name, safe='')}/{quote(mf.name, safe='')}",
                    "local_file": mf.name,
                })

            if episodes and all(x["episode_num"] == 9999 for x in episodes):
                episodes.sort(key=lambda x: x["text"])
                for i, ep in enumerate(episodes, start=1):
                    ep["episode_num"] = i
            else:
                episodes.sort(key=lambda x: x["episode_num"])

            from movie_agent.content_overview import resolve_verified_overview, is_valid_plot_summary
            synopsis_val = meta_data.get("synopsis") if meta_data else None
            if not is_valid_plot_summary(synopsis_val):
                inferred_type = "series" if len(media_files) > 1 else "movie"
                synopsis_val = await resolve_verified_overview(
                    raw_title=title,
                    year=meta_data.get("year") if meta_data else None,
                    genre=meta_data.get("genre") if meta_data else None,
                    content_type=meta_data.get("content_type") if meta_data else inferred_type,
                    source="library",
                    source_synopsis=None,
                )
                if meta_file.exists() and meta_data and synopsis_val and synopsis_val != "Plot summary unavailable at the moment.":
                    try:
                        meta_data["synopsis"] = synopsis_val
                        with open(meta_file, "w", encoding="utf-8") as mf:
                            json.dump(meta_data, mf, indent=2)
                    except Exception:
                        pass

            return {
                "title": title,
                "url": url,
                "poster": meta_data.get("poster") if meta_data else None,
                "synopsis": synopsis_val or "Plot summary unavailable at the moment.",
                "is_series": len(media_files) > 1 or (meta_data and meta_data.get("content_type") == "series"),
                "content_type": meta_data.get("content_type") if meta_data else ("series" if len(media_files) > 1 else "movie"),
                "episodes": episodes
            }

    # 1. Cartoon / Classic Animation Special Handling
    if any(k in url for k in ["archive.org", "peach.blender.org", "durian.blender.org", "test-videos.co.uk"]):
        from movie_agent.scrapers.cartoon_scraper import CLASSIC_CARTOONS
        from movie_agent.content_overview import resolve_verified_overview
        for item in CLASSIC_CARTOONS:
            if item.get("url") == url or item.get("media_url") == url:
                c_synopsis = await resolve_verified_overview(
                    raw_title=item["title"],
                    year=None,
                    genre="Cartoon",
                    content_type="movie",
                    source="archive.org",
                )
                return {
                    "title": item["title"],
                    "url": url,
                    "poster": item.get("poster"),
                    "synopsis": c_synopsis,
                    "episodes": [{
                        "text": item.get("episodes", "Animation Feature"),
                        "href": item.get("media_url") or url,
                        "episode_num": 1,
                        "stream_url": item.get("media_url") or url,
                    }]
                }
        if "archive.org/details/" in url:
            ident = url.split("details/")[-1].strip("/").split("?")[0]
            clean_ident_title = ident.replace("_", " ").title()
            stream_link = f"https://archive.org/download/{ident}/{ident}_512kb.mp4"
            c_synopsis = await resolve_verified_overview(
                raw_title=clean_ident_title,
                year=None,
                genre="Cartoon",
                content_type="movie",
                source="archive.org",
            )
            return {
                "title": clean_ident_title,
                "url": url,
                "poster": f"https://archive.org/services/img/{ident}",
                "synopsis": c_synopsis,
                "episodes": [{
                    "text": "Full Feature",
                    "href": stream_link,
                    "episode_num": 1,
                    "stream_url": stream_link,
                }]
            }

    # Check cache for fast repeated views
    now = time.time()
    if url in DETAILS_CACHE:
        cached_time, cached_data = DETAILS_CACHE[url]
        if (now - cached_time) < CACHE_TTL_SECONDS and cached_data and cached_data.get("episodes"):
            return cached_data

    # 2. Fast HTTP-first extraction (~0.3s - 1.5s)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=25.0) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.text) > 500:
                soup = BeautifulSoup(resp.text, "html.parser")

                # Extract Clean Title
                title = ""
                og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "og:title"})
                if og_title and og_title.get("content"):
                    raw_title = og_title["content"].strip()
                    # Clean title
                    title = re.sub(r"^(?:DOWNLOAD\s+|Watch\s+)", "", raw_title, flags=re.IGNORECASE).strip()
                    title = re.sub(r"\s*\|\s*(?:DramaKey|Thenkiri|Nkiri|ToxicWap|NetNaija|Anizone).*$", "", title, flags=re.IGNORECASE).strip()

                if not title:
                    h1 = soup.select_one("h1.entry-title, .entry-title, h1, .post-title")
                    if h1:
                        title = h1.get_text(strip=True)

                if not title:
                    title_tag = soup.find("title")
                    if title_tag:
                        raw_title = title_tag.get_text(strip=True)
                        title = re.sub(r"^(?:DOWNLOAD\s+|Watch\s+)", "", raw_title, flags=re.IGNORECASE).strip()
                        title = re.sub(r"\s*\|\s*(?:DramaKey|Thenkiri|Nkiri|ToxicWap|NetNaija|Anizone).*$", "", title, flags=re.IGNORECASE).strip()

                # Extract Poster
                poster = None
                og_img = soup.find("meta", property="og:image") or soup.find("meta", attrs={"name": "og:image"})
                if og_img and og_img.get("content"):
                    poster = og_img["content"]
                if not poster:
                    hero_img = soup.select_one(".entry-content img, article img, .post-thumbnail img")
                    if hero_img:
                        poster = hero_img.get("src") or hero_img.get("data-src")

                # Extract Synopsis from authentic DOM narrative
                from movie_agent.content_overview import extract_source_plot_summary, resolve_verified_overview
                source_plot = extract_source_plot_summary(soup)

                # Decompose noisy layout elements to prevent nav/sidebar/footer pollution
                for selector in [
                    "header", "footer", "nav", "aside",
                    ".sidebar", ".widget", ".widget-area", "#sidebar",
                    ".comments-area", "#comments", "#respond", ".comment-list",
                    ".pagination", ".nav-links", ".page-numbers",
                    ".post-navigation", ".related-posts", ".breadcrumb", ".breadcrumbs",
                    ".menu", ".nav-menu", ".site-header", ".site-footer",
                    ".tagcloud", ".tags-links", ".cat-links", ".social-share", ".share-buttons"
                ]:
                    for el in soup.select(selector):
                        el.decompose()

                # Scope link search to the main article/entry content
                content_area = soup.select_one(
                    ".entry-content, .post-content, article .content, .download-links, #download, article, main"
                ) or soup

                # Extract Download Host Links (strictly external file hosts, direct media, or stream providers)
                host_keywords = [
                    "downloadwella", "wetafiles", "loadedfiles", "pixeldrain", "mega.nz", "mediafire",
                    "drive.google", "vcloud", "gdtot", "filepress", "gdflix", "hubcloud",
                    "sharer", "kwik", "sbthe", "buzzheavier", "gofile",
                    "1fichier", "uptobox", "streamtape", "doodstream", "mixdrop",
                    "supervideo", "upstream", "streamwish", "voe", "filelions",
                    ".mp4", ".mkv", ".webm"
                ]

                disallowed_url_substrings = [
                    "/category/", "/tag/", "/genre/", "/author/", "/page/", "/?s=",
                    "wp-content/themes", "wp-content/plugins", "wp-includes/", "wp-admin/",
                    "#comment", "#respond", "/comments/", "/how-to-", "/tech/",
                    "facebook.com", "twitter.com", "t.me", "telegram.me", "whatsapp.com",
                    "instagram.com", "youtube.com", "obqj2.com", "associationfoam.com"
                ]
                date_archive_regex = re.compile(r'/\d{4}/\d{2}(?:/|$)')

                from urllib.parse import urljoin
                extracted_links = []
                seen_hrefs = set()

                for a in content_area.find_all("a", href=True):
                    h = a["href"].strip()
                    lower_h = h.lower()

                    if not lower_h.startswith(("http://", "https://", "/")):
                        continue
                    if any(bad in lower_h for bad in disallowed_url_substrings):
                        continue
                    if date_archive_regex.search(lower_h):
                        continue

                    # Check if matches valid host pattern
                    is_valid = any(k in lower_h for k in host_keywords)

                    # Anizone anime episode links
                    if not is_valid and "anizone.to" in url and ("/episode/" in lower_h or "/watch/" in lower_h):
                        is_valid = True

                    # Goojara episode or watch links (exclude nav links)
                    if not is_valid and ("goojara.to" in url or "ww1.goojara.to" in url):
                        if lower_h.rstrip("/").endswith(("/watch-movies", "/watch-series", "/watch-movies-recent", "/watch-movies-year", "/watch-movies-az")):
                            continue
                        if "/watch-" in lower_h or "/e" in lower_h or "/m" in lower_h:
                            is_valid = True

                    if not is_valid:
                        continue

                    if h.startswith("/"):
                        h = urljoin(url, h)

                    canon_h = h.replace("http://", "https://")
                    if canon_h in seen_hrefs:
                        continue
                    seen_hrefs.add(canon_h)

                    txt = a.get_text(strip=True)
                    # If anchor text is generic, check parent container for episode numbering
                    parent = a.find_parent(["p", "div", "li", "tr", "td"])
                    if parent:
                        parent_txt = parent.get_text(" ", strip=True)
                        ep_m = re.search(r'\b(?:ep|episode)\s*(\d{1,4})\b', parent_txt, re.IGNORECASE)
                        if ep_m and not re.search(r'\b(?:ep|episode)\s*(\d{1,4})\b', txt, re.IGNORECASE):
                            txt = f"Episode {ep_m.group(1)} - {txt}" if txt else f"Episode {ep_m.group(1)}"

                    if not txt:
                        txt = "Download Media"

                    extracted_links.append({"text": txt, "href": h})

                # Ratedwap multi-hop: check format folders (/Full-HD, /Season-, /HD) for .mp4.html
                if not extracted_links and "ratedwap.com" in url:
                    folder_links = []
                    for a in soup.find_all("a", href=True):
                        h = a["href"]
                        t = a.get_text(strip=True)
                        if any(k in h.lower() for k in ["/season-", "/full-hd", "/hd-movie", "/episode-", "/new/1/2"]):
                            folder_links.append((t, urljoin(url, h)))

                    if folder_links:
                        for f_name, f_url in folder_links[:5]:
                            try:
                                rf = await client.get(f_url)
                                soup_f = BeautifulSoup(rf.text, "html.parser")
                                for a in soup_f.find_all("a", href=True):
                                    h = a["href"]
                                    if ".mp4.html" in h.lower() or ".mkv.html" in h.lower():
                                        txt = a.get_text(strip=True) or f_name
                                        extracted_links.append({"text": txt, "href": urljoin(f_url, h)})
                            except Exception:
                                pass
                    else:
                        for a in soup.find_all("a", href=True):
                            h = a["href"]
                            if ".mp4.html" in h.lower() or ".mkv.html" in h.lower():
                                txt = a.get_text(strip=True) or "Download Movie"
                                extracted_links.append({"text": txt, "href": urljoin(url, h)})

                if not extracted_links and ("goojara.to" in url or "ww1.goojara.to" in url):
                    extracted_links.append({"text": "Full Feature Stream", "href": url})

                if extracted_links:
                    sorted_links, _, _ = sort_and_verify_episodes(extracted_links)

                    # Determine if title is a single feature movie or multi-episode series
                    title_lower = (title or "").lower()
                    is_movie_title = any(k in title_lower for k in ["movie", "film", "cinema"]) and not any(
                        k in title_lower for k in ["season", "s0", "s1", "s2", "s3", "s4", "s5", "series", "complete episode"]
                    )
                    quality_pattern = re.compile(r'\b(360p|480p|540p|720p|1080p|2160p|4k|hd|sd|bluray|web-dl)\b', re.IGNORECASE)
                    all_quality_options = len(sorted_links) > 0 and all(
                        quality_pattern.search(item.get("text", "")) or quality_pattern.search(item.get("href", ""))
                        for item in sorted_links
                    )
                    is_series = not (is_movie_title or all_quality_options or len(sorted_links) == 1)
                    content_type = "series" if is_series else "movie"

                    # Normalize episode titles if series has generic labels
                    if is_series:
                        for item in sorted_links:
                            t = (item.get("text") or "").strip()
                            ep_n = item.get("episode_num")
                            if t.lower() in ("download episode", "download movie", "download media", "download", "click here", "watch online", ""):
                                item["text"] = f"Episode {ep_n}" if ep_n else "Episode"

                    # If it is a movie with quality options, ensure labels are clean
                    if not is_series:
                        for item in sorted_links:
                            t = item.get("text", "")
                            qm = quality_pattern.search(t) or quality_pattern.search(item.get("href", ""))
                            if qm and "movie" not in t.lower():
                                item["text"] = f"{t} (Full Movie)"

                    # Resolve verified plot summary with strict exact-movie disambiguation
                    plot_summary = await resolve_verified_overview(
                        raw_title=title or "Selected Title",
                        year=None,
                        genre=None,
                        content_type=content_type,
                        source=url,
                        source_synopsis=source_plot,
                    )

                    res_data = {
                        "title": title or "Selected Title",
                        "url": url,
                        "poster": poster,
                        "synopsis": plot_summary,
                        "is_series": is_series,
                        "content_type": content_type,
                        "episodes": sorted_links
                    }
                    if sorted_links:
                        DETAILS_CACHE[url] = (time.time(), res_data)
                    return res_data
    except Exception as http_err:
        err_msg = str(http_err)
        print(f"    [Fast HTTP Details] Warning on {url[:60]}: {err_msg}. Falling back to browser...")
        if "getaddrinfo failed" in err_msg or "Name or service not known" in err_msg:
            return {
                "title": "Selected Title",
                "url": url,
                "poster": None,
                "synopsis": "Plot summary unavailable at the moment.",
                "is_series": False,
                "content_type": "movie",
                "episodes": [],
                "error": f"DNS resolution failed: {err_msg}"
            }

    # 3. Fallback to Browser Extraction
    try:
        links = await asyncio.wait_for(fetch_page_links(url), timeout=25.0)
        sorted_links, _, _ = sort_and_verify_episodes(links)
        is_series = len(sorted_links) > 1
        browser_summary = await resolve_verified_overview(
            raw_title="Selected Title",
            year=None,
            genre=None,
            content_type="series" if is_series else "movie",
            source=url,
            source_synopsis=None,
        )
        res_data = {
            "title": "Selected Title",
            "url": url,
            "poster": None,
            "synopsis": browser_summary,
            "is_series": is_series,
            "content_type": "series" if is_series else "movie",
            "episodes": sorted_links or links or []
        }
        if sorted_links or links:
            DETAILS_CACHE[url] = (time.time(), res_data)
        return res_data
    except Exception as e:
        # Graceful return with informative structure rather than unhandled 500 error
        return {
            "title": "Selected Title",
            "url": url,
            "poster": None,
            "synopsis": "Plot summary unavailable at the moment.",
            "episodes": [],
            "error": str(e)
        }


@router.post("/download/check")
async def check_download_status(req: DownloadCheckRequest) -> Dict[str, Any]:
    """Check physical disk and active task runner state to prevent duplicate downloads."""
    status = task_runner.check_content_download_status(
        title=req.title,
        folder_name=req.folder_name,
        episodes=req.episodes
    )
    return status


def _reject_legacy_restart(action: str) -> None:
    """Block any request that would resume server-side media writes.

    With device downloads enabled the server never stores media, so restarting a
    legacy task would violate that promise.
    """
    if DEVICE_DOWNLOADS and not ALLOW_LEGACY_SERVER_DOWNLOADS:
        raise HTTPException(
            status_code=410,
            detail={
                "code": "DEVICE_DOWNLOADS_ONLY",
                "message": (
                    f"Server-side downloads are disabled, so a task cannot be {action}d. "
                    "Start a device download instead."
                ),
            },
        )


@router.post("/download")
async def queue_download(req: DownloadRequest) -> Dict[str, Any]:
    """Queue an autonomous download task with duplicate protection.

    The web app no longer lets the server keep media. This route is retained for
    backwards compatibility and tests, but is disabled unless the operator
    explicitly opts into legacy server-side storage.
    """
    if DEVICE_DOWNLOADS and not ALLOW_LEGACY_SERVER_DOWNLOADS:
        raise HTTPException(
            status_code=410,
            detail={
                "code": "DEVICE_DOWNLOADS_ONLY",
                "message": (
                    "Server-side storage is disabled. Downloads are streamed directly "
                    "to the device. Use /api/device/prepare."
                ),
            },
        )

    if not req.episodes:
        raise HTTPException(status_code=400, detail="No episodes provided for download.")

    from movie_agent.content_identity import get_canonical_content_id
    content_id = get_canonical_content_id(req.title)
    lock = await task_runner.get_content_lock(content_id)

    async with lock:
        res = task_runner.queue_download(
            title=req.title,
            folder_name=req.folder_name,
            genre=req.genre,
            episode_items=req.episodes,
            poster=req.poster,
            backdrop=req.backdrop,
            year=req.year,
            synopsis=req.synopsis,
            detail_url=req.detail_url,
        )

    return {
        "success": True,
        "task_id": res.get("task_id", ""),
        "already_downloaded": res.get("already_downloaded", False),
        "already_active": res.get("already_active", False),
        "queued_count": res.get("queued_count", len(req.episodes)),
        "skipped_count": res.get("skipped_count", 0),
        "message": res.get("message", f"Download task '{req.title}' processed.")
    }


@router.post("/device/prepare")
async def device_prepare(req: DevicePrepareRequest) -> Dict[str, Any]:
    """Resolve one episode into a short-lived, validated device streaming ticket.

    No media is written to the server. The returned ticket can be streamed once
    (or repeatedly within its TTL) straight into the browser's download manager.
    """
    try:
        ticket = await device_broker.prepare_episode(
            title=req.title,
            year=req.year,
            is_series=req.is_series,
            episode=req.episode,
            episode_num=req.episode_num,
            episode_title=req.episode_title,
            variant=req.variant,
        )
    except DeviceDownloadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    return {"success": True, **ticket.public()}


@router.get("/device/stream/{ticket_id}")
async def device_stream(ticket_id: str, request: Request) -> Response:
    """Relay a prepared ticket to the browser. Bytes are never persisted.

    A Range header is parsed and bounded *before* any upstream connection is
    opened. Valid ranges are served as 206 with exact offsets even when the
    file host ignores Range (the stream is sliced while it is relayed).
    """
    from movie_agent.server.range_requests import (
        FinalizedRange,
        RangeConflict,
        finalize_partial,
        partial_headers,
        plan_range,
    )

    range_header = request.headers.get("range")
    try:
        ticket = await device_broker.get(ticket_id)

        if getattr(ticket, "normalize", False):
            # A stream-copy remux buffers the file in memory, so it has no
            # reliable random-access story. Do not advertise one.
            if range_header:
                raise HTTPException(
                    status_code=501,
                    detail={
                        "code": "RANGE_UNSUPPORTED",
                        "message": "Byte ranges are unavailable for this remuxed file.",
                    },
                    headers={"Accept-Ranges": "none", "Cache-Control": "no-store"},
                )
            # Remove embedded artwork tracks so players cannot freeze on a
            # still banner. The remux is piped in memory; nothing touches disk.
            cleaned = await normalize_device_media(ticket)
            filename = ticket.filename
            ascii_name = filename.encode("ascii", "ignore").decode() or "MovieLoad download"
            disposition = (
                f'attachment; filename="{ascii_name}"; '
                f"filename*=UTF-8''{quote(filename, safe='')}"
            )
            return Response(
                content=cleaned,
                media_type="video/x-matroska",
                headers={
                    "Content-Disposition": disposition,
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "no-store",
                    "Accept-Ranges": "none",
                    "Content-Encoding": "identity",
                },
            )

        async def close_slot() -> None:
            await device_broker.release_stream_slot()

        if ticket.kind == "hls":
            if range_header:
                raise HTTPException(
                    status_code=501,
                    detail={
                        "code": "RANGE_UNSUPPORTED",
                        "message": "Byte ranges are unavailable for HLS-to-MP4 conversion.",
                    },
                    headers={"Accept-Ranges": "none", "Cache-Control": "no-store"},
                )
            # Check before the response starts, so the browser gets a real error
            # instead of an empty stream it would have to guess about.
            if not shutil.which("ffmpeg"):
                raise DeviceDownloadError(
                    "FFMPEG_MISSING",
                    "This source streams as HLS and the server has no ffmpeg to convert it.",
                    status_code=501,
                )
            await device_broker.acquire_stream_slot()
            filename = ticket.filename
            ascii_name = filename.encode("ascii", "ignore").decode() or "MovieLoad download"
            headers = {
                "Content-Disposition": (
                    f'attachment; filename="{ascii_name}"; '
                    f"filename*=UTF-8''{quote(filename, safe='')}"
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
                "Accept-Ranges": "none",
                "Content-Encoding": "identity",
            }

            async def hls_relay():
                try:
                    async for chunk in device_broker.iter_hls(ticket):
                        yield chunk
                finally:
                    await close_slot()

            return StreamingResponse(
                hls_relay(), media_type="video/mp4", headers=headers
            )

        # --- Media tickets: validate the range before touching the upstream --
        plan = plan_range(range_header, ticket.size)
        if plan.status in ("unsatisfiable", "invalid"):
            headers = {
                "Accept-Ranges": "bytes" if ticket.size is not None else "none",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            }
            if plan.content_range:
                headers["Content-Range"] = plan.content_range
            is_416 = ticket.size is not None
            raise HTTPException(
                status_code=416 if is_416 else 400,
                detail={
                    "code": "RANGE_NOT_SATISFIABLE" if is_416 else "RANGE_INVALID",
                    "message": f"Invalid or unsatisfiable byte range ({plan.reason}).",
                },
                headers=headers,
            )

        upstream, headers, _kind = await device_broker.stream_media(
            ticket_id, plan.upstream_range
        )
        if upstream.status_code not in (200, 206):
            await upstream.aclose()
            await close_slot()
            raise HTTPException(
                status_code=502,
                detail={
                    "code": "UPSTREAM_ERROR",
                    "message": f"The file host returned HTTP {upstream.status_code}.",
                },
            )

        media_type = (
            upstream.headers.get("content-type") or ticket.content_type or "application/octet-stream"
        ).split(";")[0].strip()

        response_status = upstream.status_code
        skip, limit = 0, None
        if plan.is_partial:
            try:
                finalized = finalize_partial(
                    plan,
                    upstream.status_code,
                    upstream.headers.get("content-range"),
                    upstream.headers.get("content-length"),
                )
                skip, limit = finalized.skip, finalized.limit
                headers = partial_headers(
                    finalized, media_type, headers["Content-Disposition"]
                )
                response_status = 206
            except RangeConflict as conflict:
                await upstream.aclose()
                await close_slot()
                if plan.status != "ready":
                    raise DeviceDownloadError(
                        "RANGE_UNSUPPORTED",
                        "The source cannot provide reliable byte ranges for this file.",
                        status_code=501,
                    ) from conflict
                # The host answered with a range we cannot trust. Re-open as a
                # full stream and slice locally rather than invent offsets.
                upstream, headers, _kind = await device_broker.stream_media(ticket_id, None)
                if upstream.status_code not in (200, 206):
                    await upstream.aclose()
                    await close_slot()
                    raise HTTPException(
                        status_code=502,
                        detail={
                            "code": "UPSTREAM_ERROR",
                            "message": f"The file host returned HTTP {upstream.status_code}.",
                        },
                    )
                finalized = FinalizedRange(
                    content_range=plan.content_range or f"bytes {plan.start}-{plan.end}/{plan.total}",
                    content_length=plan.length or 0,
                    skip=plan.start or 0,
                    limit=plan.length,
                    total=plan.total,
                )
                skip, limit = finalized.skip, finalized.limit
                headers = partial_headers(
                    finalized, media_type, headers["Content-Disposition"]
                )
                response_status = 206

        async def media_relay():
            try:
                async for chunk in device_broker.iter_upstream(upstream, skip, limit):
                    yield chunk
            finally:
                await close_slot()

        return StreamingResponse(
            media_relay(),
            status_code=response_status,
            media_type=media_type,
            headers=headers,
        )
    except DeviceDownloadError as exc:
        headers = None
        if exc.code == "RANGE_UNSUPPORTED":
            headers = {"Accept-Ranges": "none", "Cache-Control": "no-store"}
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
            headers=headers,
        ) from exc
    except HTTPException:
        raise  # already a deliberate, honest client error
    except asyncio.CancelledError:
        raise  # client disconnected: finally blocks have released resources
    except Exception:
        # Log genuine server defects instead of silently turning them into a
        # generic catalog-style fallback. A real failure must stay visible.
        import logging

        logging.getLogger(__name__).exception(
            "Unexpected device stream failure for ticket %s", ticket_id
        )
        raise


@router.get("/device/zip")
async def device_zip(
    tickets: str = Query(..., description="Comma-separated ticket ids"),
    name: str = Query(default="MovieLoad Series"),
) -> Response:
    """Stream several prepared episodes as one ZIP archive (mobile-friendly)."""
    ticket_ids = [part.strip() for part in tickets.split(",") if part.strip()]
    if not ticket_ids:
        raise HTTPException(status_code=400, detail="No tickets provided.")
    if len(ticket_ids) > 60:
        raise HTTPException(status_code=400, detail="Too many episodes for one archive.")

    prepared = []
    try:
        for ticket_id in ticket_ids:
            ticket = await device_broker.get(ticket_id)
            if ticket.kind == "hls":
                raise DeviceDownloadError(
                    "HLS_ZIP_UNSUPPORTED",
                    "HLS streams cannot be bundled into a ZIP. Download them individually.",
                )
            prepared.append(ticket)
    except DeviceDownloadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    archive_name = f"{device_sanitize_filename(name)}.zip"
    ascii_name = archive_name.encode("ascii", "ignore").decode() or "MovieLoad Series.zip"
    headers = {
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(archive_name, safe='')}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    return StreamingResponse(
        device_stream_zip(prepared, archive_name),
        media_type="application/zip",
        headers=headers,
    )


@router.post("/device/release")
async def device_release(req: DeviceReleaseRequest) -> Dict[str, Any]:
    """Forget tickets the browser no longer needs."""
    for ticket_id in req.ticket_ids:
        await device_broker.release(ticket_id)
    return {"success": True, "released": len(req.ticket_ids)}


@router.get("/recommendations")
async def get_recommendations(limit: int = Query(default=10, ge=1, le=25)) -> Dict[str, Any]:
    """Return diverse, multi-signal cross-genre recommendations."""
    from movie_agent.catalogue_intelligence import (
        RECOMMENDED_CACHE,
        get_recommended_items,
    )

    now = time.time()
    # Fast path: return cached recommendations (stale-while-revalidate)
    if RECOMMENDED_CACHE.get("items"):
        top_recs = RECOMMENDED_CACHE["items"][:limit]
        return {
            "status": "ok",
            "method": "cached_diversity_ranked",
            "count": len(top_recs),
            "items": top_recs,
        }

    candidate_items: List[Dict[str, Any]] = []
    for cache_key, (ts, items) in CATALOG_CACHE.items():
        if items and not cache_key.endswith(":q"):
            candidate_items.extend(items)

    if len(candidate_items) < 10:
        from movie import fetch_catalog
        async def _quick_fetch(s_id: str):
            try:
                res = await asyncio.wait_for(fetch_catalog(s_id, max_items=6), timeout=3.5)
                g_name = SITE_GENRE_NAMES.get(int(s_id), "Movie")
                return [{**dict(it), "genre": g_name, "site": int(s_id)} for it in (res or [])]
            except Exception:
                return []

        site_tasks = [_quick_fetch(s) for s in ["1", "2", "3"]]
        results = await asyncio.gather(*site_tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, list):
                candidate_items.extend(r)

    top_recs = get_recommended_items(candidate_items, limit=limit)
    if top_recs:
        RECOMMENDED_CACHE["items"] = top_recs
        RECOMMENDED_CACHE["timestamp"] = now

    return {
        "status": "ok",
        "method": "cross_genre_diversity_ranked",
        "count": len(top_recs),
        "items": top_recs,
    }


@router.get("/trending")
async def get_trending(
    response: Response,
    limit: int = Query(default=10, ge=1, le=25)
) -> Dict[str, Any]:
    """Return evidence-driven, cross-genre trending catalogue items with zero-latency caching."""
    from movie_agent.catalogue_intelligence import (
        TRENDING_CACHE,
        get_trending_items,
        load_intelligence_store,
    )

    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    now = time.time()

    # Fast path: return cached trending items (stale-while-revalidate)
    if TRENDING_CACHE.get("items"):
        top_trending = TRENDING_CACHE["items"][:limit]
        return {
            "status": "ok",
            "method": "cached_evidence_trending",
            "count": len(top_trending),
            "items": top_trending,
        }

    candidate_items: List[Dict[str, Any]] = []
    for cache_key, (ts, items) in CATALOG_CACHE.items():
        if items and not cache_key.endswith(":q"):
            candidate_items.extend(items)

    # In-memory store fallback before falling back to network fetch
    if len(candidate_items) < 10:
        store = load_intelligence_store()
        if store:
            candidate_items.extend(list(store.values()))

    if len(candidate_items) < 10:
        from movie import fetch_catalog
        async def _quick_fetch(s_id: str):
            try:
                res = await asyncio.wait_for(fetch_catalog(s_id, max_items=6), timeout=2.5)
                g_name = SITE_GENRE_NAMES.get(int(s_id), "Movie")
                return [{**dict(it), "genre": g_name, "site": int(s_id)} for it in (res or [])]
            except Exception:
                return []

        site_tasks = [_quick_fetch(s) for s in ["1", "2", "3"]]
        results = await asyncio.gather(*site_tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, list):
                candidate_items.extend(r)

    top_trending = get_trending_items(candidate_items, limit=limit)
    if top_trending:
        TRENDING_CACHE["items"] = top_trending
        TRENDING_CACHE["timestamp"] = now

    return {
        "status": "ok",
        "method": "evidence_cross_genre_trending",
        "count": len(top_trending),
        "items": top_trending,
    }


@router.get("/newly-added")
async def get_newly_added(
    site: int = Query(default=0, ge=0, le=30),
    limit: int = Query(default=8, ge=1, le=20)
) -> Dict[str, Any]:
    """Return catalogue-specific newly added content ordered by actual arrival/update timestamp."""
    from movie_agent.catalogue_intelligence import get_newly_added_items
    from movie import fetch_catalog

    candidate_items: List[Dict[str, Any]] = []

    # Gather items for site or all sites
    if site != 0:
        site_prefix = f"{site}:"
        for cache_key, (_, cached_items) in CATALOG_CACHE.items():
            if cache_key.startswith(site_prefix) and not cache_key.endswith(":q") and cached_items:
                candidate_items.extend(cached_items)
        if not candidate_items:
            try:
                raw = await asyncio.wait_for(fetch_catalog(str(site), max_items=20), timeout=10.0)
                g_name = SITE_GENRE_NAMES.get(site, "Movie")
                for it in raw:
                    it_dict = dict(it)
                    it_dict["genre"] = g_name
                    it_dict["site"] = site
                    candidate_items.append(it_dict)
            except Exception as e:
                print(f"[Newly Added] Fetch notice for site {site}: {e}")
    else:
        for cache_key, (ts, items) in CATALOG_CACHE.items():
            if items and not cache_key.endswith(":q"):
                candidate_items.extend(items)

        if len(candidate_items) < 15:
            for s_id in ["1", "2", "3", "4", "6", "18"]:
                try:
                    res = await asyncio.wait_for(fetch_catalog(s_id, max_items=8), timeout=8.0)
                    g_name = SITE_GENRE_NAMES.get(int(s_id), "Movie")
                    for it in res:
                        it_dict = dict(it)
                        it_dict["genre"] = g_name
                        it_dict["site"] = int(s_id)
                        candidate_items.append(it_dict)
                except Exception:
                    pass

    enriched_items = get_newly_added_items(candidate_items or None, site=site, limit=limit)

    return {
        "site": site,
        "genre": SITE_GENRE_NAMES.get(site, "All"),
        "count": len(enriched_items),
        "items": enriched_items,
    }


@router.get("/tasks")
async def get_tasks() -> Dict[str, Any]:
    """Get active and past download tasks."""
    return {"tasks": task_runner.get_all_tasks()}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> Dict[str, Any]:
    """Cancel an ongoing download task."""
    ok = task_runner.cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Task not found or already finished.")
    return {"success": True, "message": f"Task {task_id} cancelled."}


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str) -> Dict[str, Any]:
    """Retry failed episodes for a given task."""
    _reject_legacy_restart("retry")
    ok = task_runner.retry_failed_episodes(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="No failed episodes to retry or task not found.")
    return {"success": True, "message": f"Retrying failed episodes for task {task_id}."}


@router.post("/tasks/{task_id}/pause")
async def pause_task(task_id: str) -> Dict[str, Any]:
    """Pause an active download task."""
    ok = task_runner.pause_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Task not found or not in a pausable state.")
    return {"success": True, "message": f"Task {task_id} paused."}


@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: str) -> Dict[str, Any]:
    """Resume a paused download task."""
    _reject_legacy_restart("resume")
    ok = task_runner.resume_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Task not found or not in a resumable state.")
    return {"success": True, "message": f"Task {task_id} resumed."}


@router.delete("/tasks/{task_id}")
async def dismiss_task(task_id: str) -> Dict[str, Any]:
    """Dismiss a download task from the Downloads list (keeps files on disk)."""
    ok = task_runner.dismiss_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Task not found or is currently active (cancel it first).")
    return {"success": True, "message": f"Task {task_id} dismissed."}


@router.post("/verification/click")
async def verification_click(req: VerificationClickRequest) -> Dict[str, Any]:
    """Forward a user click on an in-app captcha frame to Playwright."""
    success = await ws_manager.forward_user_click(req.session_id, req.x_pct, req.y_pct)
    return {"success": success}


@router.get("/library")
async def get_library(request: Request) -> Dict[str, Any]:
    """List completed media series and movies in the local downloads folder with state synchronization."""
    downloads_path = Path(DOWNLOADS_BASE)
    if not downloads_path.exists():
        return {"library": []}

    base_url = str(request.base_url).rstrip("/")
    library = []
    pending_posters: List[Dict[str, Any]] = []

    active_statuses = {"queued", "resolving", "downloading", "verifying"}
    active_tasks_by_folder: Dict[str, Any] = {}
    for t in task_runner.tasks.values():
        active_tasks_by_folder[t.folder] = t

    for folder in sorted(downloads_path.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not folder.is_dir():
            continue

        media_files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi")]
        subtitle_files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".vtt", ".srt")]
        meta_file = folder / ".series_metadata.json"
        meta_data = None
        if meta_file.exists():
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta_data = json.load(f)
            except Exception:
                meta_data = None

        active_task = active_tasks_by_folder.get(folder.name)

        # Skip folders that have no media files and no active download
        if not media_files and not (active_task and active_task.status in active_statuses):
            continue

        total_size = sum(f.stat().st_size for f in media_files)
        folder_seg = quote(folder.name, safe="")
        files_info = []
        for f in sorted(media_files, key=lambda x: x.name):
            file_seg = quote(f.name, safe="")
            # Find any subtitle files matching this episode name or general subtitles
            matched_subs = []
            f_stem = f.stem.lower()
            for sub in subtitle_files:
                sub_stem = sub.stem.lower()
                if sub_stem == f_stem or f_stem in sub_stem or len(subtitle_files) == 1:
                    matched_subs.append({
                        "name": sub.name,
                        "url": f"{base_url}/api/subtitles/{folder_seg}/{quote(sub.name, safe='')}",
                        "label": sub.stem
                    })
            files_info.append({
                "name": f.name,
                "size_mb": round(f.stat().st_size / (1024 * 1024), 1),
                "stream_url": f"{base_url}/api/stream/{folder_seg}/{file_seg}",
                "download_url": f"{base_url}/api/download-file/{folder_seg}/{file_seg}",
                "subtitles": matched_subs
            })

        # Synchronize status with real active task or persisted metadata
        status_val = "completed"
        is_active = False
        total_episodes = len(media_files)
        completed_episodes = len(media_files)
        progress = 100.0
        title = folder.name.replace("_", " ")

        if active_task and active_task.status in active_statuses:
            status_val = active_task.status
            is_active = True
            total_episodes = max(active_task.total_episodes, len(media_files))
            completed_episodes = len(media_files)
            progress = active_task.progress
            title = active_task.title or title
        elif meta_data:
            m_status = meta_data.get("status", "completed")
            meta_total = meta_data.get("total_episodes", len(media_files))
            if m_status in active_statuses:
                # Task is not in memory anymore (server reboot or finished without unsetting)
                status_val = "partial" if len(media_files) < meta_total else "completed"
            else:
                status_val = m_status

            total_episodes = max(meta_total, len(media_files))
            completed_episodes = len(media_files)
            progress = meta_data.get("progress", 100.0)
            if status_val == "completed":
                progress = 100.0
            title = meta_data.get("title", title)

        # Infer genre, year, content_type, and clean display title
        folder_str = folder.name
        year_match = re.search(r'\b(19\d\d|20\d\d)\b', folder_str + " " + title)
        year_val = year_match.group(1) if year_match else None

        # Clean title normalization
        clean_name = re.sub(r'__+', ' ', folder_str)
        clean_name = re.sub(r'[\._\-]+', ' ', clean_name)
        clean_name = re.sub(r'\b(Complete|Korean Drama|Download|Hollywood Movie|TheNkiri com|THENKIRI COM|NKIRI COM|Episode \d+|\bS\d+\b|Added)\b', '', clean_name, flags=re.IGNORECASE)
        if year_val:
            clean_name = clean_name.replace(year_val, '')
        clean_name = re.sub(r'\s+', ' ', clean_name).strip()
        if not clean_name or len(clean_name) <= 2:
            clean_name = title

        # Infer genre
        genre_val = meta_data.get("genre") if meta_data else None
        if not genre_val or genre_val.lower() == "all":
            lower_comb = (folder_str + " " + title).lower()
            if any(k in lower_comb for k in ["korean drama", "kdrama", "nkiri"]):
                genre_val = "KDRAMA"
            elif any(k in lower_comb for k in ["chinese drama", "cdrama", "dramakey"]):
                genre_val = "CDRAMA"
            elif any(k in lower_comb for k in ["anime", "anizone"]):
                genre_val = "Anime"
            elif any(k in lower_comb for k in ["bollywood", "mkvmoviespoint", "hindi"]):
                genre_val = "Bollywood"
            elif any(k in lower_comb for k in ["nollywood", "9jarocks", "naija"]):
                genre_val = "Nollywood"
            elif any(k in lower_comb for k in ["cartoon", "animation", "bunny"]):
                genre_val = "Cartoon"
            elif any(k in lower_comb for k in ["hollywood", "western", "ratedwap"]):
                genre_val = "Hollywood"
            else:
                genre_val = "Feature Movie" if len(media_files) <= 1 else "Series"

        # Infer content_type
        is_series = total_episodes > 1 or len(media_files) > 1 or bool(re.search(r'\b(s\d+|ep\d+|season|episode)\b', folder_str, re.IGNORECASE))
        content_type = "series" if is_series else "movie"

        # Extract or dynamically resolve poster artwork
        poster_val = meta_data.get("poster") if meta_data else None
        backdrop_val = meta_data.get("backdrop") if meta_data else None
        if not poster_val and active_task:
            poster_val = getattr(active_task, "poster", None)
            backdrop_val = getattr(active_task, "backdrop", None)

        if not poster_val:
            norm_k = f"{clean_name.lower()}:{genre_val.lower() if genre_val else ''}"
            poster_val = POSTER_CACHE.get(norm_k)

        # Extract or dynamically resolve synopsis
        from movie_agent.content_overview import is_valid_plot_summary, OVERVIEW_CACHE, CLASSIC_ANIMATION_PLOTS
        synopsis_val = meta_data.get("synopsis") if meta_data else None
        if not is_valid_plot_summary(synopsis_val):
            norm_k = f"library:{content_type}:{clean_name.lower()}:{year_val or ''}"
            cached_syn = OVERVIEW_CACHE.get(norm_k)
            if not cached_syn:
                cached_syn = CLASSIC_ANIMATION_PLOTS.get(clean_name.lower())
            synopsis_val = cached_syn or "Plot summary unavailable at the moment."

        # Retroactively enrich metadata file on disk if artwork or synopsis was resolved
        if meta_file.exists() and meta_data:
            updated = False
            if poster_val and not meta_data.get("poster"):
                meta_data["poster"] = poster_val
                if backdrop_val:
                    meta_data["backdrop"] = backdrop_val
                updated = True
            if synopsis_val and synopsis_val != "Plot summary unavailable at the moment." and not meta_data.get("synopsis"):
                meta_data["synopsis"] = synopsis_val
                updated = True
            if updated:
                try:
                    with open(meta_file, "w", encoding="utf-8") as mf:
                        json.dump(meta_data, mf, indent=2)
                except Exception:
                    pass

        entry = {
            "folder": folder.name,
            "title": title,
            "clean_title": clean_name,
            "year": year_val,
            "genre": genre_val,
            "content_type": content_type,
            "poster": poster_val,
            "backdrop": backdrop_val,
            "synopsis": synopsis_val or "Plot summary unavailable at the moment.",
            "file_count": len(media_files),
            "total_size_mb": round(total_size / (1024 * 1024), 1),
            "files": files_info,
            "created_at": folder.stat().st_mtime,
            "status": status_val,
            "is_active_download": is_active,
            "total_episodes": total_episodes,
            "completed_episodes": completed_episodes,
            "progress": round(progress, 1),
            "episodes": meta_data.get("episodes", []) if meta_data else [],
            "detail_url": (meta_data.get("detail_url") or meta_data.get("source_url")) if meta_data else None,
            "source_url": (meta_data.get("source_url") or meta_data.get("detail_url")) if meta_data else None,
            "zip_download_url": (
                f"{base_url}/api/library/{quote(folder.name, safe='')}/zip" if len(media_files) > 1 else None
            ),
        }
        library.append(entry)

        # Poster lookups hit slow external metadata APIs; defer them so they run
        # concurrently after every on-disk folder has been read.
        if not poster_val and clean_name:
            pending_posters.append({
                "entry": entry,
                "name": clean_name,
                "genre": genre_val or "",
                "meta_file": meta_file,
                "meta_data": meta_data,
            })

    # Resolve missing artwork concurrently with a hard overall budget. Previously
    # this ran serially (2s per folder), which made /api/library take ~37s and
    # left the Library screen stuck on its loading state.
    if pending_posters:
        sem = asyncio.Semaphore(8)

        async def _resolve_one(pending: Dict[str, Any]) -> None:
            async with sem:
                # Build shared clients OUTSIDE the 1.5s timeout: cancelling a
                # client build mid-flight left the global unset, so every other
                # worker tried (and paid ~3.7s) to create its own client.
                await _get_poster_client()
                if "anime" in (pending["genre"] or "").lower():
                    try:
                        from movie_agent.anime_providers.anilist_provider import _get_anilist_client
                        await _get_anilist_client()
                    except Exception:
                        pass
                try:
                    poster = await asyncio.wait_for(
                        resolve_poster_for_title(pending["name"], pending["genre"]),
                        timeout=1.5,
                    )
                except Exception:
                    poster = None
            if not poster:
                return
            entry = pending["entry"]
            entry["poster"] = poster
            if not entry.get("backdrop"):
                entry["backdrop"] = poster
            meta_data = pending["meta_data"]
            meta_file = pending["meta_file"]
            if meta_file.exists() and meta_data is not None and not meta_data.get("poster"):
                meta_data["poster"] = poster
                if not meta_data.get("backdrop") and entry.get("backdrop"):
                    meta_data["backdrop"] = entry["backdrop"]
                try:
                    with open(meta_file, "w", encoding="utf-8") as mf:
                        json.dump(meta_data, mf, indent=2)
                except Exception:
                    pass

        await asyncio.gather(*(_resolve_one(p) for p in pending_posters), return_exceptions=True)

    return {"library": library}


@router.get("/library/{folder}/zip")
async def download_series_zip(folder: str) -> StreamingResponse:
    """
    Stream an entire series as a single uncompressed ZIP archive (ZIP_STORED).
    Allows mobile and desktop users to save all episodes with 1 click directly
    into their device's Downloads directory without memory overhead.
    """
    clean_folder = re.sub(r'[^a-zA-Z0-9_\-]', '', folder)
    folder_path = Path(DOWNLOADS_BASE) / clean_folder
    if not folder_path.exists() or not folder_path.is_dir():
        raise HTTPException(status_code=404, detail="Library folder not found.")

    media_files = sorted(
        [f for f in folder_path.iterdir() if f.is_file() and f.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi")],
        key=lambda x: x.name
    )
    if not media_files:
        raise HTTPException(status_code=404, detail="No media files found in this series folder.")

    # Determine a clean archive name
    meta_file = folder_path / ".series_metadata.json"
    clean_name = clean_folder.replace("_", " ").strip()
    if meta_file.exists():
        try:
            with open(meta_file, "r", encoding="utf-8") as mf:
                mdata = json.load(mf)
                clean_name = mdata.get("title") or clean_name
        except Exception:
            pass

    safe_archive_name = re.sub(r'[^a-zA-Z0-9_\-\.\s]', '', clean_name).strip() or "Series"
    archive_filename = f"{safe_archive_name} - Complete Series.zip"

    def zip_stream_generator():
        import struct, zlib
        cd_entries = []
        offset = 0

        for fpath in media_files:
            arcname = fpath.name
            name_bytes = arcname.encode('utf-8')
            file_size = fpath.stat().st_size

            # Local File Header with data descriptor (flag 0x808 = bit 3 + bit 11 UTF-8)
            local_hdr = struct.pack('<4sHHHHHIIIHH',
                b'PK\x03\x04',
                20, 0x808, 0, 0, 0,
                0, 0, 0, len(name_bytes), 0
            ) + name_bytes

            offset_here = offset
            yield local_hdr
            offset += len(local_hdr)

            crc = 0
            with open(fpath, 'rb') as f:
                while chunk := f.read(1024 * 1024):
                    crc = zlib.crc32(chunk, crc)
                    yield chunk
                    offset += len(chunk)

            # Data descriptor: PK\x07\x08 + crc + comp_size + uncomp_size
            dd = struct.pack('<4sIII', b'PK\x07\x08', crc, file_size, file_size)
            yield dd
            offset += len(dd)

            cd_entries.append((arcname, crc, file_size, offset_here))

        # Central Directory Record
        cd_start = offset
        cd_size = 0
        for arcname, crc, size, off in cd_entries:
            name_bytes = arcname.encode('utf-8')
            cd_entry = struct.pack('<4sHHHHHHIIIHHHHHII',
                b'PK\x01\x02',
                20, 20, 0x808, 0, 0, 0,
                crc, size, size, len(name_bytes), 0, 0, 0, 0, 0, off
            ) + name_bytes
            cd_size += len(cd_entry)
            yield cd_entry

        # End of Central Directory Record
        eocd = struct.pack('<4sHHHHIIH',
            b'PK\x05\x06',
            0, 0, len(cd_entries), len(cd_entries), cd_size, cd_start, 0
        )
        yield eocd

    return StreamingResponse(
        zip_stream_generator(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{archive_filename}"',
            "Cache-Control": "no-cache",
        }
    )


@router.delete("/library/{folder}")
async def delete_library_item(folder: str) -> Dict[str, Any]:
    """Delete a downloaded drama/movie from disk."""
    # Prevent directory traversal
    clean_folder = re.sub(r'[^a-zA-Z0-9_\-]', '', folder)
    target = Path(DOWNLOADS_BASE) / clean_folder
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Library item not found.")

    import shutil
    shutil.rmtree(target)

    # Immediately clean up any cached or in-memory tasks for this folder/title
    task_runner.remove_or_reset_task_for_folder(clean_folder)

    # Broadcast updates to all connected clients
    await ws_manager.broadcast({
        "type": "library_update",
        "folder": clean_folder,
        "action": "deleted",
        "status": "not_downloaded"
    })

    return {"success": True, "message": f"Deleted {clean_folder}"}


@router.get("/download-file/{folder}/{filename}")
async def download_file_direct(folder: str, filename: str) -> FileResponse:
    """
    Direct file download attachment endpoint.
    Mobile/Desktop browser triggers standard 'Save As' into user's downloads folder.
    """
    clean_folder = re.sub(r'[^a-zA-Z0-9_\-]', '', folder)
    clean_filename = Path(filename).name
    file_path = Path(DOWNLOADS_BASE) / clean_folder / clean_filename

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")

    return FileResponse(
        path=str(file_path),
        filename=clean_filename,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{clean_filename}"'}
    )


@router.get("/subtitles/{folder}/{filename}")
async def get_subtitle_file(folder: str, filename: str) -> Response:
    """
    Subtitle streaming endpoint.
    Returns WebVTT format (converting .srt timestamps to WebVTT on-the-fly if needed).
    """
    clean_folder = re.sub(r'[^a-zA-Z0-9_\-]', '', folder)
    clean_filename = Path(filename).name
    file_path = Path(DOWNLOADS_BASE) / clean_folder / clean_filename

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Subtitle file not found.")

    raw_bytes = file_path.read_bytes()
    # Decode with common encodings
    text = ""
    for encoding in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except Exception:
            continue

    if not text:
        text = raw_bytes.decode("utf-8", errors="replace")

    # If it's SRT, convert timestamps to WebVTT format
    if clean_filename.lower().endswith(".srt"):
        # Replace SRT comma in milliseconds with period: 00:01:23,456 --> 00:01:23.456
        vtt_body = re.sub(r'(\d{2}:\d{2}:\d{2}),(\d{3})', r'\1.\2', text)
        vtt_content = f"WEBVTT\n\n{vtt_body}"
    elif not text.strip().startswith("WEBVTT"):
        vtt_content = f"WEBVTT\n\n{text}"
    else:
        vtt_content = text

    return Response(
        content=vtt_content,
        media_type="text/vtt; charset=utf-8",
        headers={"Access-Control-Allow-Origin": "*"}
    )


@router.get("/stream/{folder}/{filename}")
async def stream_media(folder: str, filename: str, request: Request) -> Response:
    """
    Video streaming endpoint with HTTP 206 Partial Content (byte-range) support.
    Enables instant seeking/scrubbing in mobile/desktop HTML5 video players.
    """
    clean_folder = re.sub(r'[^a-zA-Z0-9_\-]', '', folder)
    clean_filename = Path(filename).name
    file_path = Path(DOWNLOADS_BASE) / clean_folder / clean_filename

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Media file not found.")

    file_size = file_path.stat().st_size
    range_header = request.headers.get("Range")

    content_type = "video/mp4"
    if clean_filename.lower().endswith(".mkv"):
        content_type = "video/x-matroska"
    elif clean_filename.lower().endswith(".webm"):
        content_type = "video/webm"

    if not range_header:
        # Full file stream
        def file_iterator():
            with open(file_path, "rb") as f:
                while chunk := f.read(1024 * 1024):
                    yield chunk

        return StreamingResponse(
            file_iterator(),
            media_type=content_type,
            headers={
                "Content-Length": str(file_size),
                "Accept-Ranges": "bytes"
            }
        )

    # Range header present, e.g. 'bytes=0-1024000'
    m = re.match(r'bytes=(\d+)-(\d*)', range_header)
    if not m:
        raise HTTPException(status_code=416, detail="Invalid Range Header")

    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else file_size - 1

    if start >= file_size:
        raise HTTPException(status_code=416, detail="Requested range not satisfiable")

    end = min(end, file_size - 1)
    chunk_size = end - start + 1

    def ranged_iterator():
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = chunk_size
            while remaining > 0:
                read_bytes = min(remaining, 1024 * 512)
                data = f.read(read_bytes)
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        ranged_iterator(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=content_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(chunk_size),
            "Accept-Ranges": "bytes",
        }
    )


@router.get("/poster")
async def get_poster(
    title: str = Query(..., description="Movie or series title"),
    genre: Optional[str] = Query(default=None, description="Optional genre hint"),
) -> Dict[str, Any]:
    """Resolve poster image artwork URL dynamically."""
    poster = await resolve_poster_for_title(title, genre or "")
    return {
        "title": title,
        "genre": genre,
        "poster": poster,
    }


IMAGE_PROXY_CACHE_TTL = 7 * 24 * 3600
IMAGE_PROXY_MAX_BYTES = 8 * 1024 * 1024


def _is_blocked_image_host(host: str) -> bool:
    """Reject non-public addresses so the proxy cannot be used as an SSRF relay."""
    import ipaddress
    import socket

    host = (host or "").strip("[]").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return True  # Unresolvable hosts are not useful image sources either.
    if not infos:
        return True
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except Exception:
            return True
        if (addr.is_private or addr.is_loopback or addr.is_link_local or
                addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return True
    return False


def _image_content_type(ct: str, body: bytes) -> Optional[str]:
    """Only serve real images (some hosts label WebP/JPEG as octet-stream)."""
    ct = ct.split(";", 1)[0].strip().lower()
    if ct.startswith("image/"):
        return ct
    if (body[:3] == b"\xff\xd8\xff" or body[:8] == b"\x89PNG\r\n\x1a\n" or
            body[:6] in (b"GIF87a", b"GIF89a") or
            (len(body) >= 12 and body[:4] == b"RIFF" and body[8:12] == b"WEBP") or
            (len(body) >= 8 and body[4:8] == b"ftyp")):
        return "image/jpeg" if body[:3] == b"\xff\xd8\xff" else "application/octet-stream"
    return None


_IMAGE_CLIENT: Any = None
_IMAGE_CLIENT_LOCK = asyncio.Lock()


async def _get_image_client():
    global _IMAGE_CLIENT
    if _IMAGE_CLIENT is not None:
        return _IMAGE_CLIENT
    async with _IMAGE_CLIENT_LOCK:
        if _IMAGE_CLIENT is None:
            import httpx
            _IMAGE_CLIENT = await asyncio.to_thread(
                httpx.AsyncClient, timeout=8.0, follow_redirects=False
            )
    return _IMAGE_CLIENT


@router.get("/image-proxy")
async def image_proxy(url: str = Query(..., description="Remote image URL to proxy")) -> Response:
    """Proxy a remote image with the right Referer, cached on disk.

    The browser cannot fetch most catalogue posters directly (hotlink protection /
    very slow origins). Routing every poster through this endpoint lets the server
    supply a Referer, cache successful images for a week and refuse non-image or
    internal-network targets.
    """
    import hashlib
    import tempfile
    from urllib.parse import urljoin, urlparse

    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid image URL scheme")

    parsed = urlparse(url)
    if _is_blocked_image_host(parsed.hostname or ""):
        raise HTTPException(status_code=400, detail="Image host is not allowed")

    cache_dir = Path(tempfile.gettempdir()) / "movieload-image-proxy"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        cache_dir = None
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    body_path = cache_dir / f"{digest}.bin" if cache_dir else None
    meta_path = cache_dir / f"{digest}.meta" if cache_dir else None

    if body_path and body_path.exists() and meta_path and meta_path.exists():
        try:
            if time.time() - body_path.stat().st_mtime < IMAGE_PROXY_CACHE_TTL:
                return Response(
                    content=body_path.read_bytes(),
                    media_type=meta_path.read_text(encoding="utf-8").strip(),
                    headers={
                        "Cache-Control": f"public, max-age={IMAGE_PROXY_CACHE_TTL}, immutable",
                        "Access-Control-Allow-Origin": "*",
                        "X-Image-Proxy-Cache": "HIT",
                    },
                )
        except Exception:
            pass

    referer = f"{parsed.scheme}://{parsed.netloc}/"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }

    # Manual redirect chain so each hop can be validated (follow_redirects=True
    # could otherwise be bounced into an internal address).
    current = url
    try:
        client = await _get_image_client()
        for _ in range(5):
            resp = await client.get(current, headers=headers)
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                next_parsed = urlparse(current)
                if next_parsed.scheme not in ("http", "https") or _is_blocked_image_host(next_parsed.hostname or ""):
                    raise HTTPException(status_code=400, detail="Image redirect host is not allowed")
                continue
            if resp.status_code != 200:
                break
            body = resp.content
            if not body or len(body) > IMAGE_PROXY_MAX_BYTES:
                break
            ct = _image_content_type(resp.headers.get("content-type", ""), body)
            if not ct:
                break
            if body_path and meta_path:
                try:
                    tmp_body = body_path.with_suffix(".tmp")
                    tmp_body.write_bytes(body)
                    meta_path.write_text(ct, encoding="utf-8")
                    os.replace(tmp_body, body_path)
                except Exception:
                    pass
            return Response(
                content=body,
                media_type=ct,
                headers={
                    "Cache-Control": f"public, max-age={IMAGE_PROXY_CACHE_TTL}, immutable",
                    "Access-Control-Allow-Origin": "*",
                    "X-Image-Proxy-Cache": "MISS",
                },
            )
    except HTTPException:
        raise
    except Exception as e:
        print(f"[Image Proxy] Failed to proxy {url[:60]}: {e}")

    raise HTTPException(status_code=404, detail="Image could not be retrieved")

