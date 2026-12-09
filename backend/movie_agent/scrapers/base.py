"""Shared helpers for all scrapers – year/episode/title + Playwright fetch with fallback."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Callable
from urllib.parse import quote_plus

from movie_agent.config import MAX_CONCURRENT_BROWSER_PAGES, is_palmstore_ad_url

# Building an AsyncClient loads the certificate bundle (~3.7s here). Reuse one
# across every candidate URL and every scraper instead of paying that per hop.
_SCRAPER_CLIENT: Any = None
_SCRAPER_CLIENT_LOCK = asyncio.Lock()
# One browser process per call, capped globally to keep the Render worker's
# memory bounded even when several catalogue sources fan out at once.
_BROWSER_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_BROWSER_PAGES)


async def _get_scraper_client():
    global _SCRAPER_CLIENT
    if _SCRAPER_CLIENT is not None and not _SCRAPER_CLIENT.is_closed:
        return _SCRAPER_CLIENT
    async with _SCRAPER_CLIENT_LOCK:
        if _SCRAPER_CLIENT is None or _SCRAPER_CLIENT.is_closed:
            import httpx

            _SCRAPER_CLIENT = await asyncio.to_thread(
                httpx.AsyncClient,
                timeout=8.0,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
    return _SCRAPER_CLIENT


def extract_year(text: str) -> str:
    """Extract year from context text, defaulting to '2026'."""
    m = re.search(r"\b(202[0-9]|201[0-9])\b", text)
    return m.group(1) if m else "2026"


def extract_episodes(text: str) -> str:
    """Extract episode info from context text, e.g. '12 episodes', 'S1E2'."""
    ep_match = re.search(
        r"(Episode\s*\d+(\s*&\s*\d+)?|\d+\s*(eps|episodes|ep)|S\d+E\d+)",
        text,
        re.IGNORECASE,
    )
    if ep_match:
        return ep_match[0]
    return "Complete"


def clean_title(text: str) -> str:
    """Normalise title text: collapse whitespace, strip newlines."""
    return re.sub(r"\s+", " ", text).strip()


# UI blacklist shared across genres – extended to filter nav/ads + anime tag cloud
COMMON_UI_BLACKLIST = [
    "skip to content",
    "menu close",
    "visit drama page",
    "visit movie page",
    "home",
    "categories",
    "contact",
    "about",
    "dmca",
    "privacy policy",
    "how to download",
    "how to enable subtitles",
    "search movies",
    "latest updates",
    "latest added",
    "a - z",
    "a – z",
    "collections",
    "next page",
    "all movies",
    "all series",
]

# Single-word tag cloud entries from anizone that are NOT anime titles
ANIME_TAG_BLACKLIST = [
    "manga", "shounen", "comedy", "sports", "boxing", "post-apocalyptic",
    "idol", "daily life", "the arts", "seinen", "performance", "tragedy",
    "thriller", "fantasy", "game", "action", "adventure", "romance", "drama",
    "slice of life", "music", "school", "supernatural", "mecha", "horror",
]


def is_nav_or_menu_title(title: str) -> bool:
    """Return True if title is obviously a site navigation or header menu link."""
    clean = re.sub(r"[\W_]+", " ", (title or "").lower()).strip()
    if not clean or len(clean) < 3:
        return True
    if clean in COMMON_UI_BLACKLIST or clean in ("tv series", "k drama", "kdrama", "movies", "genre", "genres", "menu", "home", "search", "categories"):
        return True
    return False


def is_query_relevant(title: str, query: str) -> bool:
    """Check if title is relevant to the search query."""
    if not query:
        return True
    q_clean = re.sub(r"[^\w\s]", " ", query.lower()).strip()
    q_words = [w for w in q_clean.split() if len(w) >= 2]
    if not q_words:
        return True
    t_clean = re.sub(r"[^\w\s]", " ", title.lower()).strip()
    t_words = set(t_clean.split())
    # Substring match
    if q_clean in t_clean:
        return True
    # Word match: at least one substantial word (or 50%+ of words) must match
    matched = sum(1 for w in q_words if w in t_words or any(w in tw for tw in t_words))
    return matched >= max(1, len(q_words) // 2)


async def fetch_html_with_fallback(
    bases: list[str],
    catalog_path: str,
    search_path: str,
    search_query: str,
    site_label: str,
    validator: Callable[[str], bool] | None = None,
) -> tuple[str, str]:
    """Try each base URL via Playwright until one returns non-empty HTML.

    Returns (html, successful_base_url). Raises if all fail.
    """
    # Build URL list in priority order – avoid double path like /movies/movies/
    urls: list[str] = []
    for base in bases:
        raw_base = base.rstrip("/")
        effective_catalog = catalog_path
        if "newtoxic.com" in raw_base:
            low_label = site_label.lower()
            if "hollywood" in low_label:
                effective_catalog = "/movies/"
            elif "anime" in low_label:
                effective_catalog = "/anime/"
        if search_query:
            if "{q}" in search_path:
                urls.append(f"{raw_base}{search_path.format(q=quote_plus(search_query))}")
            else:
                urls.append(f"{raw_base}{search_path}?s={quote_plus(search_query)}")
        else:
            # Avoid double: if base already ends with effective_catalog, don't append again
            norm_base = raw_base.lower()
            norm_cat = effective_catalog.rstrip("/").lower()
            if norm_base.endswith(norm_cat):
                urls.append(raw_base + "/")
            else:
                urls.append(f"{raw_base}{effective_catalog}")

    last_err: Exception | None = None

    # 1. Ultra-fast HTTP-first probe using ONE shared client. No per-URL
    #    certificate-bundle load, no per-domain AsyncClient churn.
    client = await _get_scraper_client()
    for url in urls:
        if "fzmovies" in url:
            # fzmovies requires headless browser JS redirect
            continue
        try:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.text) > 1000:
                html = resp.text
                if validator and not validator(html):
                    continue
                print(f"  [OK-HTTP] Got {len(html)} chars from {url}")
                return html, url
        except asyncio.CancelledError:
            raise  # request-level deadline: unwind without starting a browser
        except Exception:
            # Fast fail to next URL in milliseconds
            pass

    # 2. Playwright fallback for JS-rendered / protected pages. One browser and
    #    one context for every candidate, released in finally even on timeout
    #    or cancellation -- no orphan Chromium processes between requests.
    if not urls:
        raise RuntimeError(f"No candidate URLs for {site_label}")

    from playwright.async_api import async_playwright

    async with _BROWSER_SEMAPHORE:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                )
                await context.route(
                    "**/*",
                    lambda route, req: route.abort()
                    if is_palmstore_ad_url(req.url)
                    else route.continue_(),
                )
                for url in urls:
                    label = f"{site_label} @ {url}"
                    print(f"  -> Trying {label}...")
                    page = None
                    try:
                        page = await context.new_page()
                        wait_until = "networkidle" if "fzmovies" in url else "domcontentloaded"
                        await page.goto(url, wait_until=wait_until, timeout=25000)
                        await page.wait_for_timeout(2000)
                        if "fzmovies" in url:
                            await page.wait_for_timeout(5000)
                            title = await page.title()
                            if "redirecting" in title.lower():
                                print(f"  [WARN] {url} still Redirecting challenge, will fallback")
                                continue
                        html = await page.content()
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        last_err = e
                        print(f"  [FAIL] {url}: {e}")
                        continue
                    finally:
                        if page is not None:
                            try:
                                await page.close()
                            except Exception:
                                pass

                    if (
                        html
                        and "ad-overlay" in html
                        and "Redirecting" in html
                        and "fzmovies" in url
                    ):
                        print(f"  [WARN] {url} returned anti-bot challenge page, trying fallback")
                        continue
                    if html and len(html) > 1000:
                        if validator and not validator(html):
                            print(f"  [WARN] {url} returned HTML with no valid parsed items, trying fallback...")
                            continue
                        print(f"  [OK] Got {len(html)} chars from {url}")
                        return html, url
                    print(f"  [WARN] Empty/short HTML from {url} ({len(html) if html else 0})")
            finally:
                try:
                    await browser.close()
                except Exception:
                    pass

    raise RuntimeError(f"All bases failed for {site_label}: {last_err}")


def extract_poster_safe(anchor: Any = None, container: Any = None, base_url: str = "") -> str | None:
    """Extract legitimate poster image URL, filtering out ad banners, logos, and badges."""
    import re
    elements_to_check = []
    if anchor is not None:
        art = anchor.find_parent("article")
        if art:
            elements_to_check.append(art)
        parent = anchor.find_parent(class_=re.compile(r"post|card|entry|item|film|thumbnail"))
        if parent and parent not in elements_to_check:
            elements_to_check.append(parent)
        elements_to_check.append(anchor)
    if container is not None and container not in elements_to_check:
        elements_to_check.append(container)

    bad_tokens = [
        "ad.jpeg", "ad.jpg", "ad.png", "dramakey-ad", "banner", "logo", "728x90", "icon",
        "placeholder", "gravatar", "data:image/svg", "pixel.gif", "blank.gif", "1x1",
        "noimg", "no-img", "no_img", "no-image", "no_image", "default-poster", "default_poster"
    ]

    for el in elements_to_check:
        if el is None:
            continue
        for img in el.find_all("img"):
            candidate = None
            # Check srcset first for highest resolution image
            srcset = img.get("srcset") or img.get("data-srcset")
            if srcset and isinstance(srcset, str):
                parts = [p.strip() for p in srcset.split(",") if p.strip()]
                if parts:
                    last_part = parts[-1].split()[0]
                    if last_part.startswith("http") or last_part.startswith("//"):
                        candidate = last_part

            # Prioritize lazy-loaded data-src/data-original/data-lazy-src before generic src
            attr_candidates = [
                img.get("data-src"),
                img.get("data-original"),
                img.get("data-lazy-src"),
                img.get("data-cover"),
                img.get("src"),
            ]
            candidates_to_try = [candidate] if candidate else []
            candidates_to_try.extend([c for c in attr_candidates if c and isinstance(c, str)])

            for raw_cand in candidates_to_try:
                cand = raw_cand.strip()
                if cand.startswith("//"):
                    cand = "https:" + cand
                elif cand.startswith("/") and base_url:
                    cand = base_url.rstrip("/") + cand

                if cand.startswith("http"):
                    lower_src = cand.lower()
                    if any(bad in lower_src for bad in bad_tokens):
                        continue
                    return cand

        # Also check CSS background-image in style
        style = el.get("style", "")
        if "background-image" in style:
            m = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", style)
            if m:
                bg_url = m.group(1)
                if not any(bad in bg_url.lower() for bad in bad_tokens):
                    return bg_url

    return None

