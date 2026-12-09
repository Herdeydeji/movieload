"""Typed tools for AI orchestrator — safe, deterministic, bounded."""

from __future__ import annotations

import json
from typing import Any

from movie_agent.config import SITE_REGISTRY

# Tool schemas exposed to Groq
TOOLS = [
    {"type":"function","function":{"name":"list_sources","description":"List available genres/sources with health","parameters":{"type":"object","properties":{},"required":[]}}},
    {"type":"function","function":{"name":"check_source","description":"Check health of a source","parameters":{"type":"object","properties":{"site":{"type":"string","description":"1-6"}},"required":["site"]}}},
    {"type":"function","function":{"name":"search_catalog","description":"Search catalog on a source","parameters":{"type":"object","properties":{"site":{"type":"string"},"query":{"type":"string"}},"required":["site","query"]}}},
    {"type":"function","function":{"name":"get_catalog","description":"Get latest catalog","parameters":{"type":"object","properties":{"site":{"type":"string"},"limit":{"type":"integer"}},"required":["site"]}}},
    {"type":"function","function":{"name":"get_details","description":"Get details for a URL","parameters":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}}},
    {"type":"function","function":{"name":"list_episodes","description":"List episodes for a series URL","parameters":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}}},
    {"type":"function","function":{"name":"resolve_download_candidates","description":"Extract download candidates for an episode","parameters":{"type":"object","properties":{"episode_url":{"type":"string"}},"required":["episode_url"]}}},
    {"type":"function","function":{"name":"validate_media","description":"Validate if URL is real media via HEAD/Range probe","parameters":{"type":"object","properties":{"url":{"type":"string"}},"required":["url"]}}},
    {"type":"function","function":{"name":"download_media","description":"Download validated media to folder","parameters":{"type":"object","properties":{"url":{"type":"string"},"folder":{"type":"string"}},"required":["url","folder"]}}},
    {"type":"function","function":{"name":"validate_content_identity","description":"Validate content identity and genre match (deterministic)","parameters":{"type":"object","properties":{"title":{"type":"string"},"year":{"type":"string"},"source_url":{"type":"string"},"requested_genre":{"type":"string"},"detail_meta":{"type":"object"}},"required":["title","source_url","requested_genre"]}}},
    {"type":"function","function":{"name":"resolve_media","description":"Resolve legitimate downloadable media candidates from a movie or episode candidate URL. Uses the deterministic Media Resolution Engine (candidate graph, host resolvers, validation). Returns compact JSON only — never raw HTML.","parameters":{"type":"object","properties":{"url":{"type":"string","description":"The movie/episode/detail or file-host candidate URL to resolve."},"title":{"type":"string","description":"Optional title for observability."},"episode":{"type":"integer","description":"Optional episode number."}},"required":["url"]}}},
]

async def list_sources() -> dict:
    from movie_agent.network.client import check_source_health
    items=[]
    for k,cfg in SITE_REGISTRY.items():
        h=await check_source_health(cfg["primary"])
        items.append({"site":k,"name":cfg["name"],"primary":cfg["primary"],"health":h.status,"rt":h.response_time})
    return {"success":True,"sources":items}

async def check_source(site: str) -> dict:
    from movie_agent.network.client import check_source_health
    cfg=SITE_REGISTRY.get(site)
    if not cfg: return {"success":False,"error":"unknown site"}
    h=await check_source_health(cfg["primary"])
    return {"success":True,"site":site,"health":h.status,"ct":h.content_type,"html":h.html_length}

async def search_catalog(site: str, query: str) -> dict:
    from movie_agent.scrapers import get_scraper
    scraper=get_scraper(site)
    items=await scraper(site_choice=site, search_query=query, max_items=20)
    # dedup + score
    seen=set(); out=[]
    for it in items:
        u=it["url"]
        if u in seen: continue
        seen.add(u)
        out.append(it)
    return {"success":True,"site":site,"query":query,"count":len(out),"items":out[:10]}

async def get_catalog(site: str, limit: int = 20) -> dict:
    return await search_catalog(site, "")

async def get_details(url: str) -> dict:
    # Validate url then delegate to adapter if possible
    from movie_agent.adapters import get_adapter
    # find which adapter owns this URL
    for k,cfg in SITE_REGISTRY.items():
        if cfg["primary"] in url or any(fb in url for fb in cfg.get("fallbacks",[])):
            try: adapter=get_adapter(k)(); d=await adapter.get_details(url); return {"success":bool(d),"details":d}
            except Exception as e: return {"success":False,"error":str(e)}
    return {"success":False,"error":"no adapter for url"}

async def list_episodes(url: str) -> dict:
    from movie_agent.adapters import get_adapter
    for k,cfg in SITE_REGISTRY.items():
        if cfg["primary"] in url or any(fb in url for fb in cfg.get("fallbacks",[])):
            try: adapter=get_adapter(k)(); eps=await adapter.get_episodes(url); return {"success":True,"count":len(eps),"episodes":eps[:20]}
            except Exception as e: return {"success":False,"error":str(e)}
    return {"success":False,"error":"no adapter"}

async def resolve_download_candidates(episode_url: str) -> dict:
    # Use fetch_page_links logic but via validator
    from movie_agent.downloaders.media_validator import validate_bytes
    # For now return classification
    from movie_agent.network.url_classifier import classify_url
    cls=classify_url(episode_url)
    return {"success":True,"candidate":episode_url,"classification":cls.url_type, "confidence":cls.confidence}

async def validate_media(url: str) -> dict:
    from movie_agent.downloaders.media_validator import range_probe
    vr=await range_probe(url)
    return {"success":True,"is_media":vr.is_media,"confidence":vr.confidence,"reason":vr.rejection_reason, "reasons":vr.reasons}

async def download_media(url: str, folder: str) -> dict:
    from movie_agent.types import ResolvedMedia
    from movie_agent.downloaders.downloader import download_sync
    from movie_agent.downloaders.media_validator import validate_bytes
    import httpx
    # quick probe before download
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as c:
            r=await c.get(url, headers={"Range":"bytes=0-1023"})
            vr=validate_bytes(r.content[:2048], content_type=r.headers.get("content-type"))
            if not vr.is_media:
                return {"success":False,"error":f"pre-validation failed: {vr.rejection_reason}"}
    except Exception: pass
    rm=ResolvedMedia(original_url=url, final_url=url, is_media=True, confidence=0.9)
    res=download_sync(rm, destination="./downloads", folder_name=folder)
    return {"success":res.success,"file":res.file_path,"error":res.error}

async def validate_content_identity(title: str, source_url: str, requested_genre: str, year: str | None = None, detail_meta: dict | None = None) -> dict:
    from movie_agent.content_identity import build_content_identity, genre_confidence
    catalog_item = {"title": title, "year": year or "", "url": source_url}
    detail_meta = detail_meta or {}
    identity = build_content_identity(catalog_item, detail_meta, source=detail_meta.get("source") or "", source_url=source_url)
    result = genre_confidence(identity, requested_genre)
    # Also infer content type
    return {
        "success": True,
        "match": result.match,
        "confidence": result.confidence,
        "content_type": identity.content_type,
        "requested_genre": result.requested_genre,
        "evidence": result.evidence,
        "identity": {"title": identity.title, "normalized_title": identity.normalized_title, "year": identity.year, "language": identity.language, "country": identity.country, "genres": identity.genres, "confidence": identity.confidence},
        "details": result.details,
    }

async def resolve_media(url: str, title: str | None = None, episode: int | None = None) -> dict:
    """Resolve legitimate media candidates via the Media Resolution Engine.

    Returns compact JSON. Must NOT include raw HTML. The LLM receives the
    structured summary only and can never declare download success itself.
    """
    from movie_agent.media.resolver import MediaResolver
    resolver = MediaResolver()
    res = await resolver.resolve_candidate(
        url=url, title=title, episode=episode
    )
    compact = res.to_compact()
    # The tool never reports success unless a validated media candidate exists.
    compact["success"] = res.resolved_media is not None
    compact["resolved_url"] = res.resolved_media.final_url if res.resolved_media else None
    return {"success": compact["success"], "result": compact}

TOOL_DISPATCH = {
    "list_sources": lambda **kw: list_sources(),
    "check_source": check_source,
    "search_catalog": search_catalog,
    "get_catalog": get_catalog,
    "get_details": get_details,
    "list_episodes": list_episodes,
    "resolve_download_candidates": resolve_download_candidates,
    "validate_media": validate_media,
    "download_media": download_media,
    "validate_content_identity": validate_content_identity,
    "resolve_media": resolve_media,
}
