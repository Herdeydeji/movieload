"""Dramakey.com (CDRAMA) site-specific scraper.

Replaces broad CSS fallback selectors with targeted parsers for reliable
catalog scraping on dramakey.com, which hosts Chinese dramas (CDRAMA).

Selectors are tuned to dramakey.com's markup structure, with appropriate
blacklist entries and year/episode extraction logic.
"""

from __future__ import annotations

import re
from typing import Any


# ---------------------------------------------------------------------------
# Constants – site-specific for dramakey.com
# ---------------------------------------------------------------------------

BASE_URL = "https://dramakey.com"
SEARCH_URL = "https://dramakey.com/"

# Content containers that wrap each drama entry on the catalog/menu page.
CONTENT_SELECTORS = [
    ".drama-list li",       # list items in drama listing
    ".dramakey-item",     # .dramakey-item class entries
    ".menu-item",         # .menu-item class
    "article",            # <article> as last resort
]

# Title/anchor selectors inside content containers.
TITLE_ANCHOR_SELECTORS = [
    ".drama-title a",      # drama title link (primary)
    ".entry-title a",      # .entry-title class
    ".post-title a",       # .post-title class
    "h2 a",                # h2 title links
    "h3 a",                # h3 title links
    "a",                   # fallback: any anchor
]

# UI / navigation blacklist – text fragments that identify non-entry links.
# NOTE: do NOT blacklist "chinese drama" itself – that's in every real title
UI_BLACKLIST = [
    "k-drama",
    "c-dramas",
    "c-drama",
    "chinese drama menu",
    "how to download",
    "movies",
    "menu close",
    "visit drama page",
    "visit movie page",
    "home",
    "categories",
    "contact",
    "about",
    "dmca",
    "privacy policy",
    "watch online",
    "server",
    "skip to content",
    "menu",
]


# ---------------------------------------------------------------------------
# Helper functions (same logic as thenkiri, but with site-tuned patterns)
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
from movie_agent.config import is_ad_url


def _is_dramakey_entry_url(href: str) -> bool:
    """Only accept real Dramakey entry links.

    The catalogue pages contain cross-site promo anchors (for example an
    "Olayemi" Nollywood promo pointing at Nkiri.com). Those are not Chinese
    dramas and have no Dramakey poster, so they must never enter the catalogue.
    """
    from urllib.parse import urljoin, urlparse

    if not href or is_ad_url(href):
        return False
    absolute = urljoin(BASE_URL, href)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.netloc.lower()
    return host in ("dramakey.com", "www.dramakey.com")


def _extract_poster(container: Any = None, anchor: Any = None) -> str | None:
    """Extract poster image URL from card container or anchor."""
    return extract_poster_safe(anchor, container, base_url="https://dramakey.com")



# ---------------------------------------------------------------------------
# Core scraping logic
# ---------------------------------------------------------------------------

def _parse_page_html(html: str, max_items: int = 40) -> list[dict[str, Any]]:
    """Parse the dramakey catalog HTML and return a list of drama entries.

    Each entry is a dict with keys: title, url, year, episodes, poster.
    Uses BeautifulSoup for HTML parsing.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")

    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # Strategy 1: site-specific content containers
    for container in soup.select(", ".join(CONTENT_SELECTORS)):
        for anchor in container.select(", ".join(TITLE_ANCHOR_SELECTORS)):
            href = anchor.attrs.get("href")
            if not href or not _is_dramakey_entry_url(href):
                continue

            text = (anchor.get_text() or "").strip()
            lower_text = text.lower()

            if len(text) < 3 or href in seen_urls:
                continue

            # UI blacklist check
            if any(bad in lower_text for bad in UI_BLACKLIST) or is_nav_or_menu_title(text):
                continue

            # Skip navigation / menu / how-to URLs / comments / authors
            if href in ("#", "/", "") or href.startswith("javascript:") or href.endswith("-menu/") or "/menu/" in href:
                continue
            lower_href = href.lower()
            if lower_href.rstrip("/") in ("https://dramakey.com", "http://dramakey.com"):
                continue
            if lower_text in ("dramakey.com", "dramakey", "reply", "leave a comment", "cancel reply", "pingback") or "wordpress.com" in lower_text:
                continue
            if any(
                part in href.lower()
                for part in (
                    "/chinese-drama-menu-dramakey",
                    "/how-to-download",
                    "/category/",
                    "/page/",
                    "/tag/",
                    "/#",
                    "wordpress.com",
                    "gravatar.com",
                    "/author/",
                    "#comment",
                    "#respond",
                    "wp-content",
                    "wp-includes",
                )
            ):
                continue

            seen_urls.add(href)

            # Extract context from parent/siblings
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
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

            if len(items) >= max_items:
                break
        if len(items) >= max_items:
            break

    # Strategy 2: fallback to broad selectors if Strategy 1 yielded little
    if len(items) < 5:
        fallback_selectors = ".drama-list li a, .dramakey-item a, h2 a, h3 a, .post-title a, .item a"
        for anchor in soup.select(fallback_selectors):
            href = anchor.attrs.get("href")
            if not href or href in seen_urls or not _is_dramakey_entry_url(href):
                continue
            text = (anchor.get_text() or "").strip()
            if len(text) < 3:
                continue
            lower_text = text.lower()
            if any(bad in lower_text for bad in UI_BLACKLIST) or is_nav_or_menu_title(text):
                continue
            if href in ("#", "/", "") or href.startswith("javascript:") or href.endswith("-menu/") or "/menu/" in href:
                continue
            if href.rstrip("/") in ("https://dramakey.com", "http://dramakey.com"):
                continue
            if lower_text in ("dramakey.com", "dramakey", "reply", "leave a comment", "cancel reply", "pingback") or "wordpress.com" in lower_text:
                continue
            if any(
                part in href.lower()
                for part in (
                    "/chinese-drama-menu-dramakey",
                    "/how-to-download",
                    "/category/",
                    "/page/",
                    "/tag/",
                    "/#",
                    "wordpress.com",
                    "gravatar.com",
                    "/author/",
                    "#comment",
                    "#respond",
                    "wp-content",
                    "wp-includes",
                )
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
    """Fetch a single page HTML with fast HTTP first and Playwright fallback."""
    import httpx
    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        ) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.text) > 2000:
                return resp.text
    except Exception:
        pass

    # Playwright fallback
    try:
        from playwright.async_api import async_playwright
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
            await page.wait_for_timeout(2000)
            html = await page.content()
            await browser.close()
            return html
    except Exception:
        return ""


async def fetch_catalog(
    site_choice: str = "2",
    max_items: int = 40,
    search_query: str = "",
    page: int = 1,
) -> list[dict[str, Any]]:
    """Fetch the dramakey catalog (or search results) with multi-page support.

    Args:
        site_choice: "1" for thenkiri.com (KDRAMA), "2" for dramakey.com.
        max_items: Maximum number of items to return.
        search_query: Optional search term; if provided, appends ``?s=<query>``.
        page: Page number for pagination / endless browsing (1-based).

    Returns:
        List of dicts with keys: title, url, year, episodes, poster.
    """
    from urllib.parse import quote_plus
    import asyncio

    base_domain = BASE_URL if site_choice == "2" else "https://thenkiri.com"
    site_name = "Dramakey (CDRAMA)" if site_choice == "2" else "Thenkiri (KDRAMA)"

    # Build target URLs based on page and query
    target_urls: list[str] = []
    if search_query:
        print(f"\n[+] Searching {site_name} (page {page}) for '{search_query}'...")
        if page == 1:
            target_urls.append(f"{base_domain}/?s={quote_plus(search_query)}")
        else:
            target_urls.append(f"{base_domain}/page/{page}/?s={quote_plus(search_query)}")
    else:
        print(f"\n[+] Fetching {site_name} catalog (page {page})...")
        if site_choice == "2":
            # True multi-page category archive on Dramakey (64 pages of authentic Chinese dramas)
            start_cat_page = page * 2 - 1
            target_urls.append(f"{base_domain}/category/chinese-dramas/page/{start_cat_page}/")
            target_urls.append(f"{base_domain}/category/chinese-dramas/page/{start_cat_page + 1}/")
            if page == 1:
                target_urls.append(f"{base_domain}/chinese-drama-menu-dramakey/")
        else:
            target_urls.append(f"{base_domain}/category/asian-movies/download-korean-movies/page/{page}/")

    # Fetch pages concurrently
    fetch_tasks = [_fetch_single_page_html(u) for u in target_urls]
    html_pages = await asyncio.gather(*fetch_tasks, return_exceptions=True)

    combined_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for res in html_pages:
        if isinstance(res, str) and len(res) > 1000:
            parsed = _parse_page_html(res, max_items=max_items)
            for it in parsed:
                u = it.get("url") or ""
                t = it.get("title") or ""
                if u and _is_dramakey_entry_url(u) and u not in seen_urls:
                    seen_urls.add(u)
                    lower_u = u.lower()
                    lower_t = t.lower()
                    if is_nav_or_menu_title(t):
                        continue
                    if any(bad in lower_u for bad in ("wordpress.com", "gravatar.com", "/author/", "#comment", "#respond")):
                        continue
                    if lower_t in ("dramakey.com", "dramakey", "reply", "cancel reply") or "wordpress.com" in lower_t:
                        continue
                    if search_query and not is_query_relevant(t, search_query):
                        continue
                    combined_items.append(it)

    return combined_items[:max_items]



# For direct CLI usage (optional)
if __name__ == "__main__":
    import sys
    import json

    choice = sys.argv[1] if len(sys.argv) > 1 else "2"
    query = sys.argv[2] if len(sys.argv) > 2 else ""
    result = asyncio.run(fetch_catalog(choice, search_query=query))
    print(json.dumps(result, ensure_ascii=False, indent=2))