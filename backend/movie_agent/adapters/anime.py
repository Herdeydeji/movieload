"""Anime adapter — fixed episode resolution with normalization, dedup, ordering."""

from __future__ import annotations
import re
import logging
from urllib.parse import urlparse, urlunparse
from bs4 import BeautifulSoup
from movie_agent.adapters.base import BaseSourceAdapter, SourceAdapter
from movie_agent.types import SourceHealth, DownloadCandidate, ResolvedMedia, Episode

logger = logging.getLogger(__name__)

# Tag blacklist from scraper base
ANIME_TAG_BLACKLIST = {
    "manga","shounen","comedy","sports","boxing","post-apocalyptic","idol","daily life","the arts","seinen","performance","tragedy","thriller","fantasy","game","action","adventure","romance","drama","slice of life","music","school","supernatural","mecha","horror",
}

ANIME_AD_TOKENS = {"popads","adsterra","doubleclick"}

def _normalize_url(url: str) -> str:
    """Normalize for dedup: strip query/fragment, trailing slash, lower host."""
    try:
        p = urlparse(url.strip())
        # remove query/fragment
        netloc = p.netloc.lower()
        path = p.path.rstrip("/")  # /episode/1/ -> /episode/1
        # keep scheme lower
        scheme = p.scheme.lower() if p.scheme else "https"
        return urlunparse((scheme, netloc, path, "", "", ""))
    except Exception:
        return url.strip().rstrip("/").split("?")[0].split("#")[0]

def _is_episode_href(href: str) -> bool:
    low = href.lower()
    if "/tag/" in low or "/genre/" in low or "/category/" in low:
        return False
    if any(tok in low for tok in ANIME_AD_TOKENS):
        return False
    # anizone episode patterns from fetch_page_links
    if "/episode/" in low or "/watch/" in low:
        return True
    if re.search(r"/anime/[^/]+/\d+", low):
        return True
    return False

def _extract_title_for_anchor(anchor) -> str:
    text = (anchor.get_text(" ") or "").strip()
    if len(text) >= 3:
        return re.sub(r"\s+", " ", text).strip()
    # fallback: parent li text or img alt
    parent_li = anchor.find_parent("li")
    if parent_li:
        txt = (parent_li.get_text(" ") or "").strip().split("\n")[0].strip()
        if len(txt) >= 3:
            return re.sub(r"\s+", " ", txt).strip()
    img = anchor.select_one("img[alt]")
    if img and img.get("alt"):
        return re.sub(r"\s+", " ", img.get("alt").strip())
    return text

class AnimeAdapter(BaseSourceAdapter, SourceAdapter):
    _source_key="5"; _base_url="https://anizone.to"; _fallback_urls=["https://animepahe.ru","https://gogoanime.tel","https://newtoxic.com"]
    @property
    def source_key(self): return self._source_key
    @property
    def capabilities(self): return {"search":True,"catalog":True,"detail_page":True,"series":True,"episodes":True,"quality_selection":False,"download_page":False,"direct_media":False,"requires_browser":True}
    @property
    def primary_url(self): return self._base_url
    @property
    def fallback_urls(self): return self._fallback_urls
    async def health_check(self) -> SourceHealth:
        from movie_agent.network.client import check_source_health
        h=await check_source_health(self.primary_url)
        if h.status in ("AVAILABLE","AVAILABLE_WITH_REDIRECT","PARTIAL"): return h
        for fb in self._fallback_urls:
            fh=await check_source_health(fb)
            if fh.status in ("AVAILABLE","AVAILABLE_WITH_REDIRECT","PARTIAL"): return fh
        return h
    async def search(self, query:str):
        from movie_agent.scrapers.anime_scraper import fetch_catalog
        return await fetch_catalog(site_choice="5", max_items=40, search_query=query)
    async def get_catalog(self, page:int=1):
        from movie_agent.scrapers.anime_scraper import fetch_catalog
        return await fetch_catalog(site_choice="5", max_items=40, search_query="")

    def _parse_episodes_from_html(self, html: str, series_title: str, series_url: str) -> list[Episode]:
        soup = BeautifulSoup(html, "html.parser")
        # try to get series title from page if not provided
        if not series_title:
            for sel in ["h1",".entry-title",".anime-title","title"]:
                el = soup.select_one(sel)
                if el:
                    series_title = self._clean_title(el.get_text(" "))
                    break
            series_title = series_title or "Unknown"
        seen: dict[str, Episode] = {}  # normalized_url -> Episode
        # Strategy: find all anchors, filter to episode-like
        for anchor in soup.select("a[href]"):
            href = anchor.get("href") or ""
            if not href or len(href) < 4:
                continue
            # make absolute if relative
            if href.startswith("/"):
                href = self._base_url.rstrip("/") + href
            elif href.startswith("//"):
                href = "https:" + href
            elif not href.startswith("http"):
                continue
            if not _is_episode_href(href):
                continue
            # reject tag/category pages that resemble episodes but are not
            low_href = href.lower()
            if low_href.rstrip("/").endswith("/anime") or low_href.rstrip("/").endswith("/episode"):
                continue
            # reject advertisement/tracker via simple host check
            host = self._extract_host(href).lower()
            if any(tok in host for tok in ANIME_AD_TOKENS):
                continue
            # normalize for dedup
            norm = _normalize_url(href)
            if norm in seen:
                continue
            text = _extract_title_for_anchor(anchor)
            # filter tag blacklist single-word
            low_text = text.lower().strip()
            if low_text in ANIME_TAG_BLACKLIST:
                continue
            if " " not in low_text and low_text in ANIME_TAG_BLACKLIST:
                continue
            # Determine episode number
            ep_info = self._parse_episode_number(text, href)
            if not ep_info:
                # conservative: only create episode if we can reliably determine number
                # try href-only fallback for anizone pattern /<number> at end
                m = re.search(r"/(\d+)(?:/?)(?:\?.*)?$", href)
                if m:
                    try:
                        ep_num = int(m.group(1))
                        # only accept if path indicates episode context (already filtered by _is_episode_href)
                        ep_info = (1, ep_num)
                    except:
                        continue
                else:
                    continue
            season, episode = ep_info
            title = text if len(text) >= 3 else f"Episode {episode:02d}"
            seen[norm] = Episode(
                series_title=self._clean_title(series_title),
                season=season,
                episode=episode,
                title=self._clean_title(title),
                url=href,  # preserve original resolved URL
                episode_number=f"{episode:02d}",
            )
        # numeric ordering, not lexical
        episodes = sorted(seen.values(), key=lambda e: (e.season, e.episode))
        return episodes

    def _parse_episode_number(self, text: str, href: str) -> tuple[int,int] | None:
        """Support Episode 1, Episode 01, E1, EP01, Episode 001, S01E01, plain 1 (via href)."""
        # try base helper first (handles S01E01, Episode 1, EP01, 1x01)
        info = self._normalize_episode_number(text)
        if info:
            return info
        # plain number in href already handled in caller, but also handle text="1" or "01"
        t = text.strip()
        if re.fullmatch(r"0*([1-9]\d*)", t):
            try:
                return 1, int(t.lstrip("0") or "0")
            except:
                pass
        # handle "Episode 001" with leading zeros (already via base, but ensure)
        m = re.search(r"Episode\s+0*(\d+)", text, re.IGNORECASE)
        if m:
            return 1, int(m.group(1))
        return None

    async def get_details(self, url:str):
        html=await self._fetch_page(url)
        if not html: return None
        soup=BeautifulSoup(html,"html.parser")
        title=None
        for sel in ["h1",".entry-title",".post-title",".anime-title","title"]:
            el=soup.select_one(sel)
            if el: title=el.get_text(" ").strip(); break
        if not title: return None
        clean = self._clean_title(title)
        # use shared episode parser
        episodes = self._parse_episodes_from_html(html, clean, url)
        return {"title": clean, "year": self._extract_year(title), "url": url, "episodes": episodes}

    async def get_episodes(self, series_url:str):
        html=await self._fetch_page(series_url)
        if not html: return []
        # need series title for context
        soup=BeautifulSoup(html,"html.parser")
        title=None
        for sel in ["h1",".anime-title",".entry-title","title"]:
            el=soup.select_one(sel)
            if el: title=el.get_text(" ").strip(); break
        clean = self._clean_title(title) if title else "Unknown"
        return self._parse_episodes_from_html(html, clean, series_url)

    async def get_download_candidates(self, episode):
        url=episode.get("url","") if isinstance(episode, dict) else getattr(episode,"url","")
        if not url: return []
        return [DownloadCandidate(url=url, source_url=url, host=self._extract_host(url), title=episode.get("title","Unknown") if isinstance(episode,dict) else getattr(episode,"title","Unknown"), confidence=0.5)]

    async def resolve_download(self, candidate: DownloadCandidate):
        from movie_agent.network.url_classifier import inspect_candidate
        vr,_=await inspect_candidate(candidate.url)
        if not vr.is_media: return None
        return ResolvedMedia(original_url=candidate.source_url, final_url=candidate.url, content_type=vr.content_type, content_length=vr.content_length, extension=vr.extension, is_media=True, confidence=vr.confidence, validation=vr)
