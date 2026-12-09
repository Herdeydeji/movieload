"""Thenkiri.com (KDRAMA) site-specific scraper.

Replaces broad CSS fallback selectors with targeted parsers for reliable
catalog scraping. Handles thenkiri.com structure with proper title/year/
episode extraction and ad/UI element filtering.
"""

from __future__ import annotations

import re
from typing import Any


SEARCH_URL = "https://thenkiri.com/"
BASE_URL = "https://thenkiri.com"


# ---------------------------------------------------------------------------
# Selector constants – site-specific, maintainable, easier to update when
# thenkiri changes its markup.
# ---------------------------------------------------------------------------

# Primary content containers – these wrap each drama/movie entry on the
# catalog page.
CONTENT_SELECTORS = [
    "article",           # <article> tags wrapping entries
    ".post-card",       # .post-card class entries
    ".dle-content",     # dle-content class (common on thenkiri)
]

# Title/link anchors inside content containers.
TITLE_ANCHOR_SELECTORS = [
    "h2 a",             # h2-level title links
    "h3 a",             # h3-level title links
    ".entry-title a",   # .entry-title class
    ".post-title a",    # .post-title class
    "a",                # fallback: any anchor inside content
]

# UI / navigation blacklist – text fragments that identify non-entry links.
UI_BLACKLIST = [
    "skip to content",
    "follow our",
    "tiktok",
    "telegram",
    "chinese drama",
    "k-drama",
    "movies",
    "how to download",
    "menu close",
    "visit drama page",
    "visit movie page",
    "home",
    "categories",
    "contact",
    "about",
    "dmca",
    "privacy policy",
    "0 comments",
    "comments",
    "leave a reply",
    "read more",
]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _extract_year(text: str) -> str:
    """Extract year from context text, defaulting to '2026'."""
    m = re.search(r"\b(202[0-9]|201[0-9])\b", text)
    return m.group(1) if m else "2026"


def _extract_episodes(text: str) -> str:
    """Extract episode info from context text, e.g. '12 episodes', 'S1E2'."""
    ep_match = re.search(
        r"(Episode\s*\d+(\s*&\s*\d+)?|\d+\s*(eps|episodes|ep)|S\d+E\d+)",
        text,
        re.IGNORECASE,
    )
    if ep_match:
        return ep_match[0]
    return "Complete"


def _clean_title(text: str) -> str:
    """Normalise title text: collapse whitespace, strip newlines."""
    return re.sub(r"\s+", " ", text).strip()


from movie_agent.scrapers.base import (
    extract_poster_safe,
    is_nav_or_menu_title,
    is_query_relevant,
)


def _extract_poster(container: Any = None, anchor: Any = None) -> str | None:
    """Extract poster image URL from card container or anchor."""
    return extract_poster_safe(anchor, container, base_url=BASE_URL)



# ---------------------------------------------------------------------------
# Core scraping logic
# ---------------------------------------------------------------------------

def _parse_page_html(html: str, max_items: int = 40) -> list[dict[str, Any]]:
    """Parse the thenkiri catalog HTML and return a list of drama entries.

    Each entry is a dict with keys: title, url, year, episodes, poster.
    """
    from bs4 import BeautifulSoup  # imported lazily to avoid hard dependency at module load

    soup = BeautifulSoup(html, "html.parser")

    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # Strategy 1: use known content containers
    for container in soup.select(", ".join(CONTENT_SELECTORS)):
        for anchor in container.select(", ".join(TITLE_ANCHOR_SELECTORS)):
            href = anchor.attrs.get("href")
            if not href:
                continue

            text = (anchor.get_text() or "").strip()
            lower_text = text.lower()

            # Skip if too short or already seen
            if len(text) < 3 or href in seen_urls:
                continue

            # UI blacklist check
            if any(bad in lower_text for bad in UI_BLACKLIST) or is_nav_or_menu_title(text):
                continue

            # Skip pagination/category/tag/comment/menu links
            if href in ("#", "/", "") or href.startswith("javascript:") or href.endswith("-menu/") or "/menu/" in href:
                continue
            if any(
                prefix in href
                for prefix in ("/category/", "/page/", "/tag/", "/#", "#respond", "#comment")
            ):
                continue

            # Extract year and episodes from the anchor's parent/context
            parent_text = (
                anchor.parent.get_text(" ") if anchor.parent else ""
            )
            full_context = f"{text} {parent_text}"

            year = _extract_year(full_context)
            episodes = _extract_episodes(full_context)
            clean_title = _clean_title(text)
            poster = _extract_poster(container, anchor)

            items.append(
                {
                    "title": clean_title,
                    "url": href,
                    "year": year,
                    "episodes": episodes,
                    "poster": poster,
                }
            )

            seen_urls.add(href)
            if len(items) >= max_items:
                break
        if len(items) >= max_items:
            break

    # Strategy 2: fall back to broad selectors if Strategy 1 yielded little
    if len(items) < 5:
        fallback_selectors = "article a, .post-card a, .entry-title a, h2 a, h3 a, .post-title a, .item a, .dle-content a"
        for anchor in soup.select(fallback_selectors):
            href = anchor.attrs.get("href")
            if not href or href in seen_urls:
                continue
            text = (anchor.get_text() or "").strip()
            if len(text) < 3:
                continue
            lower_text = text.lower()
            if any(bad in lower_text for bad in UI_BLACKLIST) or is_nav_or_menu_title(text):
                continue
            if href in ("#", "/", "") or href.startswith("javascript:") or href.endswith("-menu/") or "/menu/" in href:
                continue
            # Skip pagination/category/tag/comment links
            if any(
                prefix in href
                for prefix in ("/category/", "/page/", "/tag/", "/#", "#respond", "#comment")
            ):
                continue

            seen_urls.add(href)
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
            full_context = f"{text} {parent_text}"

            year = _extract_year(full_context)
            episodes = _extract_episodes(full_context)
            clean_title = _clean_title(text)
            poster = _extract_poster(anchor.find_parent(["article", "li", "div"]), anchor)

            items.append(
                {
                    "title": clean_title,
                    "url": href,
                    "year": year,
                    "episodes": episodes,
                    "poster": poster,
                }
            )

            if len(items) >= max_items:
                break

    return items



# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def _fetch_single_page_html(url: str) -> str:
    """Fetch HTML for a given URL via HTTP-first, falling back to Playwright if needed."""
    import httpx
    html = ""
    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        ) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.text) > 2000:
                html = resp.text
    except Exception:
        pass

    if not html or len(html) < 2000:
        from playwright.async_api import async_playwright
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context()
                from movie_agent.config import is_palmstore_ad_url
                await context.route(
                    "**/*",
                    lambda route, req: route.abort() if is_palmstore_ad_url(req.url) else route.continue_(),
                )
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(1500)
                html = await page.content()
                await browser.close()
        except Exception:
            pass
    return html


async def fetch_catalog(
    site_choice: str = "1",
    max_items: int = 40,
    search_query: str = "",
    page: int = 1,
) -> list[dict[str, Any]]:
    """Fetch the thenkiri catalog (or search results) with multi-page support.

    Args:
        site_choice: "1" for thenkiri.com (KDRAMA) or thematic genres (8-17).
        max_items: Maximum number of items to return.
        search_query: Optional search term; if provided, appends ``?s=<query>``.
        page: Page number for pagination / endless scrolling.

    Returns:
        List of dicts with keys: title, url, year, episodes.
    """
    from urllib.parse import quote_plus
    import asyncio
    from movie_agent.config import SITE_REGISTRY

    cfg = SITE_REGISTRY.get(site_choice, {
        "primary": BASE_URL,
        "catalog_path": "/korean-drama-menu/",
        "search_path": "/?s={q}",
        "name": "KDRAMA"
    })
    base_domain = cfg.get("primary", BASE_URL).rstrip("/")
    site_name = f"Thenkiri ({cfg.get('name', 'Genre')})"
    catalog_path = cfg.get("catalog_path", "/korean-drama-menu/").strip("/")
    if catalog_path and not catalog_path.startswith("/"):
        catalog_path = f"/{catalog_path}"
    if not catalog_path.endswith("/"):
        catalog_path = f"{catalog_path}/"

    def _build_url(p: int) -> str:
        if search_query:
            if p <= 1:
                return f"{base_domain}/?s={quote_plus(search_query)}"
            return f"{base_domain}/page/{p}/?s={quote_plus(search_query)}"
        else:
            # Map WordPress static menu pages to their true paginated category archives
            if "korean-drama-menu" in catalog_path:
                if p <= 1:
                    return f"{base_domain}/korean-drama-menu/"
                return f"{base_domain}/category/asian-movies/download-korean-movies/page/{p}/"
            if "movies-menu" in catalog_path:
                if p <= 1:
                    return f"{base_domain}/movies-menu/"
                return f"{base_domain}/category/international/page/{p}/"

            # Generic category or tag archives
            if p <= 1:
                return f"{base_domain}{catalog_path}"
            return f"{base_domain}{catalog_path}page/{p}/"

    urls_to_fetch = [_build_url(page)]
    if page == 1 and max_items >= 25 and not search_query:
        # For first page load with high item count, fetch both menu and first category page
        if "korean-drama-menu" in catalog_path:
            urls_to_fetch.append(f"{base_domain}/category/asian-movies/download-korean-movies/")
        elif "movies-menu" in catalog_path:
            urls_to_fetch.append(f"{base_domain}/category/international/")
        else:
            urls_to_fetch.append(_build_url(2))

    if search_query:
        print(f"\n[+] Searching {site_name} (Page {page}) for '{search_query}'...")
    else:
        print(f"\n[+] Fetching {site_name} catalog (Page {page})...")

    html_results = await asyncio.gather(*[_fetch_single_page_html(u) for u in urls_to_fetch], return_exceptions=True)

    combined_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for h in html_results:
        if isinstance(h, str) and len(h) >= 2000:
            parsed = _parse_page_html(h, max_items=max_items)
            for it in parsed:
                u = it.get("url")
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    combined_items.append(it)

    filtered = []
    for it in combined_items:
        t = it.get("title") or ""
        if is_nav_or_menu_title(t):
            continue
        if search_query and not is_query_relevant(t, search_query):
            continue
        filtered.append(it)

    return filtered[:max_items]



# For direct CLI usage (optional)
if __name__ == "__main__":
    import sys
    import json

    choice = sys.argv[1] if len(sys.argv) > 1 else "1"
    query = sys.argv[2] if len(sys.argv) > 2 else ""
    result = asyncio.run(fetch_catalog(choice, search_query=query))
    print(json.dumps(result, ensure_ascii=False, indent=2))