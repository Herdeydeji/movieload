"""Goojara scraper – fallback source for movies and series.

Primary domain: https://www.goojara.to
Fallback domain: https://ww1.goojara.to
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from movie_agent.scrapers.base import (
    COMMON_UI_BLACKLIST,
    clean_title,
    extract_episodes,
    extract_year,
    fetch_html_with_fallback,
    extract_poster_safe,
    is_nav_or_menu_title,
    is_query_relevant,
)

UI_BLACKLIST = COMMON_UI_BLACKLIST + [
    "dmca",
    "contact",
    "privacy policy",
    "terms of service",
    "how to watch",
    "trending",
    "popular",
    "genres",
    "years",
    "forum",
    "requests",
    "series",
    "movies",
    "watch movies",
    "watch series",
    "supernova",
    "browse",
    "prev",
    "next",
    "« prev",
    "next »",
]

GOOJARA_PRIMARY = "https://www.goojara.to"
GOOJARA_FALLBACKS = ["https://ww1.goojara.to", "https://goojara.ch"]


def _parse_page_html(html: str, max_items: int = 40, page: int = 1) -> list[dict[str, Any]]:
    """Parse Goojara search or catalog HTML into standard MovieLoad items."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Selector patterns matching Goojara movie cards and search result rows
    card_selectors = [
        ".dflex a",
        ".crow a",
        ".citem a",
        ".post a",
        ".film-list a",
        ".movie-item a",
        "a[href*='/watch-']",
        "a[href*='/m']",
        "a[href*='/s']",
        ".thumbnail a",
        "article a",
    ]

    for anchor in soup.select(", ".join(card_selectors)):
        # On pages > 1, skip repeating featured header strip (#ftr)
        if page > 1 and anchor.find_parent(id="ftr"):
            continue

        href = anchor.attrs.get("href")
        if not href or href in seen:
            continue

        # Resolve relative URLs
        if href.startswith("/"):
            href = urllib.parse.urljoin(GOOJARA_PRIMARY, href)
        elif not href.startswith("http"):
            continue

        # Filter out static/navigation links and pagination controls
        lower_href = href.lower()
        if any(bad in lower_href for bad in ("/genre/", "/year/", "/country/", "javascript:", "#", "/contact", "/dmca", "supernova.to", "/sn/")):
            continue
        if lower_href.rstrip("/").endswith(("/watch-series", "/watch-movies", "/watch-movies-recent", "/watch-movies-year", "/watch-movies-az")):
            continue
        if "?p=" in lower_href or "&p=" in lower_href or anchor.find_parent(id="pgs") or anchor.find_parent(class_="pages"):
            continue

        # Extract title from title element, alt text, or anchor text
        title_el = anchor.select_one(".title, .name, h2, h3, h4, span.data, .film-name")
        text = (title_el.get_text() if title_el else "").strip()
        img = anchor.select_one("img")

        if not text and img and img.get("alt"):
            text = img.get("alt", "").strip()

        if not text:
            text = (anchor.get_text() or "").strip()

        # Clean noise
        if len(text) < 2 or is_nav_or_menu_title(text):
            continue

        lower_t = text.lower()
        if any(bad in lower_t for bad in UI_BLACKLIST):
            continue

        seen.add(href)

        # Extract poster artwork - prioritize lazy data-src and reject placeholder noimg
        poster = extract_poster_safe(anchor)
        if not poster and img:
            for attr in ("data-src", "data-original", "data-lazy-src", "data-cover", "src"):
                c = img.get(attr)
                if c and isinstance(c, str):
                    c = c.strip()
                    if c.startswith("//"):
                        c = "https:" + c
                    elif c.startswith("/"):
                        c = urllib.parse.urljoin(GOOJARA_PRIMARY, c)
                    if not any(bad in c.lower() for bad in ("noimg", "no-image", "placeholder", "blank.gif")):
                        poster = c
                        break
        if poster and any(bad in poster.lower() for bad in ("noimg", "no-image", "placeholder")):
            poster = None
        if poster and poster.startswith("/"):
            poster = urllib.parse.urljoin(GOOJARA_PRIMARY, poster)

        ctx = f"{text} {anchor.parent.get_text(' ') if anchor.parent else ''}"
        year = extract_year(ctx)
        
        season_match = re.search(r'\b(Season\s*\d+|S\d+E\d+|Episode\s*\d+)\b', ctx, re.IGNORECASE)
        if season_match:
            episodes_str = season_match.group(1)
        elif "/watch-series-" in lower_href or "/s" in lower_href:
            episodes_str = "Series"
        else:
            episodes_val = extract_episodes(ctx)
            episodes_str = episodes_val if episodes_val != "Complete" else "Feature Movie"

        clean_t = clean_title(text)
        clean_t = re.sub(r'\s*[\(\[]\s*(?:19|20)\d\d\s*[\)\]]', '', clean_t).strip()

        items.append({
            "title": clean_t,
            "url": href,
            "year": year,
            "episodes": episodes_str,
            "poster": poster,
            "source": "Goojara",
        })

        if len(items) >= max_items:
            break

    return items[:max_items]


async def fetch_catalog(
    site_choice: str = "19",
    max_items: int = 40,
    search_query: str = "",
    page: int = 1,
) -> list[dict[str, Any]]:
    """Fetch Goojara movie/series catalog or execute search."""
    import httpx

    query_encoded = urllib.parse.quote(search_query.strip())
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.google.com/",
    }

    urls_to_try = []
    if search_query:
        p_param = f"&p={page}" if page > 1 else ""
        urls_to_try = [
            f"{GOOJARA_PRIMARY}/watch-search?q={query_encoded}{p_param}",
            f"{GOOJARA_FALLBACKS[0]}/watch-search?q={query_encoded}{p_param}",
            f"{GOOJARA_PRIMARY}/?s={query_encoded}",
        ]
    else:
        p_param = f"?p={page}" if page > 1 else ""
        urls_to_try = [
            f"{GOOJARA_PRIMARY}/watch-movies{p_param}",
            f"{GOOJARA_FALLBACKS[0]}/watch-movies{p_param}",
            f"{GOOJARA_PRIMARY}/{p_param}",
        ]

    # 1. Try fast HTTP request first
    for target_url in urls_to_try:
        try:
            async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=12.0) as client:
                resp = await client.get(target_url)
                if resp.status_code == 200 and len(resp.text) > 1000:
                    parsed = _parse_page_html(resp.text, max_items=max_items, page=page)
                    if parsed:
                        if search_query:
                            filtered = [it for it in parsed if is_query_relevant(it["title"], search_query)]
                            if filtered:
                                return filtered[:max_items]
                            return []
                        return parsed[:max_items]
        except Exception:
            continue

    # 2. Browser fallback for JS-heavy / protected pages
    primary_target = urls_to_try[0]
    fallback_targets = urls_to_try[1:]
    html = await fetch_html_with_fallback(primary_target, fallback_targets)
    if html:
        parsed = _parse_page_html(html, max_items=max_items, page=page)
        if search_query:
            filtered = [it for it in parsed if is_query_relevant(it["title"], search_query)]
            if filtered:
                return filtered[:max_items]
            return []
        return parsed[:max_items]

    return []
