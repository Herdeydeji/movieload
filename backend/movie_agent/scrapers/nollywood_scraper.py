"""Nollywood scraper – Nigerian movies.

Primary: fzmovies.net (Nollywood specialist, verified via probe).
Fallbacks: netnaija.com / nkiri.com per user request + newtoxic.com/movies.
"""
from __future__ import annotations

import re
from typing import Any

from movie_agent.config import SITE_REGISTRY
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


SITE_KEY = "4"
SITE_CFG = SITE_REGISTRY[SITE_KEY]

CONTENT_SELECTORS = [
    ".movie-grid",
    ".trending-mobile-grid",
    ".trending-grid-expanded",
    ".movies-list li",
    ".film-list li",
    ".owl-item li",
    "article",
    ".post-card",
    "#content li",
    "ul li",
]

TITLE_ANCHOR_SELECTORS = [
    "a.movie-item",
    ".movie-title a",
    ".trending-mobile-card",
    ".trending-grid-card",
    "h2 a",
    "h3 a",
    ".entry-title a",
    ".post-title a",
    "a",
]

UI_BLACKLIST = COMMON_UI_BLACKLIST + [
    "korean drama",
    "chinese drama",
    "0 comments",
    "comments",
    "leave a reply",
    "read more",
]


def _parse_page_html(html: str, max_items: int = 40) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Strategy 00: 9jarocks dedicated Nollywood movies list
    for li in soup.select("#posts-container li.post-item, li.post-item"):
        a = li.select_one("h2.post-title a, h2 a, a.post-thumb")
        if not a:
            continue
        href = a.attrs.get("href")
        if not href or href in seen:
            continue
        # Skip category/tag/comment links
        if any(p in href for p in ("/category/", "/tag/", "/page/", "/#", "#comment", "#respond")):
            continue
        title_el = li.select_one("h2.post-title a, h2.post-title") or a
        raw_text = (title_el.get_text() if title_el else a.get_text() or "").strip()
        # Clean title: strip review score e.g. '4.4 (89)'
        clean_t = re.sub(r"\s*\d+\.?\d*\s*\(\d+\)\s*$", "", raw_text).strip()
        if len(clean_t) < 3:
            continue
        lower = clean_t.lower()
        if any(bad in lower for bad in UI_BLACKLIST):
            continue
        seen.add(href)
        img = li.select_one("img")
        poster = (img.get("data-src") or img.get("src") or img.get("data-lazy-src")) if img else None
        if poster and "base64" in poster and img.get("data-src"):
            poster = img.get("data-src")
        year = extract_year(clean_t)
        episodes = extract_episodes(clean_t)
        items.append({
            "title": clean_title(clean_t),
            "url": href,
            "year": year,
            "episodes": episodes,
            "poster": poster,
        })
        if len(items) >= max_items:
            break
    if len(items) >= 5:
        return items[:max_items]

    # Strategy 0: direct newtoxic movie-grid (works for fallback which is generic movies)
    for anchor in soup.select("a.movie-item"):
        href = anchor.attrs.get("href")
        if not href or href in seen:
            continue
        title_el = anchor.select_one(".movie-title")
        text = (title_el.get_text() if title_el else anchor.get_text() or "").strip()
        img = anchor.select_one("img")
        if len(text) < 3 and img:
            text = (img.get("alt") or "").strip()
        if len(text) < 3:
            continue
        lower = text.lower()
        if any(bad in lower for bad in UI_BLACKLIST):
            continue
        seen.add(href)
        ctx = text
        poster = (img.get("src") or img.get("data-src") or img.get("data-lazy-src")) if img else None
        items.append({
            "title": clean_title(text),
            "url": href,
            "year": extract_year(ctx),
            "episodes": extract_episodes(ctx),
            "poster": poster,
        })
        if len(items) >= max_items:
            break
    if len(items) >= 5:
        return items[:max_items]

    for container in soup.select(", ".join(CONTENT_SELECTORS)):
        for anchor in container.select(", ".join(TITLE_ANCHOR_SELECTORS)):
            href = anchor.attrs.get("href")
            if not href or href in seen:
                continue
            text = (anchor.get_text() or "").strip()
            if len(text) < 3:
                continue
            lower = text.lower()
            if any(bad in lower for bad in UI_BLACKLIST):
                continue
            if any(href.startswith(p) for p in ("/category/", "/tag/", "/page/", "/#", "javascript:")):
                continue
            seen.add(href)
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
            ctx = f"{text} {parent_text}"
            img = container.select_one("img") or anchor.select_one("img")
            poster = (img.get("src") or img.get("data-src") or img.get("data-lazy-src")) if img else None
            items.append({
                "title": clean_title(text),
                "url": href,
                "year": extract_year(ctx),
                "episodes": extract_episodes(ctx),
                "poster": poster,
            })
            if len(items) >= max_items:
                break
        if len(items) >= max_items:
            break

    if len(items) < 5:
        for anchor in soup.select("h2 a, h3 a, article a, .post-title a, .entry-title a"):
            href = anchor.attrs.get("href")
            if not href or href in seen or href == "#" or href.startswith("javascript:"):
                continue
            if href.endswith("-menu/") or "/menu/" in href:
                continue
            text = (anchor.get_text() or "").strip()
            if len(text) < 4:
                continue
            lower = text.lower()
            if any(bad in lower for bad in UI_BLACKLIST) or is_nav_or_menu_title(text):
                continue
            if any(href.startswith(p) for p in ("/category/", "/page/", "/tag/", "/#")):
                continue
            seen.add(href)
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
            ctx = f"{text} {parent_text}"
            parent_el = anchor.find_parent(["article", "li", "div"])
            poster = extract_poster_safe(anchor, parent_el)
            items.append({
                "title": clean_title(text),
                "url": href,
                "year": extract_year(ctx),
                "episodes": extract_episodes(ctx),
                "poster": poster,
            })
            if len(items) >= max_items:
                break

    return items


async def _fetch_single_page_html(url: str) -> str:
    """Fetch single page HTML with fast HTTP first and Playwright fallback."""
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
    site_choice: str = "4",
    max_items: int = 40,
    search_query: str = "",
    page: int = 1,
) -> list[dict[str, Any]]:
    from urllib.parse import quote_plus
    import asyncio

    cfg = SITE_REGISTRY.get(site_choice, SITE_CFG)
    site_label = f"Nollywood ({cfg['name']})"

    # 1. Primary dedicated 9jarocks multi-page scraper
    target_urls: list[str] = []
    cat_base = "https://9jarocks.net/category/videodownload/nollywood-movie"
    if site_choice == "18":
        cat_base = "https://9jarocks.net/category/videodownload/nollywood-tv-series"

    if search_query:
        print(f"\n[+] Searching {site_label} (page {page}) for '{search_query}'...")
        if page == 1:
            target_urls.append(f"https://9jarocks.net/search?q={quote_plus(search_query)}")
        else:
            target_urls.append(f"https://9jarocks.net/search/page/{page}?q={quote_plus(search_query)}")
    else:
        print(f"\n[+] Fetching Nollywood catalog from {site_label} (page {page})...")
        if page == 1:
            target_urls.append(cat_base)
            if max_items > 25:
                target_urls.append(f"{cat_base}/page/2")
        else:
            target_urls.append(f"{cat_base}/page/{page}")

    fetch_tasks = [_fetch_single_page_html(u) for u in target_urls]
    html_pages = await asyncio.gather(*fetch_tasks, return_exceptions=True)

    combined_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for res in html_pages:
        if isinstance(res, str) and len(res) > 1000:
            parsed = _parse_page_html(res, max_items=max_items)
            for it in parsed:
                u = it.get("url") or ""
                t_raw = it.get("title") or ""
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    t_low = t_raw.lower()
                    if is_nav_or_menu_title(t_raw):
                        continue
                    if any(bad in t_low for bad in ["paw patrol", "drawn together", "why did i get married", "toy story", "portal to hell", "tarung unforgiven"]):
                        continue
                    if search_query and not is_query_relevant(t_raw, search_query):
                        continue
                    combined_items.append(it)

    if combined_items:
        print(f"  [Nollywood] Parsed {len(combined_items)} items for page {page}")
        return combined_items[:max_items]

    # 2. Resilient fallback to fetch_html_with_fallback
    bases = [cfg["primary"]] + cfg.get("fallbacks", [])
    cat_path = cfg["catalog_path"] if page == 1 else f"{cfg['catalog_path']}/page/{page}"
    html, success_base = await fetch_html_with_fallback(
        bases, cat_path, cfg["search_path"], search_query, site_label
    )
    raw = _parse_page_html(html, max_items=max_items)
    filtered = []
    for it in raw:
        t_raw = it.get("title") or ""
        t_low = t_raw.lower()
        if is_nav_or_menu_title(t_raw):
            continue
        if any(bad in t_low for bad in ["paw patrol", "drawn together", "why did i get married", "toy story", "portal to hell", "tarung unforgiven"]):
            continue
        if search_query and not is_query_relevant(t_raw, search_query):
            continue
        filtered.append(it)
    print(f"  [Nollywood Fallback] Parsed {len(filtered)} items from {success_base}")
    return filtered[:max_items]



if __name__ == "__main__":
    import asyncio, json, sys
    q = sys.argv[2] if len(sys.argv) > 2 else ""
    r = asyncio.run(fetch_catalog(search_query=q))
    print(json.dumps(r[:5], indent=2, ensure_ascii=False))
