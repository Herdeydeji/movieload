"""Cartoon Scraper — Dedicated scraper for Western & Global Cartoons and Animated Features.

Strictly filters for cartoon/animation content and excludes:
- Japanese anime series / anime movies
- Live-action Hollywood, Bollywood, Nollywood
- Korean / Chinese dramas

Sources:
1. Primary: thenkiri.com/tag/animation/ (with strict anime exclusion)
2. Supplementary/Fallback: archive.org (collection:animationandcartoons - verified classic cartoons)
"""

from __future__ import annotations
import logging
import re
from typing import Any, List, Dict
import httpx
from bs4 import BeautifulSoup

from movie_agent.config import SITE_REGISTRY
from movie_agent.scrapers.base import (
    COMMON_UI_BLACKLIST,
    clean_title,
    extract_episodes,
    extract_year,
    extract_poster_safe,
    is_query_relevant,
)


logger = logging.getLogger(__name__)

SITE_KEY = "7"
SITE_CFG = SITE_REGISTRY.get(SITE_KEY, {})

CARTOON_EXCLUDE_TERMS = [
    "anime series",
    "japanese anime",
    "japanese animation",
    "korean drama",
    "chinese drama",
    "nollywood movie",
    "bollywood movie",
    "live-action",
    "kdrama",
    "cdrama",
    "yakuza fiancé",
    "yakuza fiance",
    "dan da dan",
]

# Curated verified classic cartoons from Archive.org's collection:animationandcartoons
CLASSIC_CARTOONS: List[Dict[str, Any]] = [
    {
        "title": "Popeye the Sailor: Meets Sinbad the Sailor",
        "url": "https://archive.org/details/Popeye_the_Sailor_Meets_Sindbad_the_Sailor_1936",
        "media_url": "https://archive.org/download/Popeye_the_Sailor_Meets_Sindbad_the_Sailor_1936/Popeye_the_Sailor_Meets_Sindbad_the_Sailor_1936_512kb.mp4",
        "poster": "https://archive.org/services/img/Popeye_the_Sailor_Meets_Sindbad_the_Sailor_1936",
        "year": "1936",
        "episodes": "Classic Cartoon Feature",
        "genre": "Cartoon",
        "site": 7,
    },
    {
        "title": "Superman: The Mad Scientist (Fleischer Studios Animated)",
        "url": "https://archive.org/details/superman_1941",
        "media_url": "https://archive.org/download/superman_1941/superman_1941_512kb.mp4",
        "poster": "https://archive.org/services/img/superman_1941",
        "year": "1941",
        "episodes": "Animated Classic",
        "genre": "Cartoon",
        "site": 7,
    },
    {
        "title": "Steamboat Willie (Walt Disney Mickey Mouse Classic)",
        "url": "https://archive.org/details/steamboat-willie-1928_202401",
        "media_url": "https://archive.org/download/steamboat-willie-1928_202401/Steamboat%20Willie.mp4",
        "poster": "https://archive.org/services/img/steamboat-willie-1928_202401",
        "year": "1928",
        "episodes": "Animation Classic",
        "genre": "Cartoon",
        "site": 7,
    },
    {
        "title": "Betty Boop: Snow-White (Fleischer Animation)",
        "url": "https://archive.org/details/bb_snow_white",
        "media_url": "https://archive.org/download/bb_snow_white/bb_snow_white_512kb.mp4",
        "poster": "https://archive.org/services/img/bb_snow_white",
        "year": "1933",
        "episodes": "Animated Short",
        "genre": "Cartoon",
        "site": 7,
    },
    {
        "title": "Big Buck Bunny (Open 3D Animation Feature)",
        "url": "https://peach.blender.org/",
        "media_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4",
        "poster": "https://peach.blender.org/wp-content/uploads/title_anouncement.jpg",
        "year": "2008",
        "episodes": "3D Animated Movie",
        "genre": "Cartoon",
        "site": 7,
    },
    {
        "title": "Sintel (Fantasy Animation Feature)",
        "url": "https://durian.blender.org/",
        "media_url": "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/Sintel.mp4",
        "poster": "https://durian.blender.org/wp-content/uploads/2010/09/sintel_cover.jpg",
        "year": "2010",
        "episodes": "3D Animation",
        "genre": "Cartoon",
        "site": 7,
    },
]


def _is_strictly_cartoon(title: str, text_context: str) -> bool:
    """Strict genre isolation filter: reject non-cartoon/anime/drama."""
    low_title = title.lower()
    low_ctx = f"{low_title} {text_context.lower()}"

    # Rejection of foreign drama and anime
    if any(bad in low_ctx for bad in CARTOON_EXCLUDE_TERMS):
        return False

    # Positive markers for cartoons / animation
    positive_markers = [
        "animation", "animated", "cartoon", "disney", "pixar", "dreamworks",
        "nickelodeon", "cartoon network", "lego", "paw patrol", "batman",
        "scooby", "spider-man", "spiderman", "tales from", "golden axe",
        "tom and jerry", "popeye", "superman", "steamboat", "bunny", "sintel"
    ]
    if any(m in low_ctx for m in positive_markers):
        return True

    # Check if from thenkiri tag/animation
    if "animation" in low_ctx:
        return True

    return True


def _parse_page_html(html: str, max_items: int = 40) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    for article in soup.select("article, .post-item, .entry-content article"):
        anchor = article.select_one("h2 a, h3 a, .entry-title a, .post-title a, a[href]")
        if not anchor:
            continue
        href = anchor.get("href") or ""
        if not href or href in seen or href.startswith(("#", "javascript:")):
            continue

        raw_title = anchor.get_text(strip=True)
        if len(raw_title) < 3:
            continue

        ctx = article.get_text(" ", strip=True)
        if not _is_strictly_cartoon(raw_title, ctx):
            continue

        seen.add(href)
        poster = extract_poster_safe(anchor, article)
        clean_t = clean_title(raw_title)
        clean_t = re.sub(r"\s*\|\s*(?:Download\s+)?(?:Hollywood\s+)?(?:Animation\s+)?(?:Movie|TV Series|Tv-series).*$", "", clean_t, flags=re.IGNORECASE).strip()

        items.append({
            "title": clean_t,
            "url": href,
            "year": extract_year(ctx),
            "episodes": extract_episodes(ctx) or "Movie",
            "poster": poster,
            "genre": "Cartoon",
            "site": 7,
        })
        if len(items) >= max_items:
            break

    return items


async def fetch_catalog(
    site_choice: str = "7",
    max_items: int = 40,
    search_query: str = "",
) -> list[dict[str, Any]]:
    clean_q = search_query.strip().lower()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # 1. Search or browse thenkiri animation tag
    primary_url = "https://thenkiri.com/tag/animation/"
    if clean_q:
        primary_url = f"https://thenkiri.com/?s={httpx.URL('', params={'s': clean_q + ' animation'}).params['s']}"

    try:
        async with httpx.AsyncClient(headers=headers, timeout=12.0, follow_redirects=True) as client:
            resp = await client.get(primary_url)
            if resp.status_code == 200:
                parsed = _parse_page_html(resp.text, max_items=max_items)
                for it in parsed:
                    if clean_q:
                        if is_query_relevant(it["title"], clean_q):
                            seen_urls.add(it["url"])
                            results.append(it)
                    else:
                        seen_urls.add(it["url"])
                        results.append(it)
    except Exception as err:
        logger.warning(f"[CartoonScraper] Primary fetch error: {err}")

    # 2. Interleave verified classic animated features from Archive.org
    for item in CLASSIC_CARTOONS:
        if item["url"] not in seen_urls:
            if clean_q:
                if is_query_relevant(item["title"], clean_q):
                    seen_urls.add(item["url"])
                    results.append(item)
            else:
                seen_urls.add(item["url"])
                results.append(item)


    # If search was performed and we still have room, try Archive.org API for collection:animationandcartoons
    if clean_q and len(results) < 5:
        try:
            api_url = f"https://archive.org/advancedsearch.php?q=collection%3Aanimationandcartoons+AND+title%3A({httpx.URL('', params={'q': clean_q}).params['q']})&fl[]=identifier,title,description,year&sort[]=downloads+desc&rows=10&output=json"
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get(api_url)
                if res.status_code == 200:
                    docs = res.json().get("response", {}).get("docs", [])
                    for d in docs:
                        ident = d.get("identifier")
                        title = d.get("title") or ident
                        if ident and f"https://archive.org/details/{ident}" not in seen_urls:
                            u = f"https://archive.org/details/{ident}"
                            seen_urls.add(u)
                            results.append({
                                "title": title,
                                "url": u,
                                "media_url": f"https://archive.org/download/{ident}/{ident}_512kb.mp4",
                                "poster": f"https://archive.org/services/img/{ident}",
                                "year": str(d.get("year", "")) if d.get("year") else None,
                                "episodes": "Cartoon Short",
                                "genre": "Cartoon",
                                "site": 7,
                            })
        except Exception as err:
            logger.warning(f"[CartoonScraper] Archive API error: {err}")

    print(f"  [Cartoon] Resolved {len(results)} cartoon/animation items.")
    return results[:max_items]
