"""Anime scraper – dual engine: anizone.to primary with newtoxic anime fallback.

User requested both with fallback; probe verified:
- anizone.to : OK 200
- newtoxic.com/anime/ : OK 200
- animepahe.ru / gogoanime.tel : DNS blocked in env, kept as fallbacks for users whose DNS works
"""
from __future__ import annotations

import re
from typing import Any

from movie_agent.config import SITE_REGISTRY
from movie_agent.scrapers.base import (
    ANIME_TAG_BLACKLIST,
    COMMON_UI_BLACKLIST,
    clean_title,
    extract_episodes,
    extract_year,
    fetch_html_with_fallback,
    is_query_relevant,
    is_nav_or_menu_title,
)


SITE_KEY = "5"
SITE_CFG = SITE_REGISTRY[SITE_KEY]

CONTENT_SELECTORS = [
    "ul.grid li",
    ".film_list li",
    ".anime-list li",
    ".list-anime li",
    ".movie-grid",
    "article",
    ".post-card",
    "#content li",
]

TITLE_ANCHOR_SELECTORS = [
    "a[href*='/anime/']",
    "a.movie-item",
    "h2 a",
    "h3 a",
    ".entry-title a",
    ".post-title a",
    ".film-name a",
    ".anime-title a",
    "a",
]

UI_BLACKLIST = COMMON_UI_BLACKLIST + [
    "chinese drama",
    "korean drama",
    "nollywood",
    "bollywood",
    "hollywood",
]


def _parse_page_html(html: str, max_items: int = 40) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Strategy 0: newtoxic anime movie-grid (a.movie-item)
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
        poster = (img.get("src") or img.get("data-src") or img.get("data-lazy-src")) if img else None
        items.append({
            "title": clean_title(text),
            "url": href,
            "year": extract_year(text),
            "episodes": extract_episodes(text),
            "poster": poster,
        })
        if len(items) >= max_items:
            break
    # Strategy 0.5: anizone Alpine.js x-data JSON state containing items & real cover posters
    for el in soup.find_all(attrs={"x-data": True}):
        xdata = el.get("x-data", "")
        if "items:" in xdata and "JSON.parse" in xdata:
            m = re.search(r"JSON\.parse\(\s*'([^']+)'", xdata)
            if m:
                try:
                    import json
                    raw = m.group(1).encode("utf-8").decode("unicode_escape")
                    parsed = json.loads(raw)
                    for it in parsed:
                        slug = it.get("slug") or ""
                        url = it.get("url") or f"https://anizone.to/anime/{slug}"
                        if url.startswith("http://"):
                            url = "https://" + url[7:]
                        cover = it.get("cover")
                        if cover:
                            cover = cover.replace(r"\/", "/")
                            if cover.startswith("http://"):
                                cover = "https://" + cover[7:]
                        main_title = (it.get("main_title") or slug).strip('"\' ')
                        if not main_title or len(main_title) < 2:
                            continue
                        seen.add(url)
                        items.append({
                            "title": clean_title(main_title),
                            "url": url,
                            "year": None,
                            "episodes": "Complete" if it.get("is_ongoing") is False else "Ongoing",
                            "poster": cover,
                        })
                    if len(items) >= 5:
                        return items[:max_items]
                except Exception:
                    pass

    # Strategy 1: anizone grid (ul.grid li a with /anime/ slug)
    for container in soup.select(", ".join(CONTENT_SELECTORS)):
        for anchor in container.select(", ".join(TITLE_ANCHOR_SELECTORS)):
            href = anchor.attrs.get("href")
            if not href or href in seen:
                continue
            # Skip tag/genre pages and nav
            if "/tag/" in href or "/genre/" in href:
                continue
            if href.rstrip("/").endswith("/anime") or href.rstrip("/").endswith("/episode"):
                continue
            # For anizone, must contain /anime/ with slug length >3
            if "anizone.to" in href and "/anime/" in href:
                slug = href.split("/anime/")[-1].strip("/")
                if len(slug) < 3:
                    continue
            text = (anchor.get_text() or "").strip()
            parent_li = anchor.find_parent("li")
            # For anizone, title may be sibling text or img alt if anchor text empty
            if len(text) < 3:
                if parent_li:
                    text = (parent_li.get_text(" ") or "").strip()
                    text = text.split("\n")[0].strip()
                if len(text) < 3:
                    continue
            lower = text.lower()
            if any(bad in lower for bad in UI_BLACKLIST):
                continue
            if lower in ANIME_TAG_BLACKLIST or lower.strip() in ANIME_TAG_BLACKLIST:
                continue
            # Single-word tag cloud filter: if title is single word and in tag list
            if " " not in lower and lower in ANIME_TAG_BLACKLIST:
                continue
            if any(href.startswith(p) for p in ("/category/", "/tag/", "/page/", "/#", "javascript:")):
                continue
            if lower in ("anime", "episode") or lower == "":
                continue
            seen.add(href)
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
            ctx = f"{text} {parent_text}"
            img = anchor.select_one("img") or (parent_li.select_one("img") if parent_li else None) or container.select_one("img")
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
        # broad scan: any anchor with anime-ish href or longer title
        for anchor in soup.select("a[href]"):
            href = anchor.attrs.get("href")
            if not href or href in seen:
                continue
            if "/tag/" in href or "/genre/" in href:
                continue
            text = (anchor.get_text() or "").strip()
            if len(text) < 5:
                continue
            lower = text.lower()
            if any(bad in lower for bad in UI_BLACKLIST):
                continue
            if lower in ANIME_TAG_BLACKLIST:
                continue
            if any(href.startswith(p) for p in ("/category/", "/page/", "/tag/", "/#")):
                continue
            # need at least anime-like signal: either href contains anime/episode or title looks like anime
            has_signal = any(k in href.lower() for k in ("anime", "episode", "/watch/")) or len(text) > 12
            if not has_signal:
                continue
            seen.add(href)
            parent_text = anchor.parent.get_text(" ") if anchor.parent else ""
            ctx = f"{text} {parent_text}"
            parent_el = anchor.find_parent(["li", "article", "div"])
            img = anchor.select_one("img") or (parent_el.select_one("img") if parent_el else None)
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

    return items


async def fetch_catalog(
    site_choice: str = "5",
    max_items: int = 40,
    search_query: str = "",
    page: int = 1,
) -> list[dict[str, Any]]:
    cfg = SITE_REGISTRY.get(site_choice, SITE_CFG)
    bases = [cfg["primary"]] + cfg.get("fallbacks", [])
    site_label = f"Anime ({cfg['name']})"

    # 1. Fast multi-provider service (AniZone primary -> AniList fallback)
    try:
        from movie_agent.anime_providers import anime_service
        if search_query:
            print(f"\n[+] Searching Anime providers for '{search_query}'...")
            res = await anime_service.search(search_query, max_items=max_items)
            if res:
                print(f"  [Anime Fallback Service] Resolved {len(res)} items for '{search_query}'")
                return res
        else:
            print(f"\n[+] Fetching Anime catalog from primary provider (page {page})...")
            res = await anime_service.get_catalog(page=page, max_items=max_items)
            if res and len(res) >= 5:
                print(f"  [Anime Provider Service] Got {len(res)} items with posters (page {page})")
                return res
    except Exception as err:
        print(f"  [!] Anime provider service notice: {err}")

    # 2. Resilient fallback to HTML scraper
    if search_query:
        print(f"\n[+] Fallback: Searching {site_label} for '{search_query}'...")
    else:
        print(f"\n[+] Fallback: Fetching Anime catalog from {site_label} (page {page})...")

    cat_path = cfg["catalog_path"] if page == 1 else f"{cfg['catalog_path']}?page={page}"
    html, success_base = await fetch_html_with_fallback(
        bases,
        cat_path,
        cfg["search_path"],
        search_query,
        site_label,
        validator=(lambda h: len(_parse_page_html(h)) >= 5) if not search_query else None,
    )
    raw = _parse_page_html(html, max_items=max_items)
    filtered_raw = [
        it for it in raw
        if it.get("title", "").lower().strip() not in ("anime", "episode", "home", "search", "menu")
        and len(it.get("title", "").strip()) >= 3
        and not is_nav_or_menu_title(it.get("title", ""))
        and (not search_query or is_query_relevant(it.get("title", ""), search_query))
    ]
    print(f"  [Anime] Parsed {len(filtered_raw)} items from {success_base}")
    return filtered_raw[:max_items]



if __name__ == "__main__":
    import asyncio, json, sys
    q = sys.argv[2] if len(sys.argv) > 2 else ""
    r = asyncio.run(fetch_catalog(search_query=q))
    print(json.dumps(r[:5], indent=2, ensure_ascii=False))
