"""URL classifier, redirect resolver, and candidate scoring."""

from __future__ import annotations

import re
import logging
from urllib.parse import urlparse, urljoin

import httpx

from movie_agent.types import URLClassification, ValidationResult, DownloadCandidate, CandidateScoring, ResolvedMedia

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REJECTED_SCHEMES = {"javascript", "data", "file", "about"}
ALLOWED_SCHEMES = {"http", "https"}

# Phase 6: additional classification types used by the Media Resolution Engine.
# These are kept deterministic (URL-shape + host heuristics only). Final media
# truth is always decided by content validation, never by these labels.
INTERMEDIATE_MARKERS = (
    ".mp4.html", ".mkv.html", ".mp4.html#", "/download/", "/download-page",
    "/get-download", "/watch/", "/redirect", "/continue", "/go/", "/out/",
    "/file/", "/dl/", "/r/", "redirect?url=", "download.php?id=",
)
HUMAN_VERIFICATION_MARKERS = (
    "areyouhuman", "turnstile", "hcaptcha", "recaptcha", "captcha",
    "cloudflare", "verify-you-are-human", "verify you are human",
    "human-verification", "human-verify",
)


def classify_url(url: str) -> URLClassification:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    low = url.lower()
    if any(x in host for x in ["doubleclick", "googleadservices", "googlesyndication", "palmstore", "palm-store"]):
        return URLClassification(url_type="ADVERTISEMENT", confidence=0.95, reason="ad_domain")
    # Human-verification landing pages must never be treated as a download target.
    if any(m in low for m in HUMAN_VERIFICATION_MARKERS):
        return URLClassification(url_type="HUMAN_VERIFICATION", confidence=0.9, reason="verification_marker")
    if host.endswith(("pixeldrain.com", "mega.nz", "gofile.io", "downloadwella.com", "wetafiles.com", "loadedfiles.net")):
        return URLClassification(url_type="FILE_HOST", confidence=0.85)
    # An .mp4/.mkv url that is actually an HTML page (e.g. movie.mp4.html or
    # movie.html.mp4) is an INTERMEDIATE page, NOT direct media. This check MUST
    # come before the generic direct-media extension check.
    if ".html.mp4" in low or ".html.mkv" in low or ".html.webm" in low or ".html.avi" in low \
       or low.endswith((".mp4.html", ".mkv.html", ".webm.html", ".avi.html", ".mp4.html#", ".mkv.html#")):
        return URLClassification(url_type="INTERMEDIATE", confidence=0.85, reason="html_media_name")
    if url.lower().endswith((".mp4", ".mkv", ".avi", ".webm", ".mov")) and not url.lower().endswith(".html"):
        return URLClassification(url_type="DIRECT_MEDIA", confidence=0.9)
    if "/episode/" in url.lower() or "/watch/" in url.lower():
        return URLClassification(url_type="EPISODE", confidence=0.7)
    # Intermediate download/redirect landing patterns.
    if any(m in low for m in INTERMEDIATE_MARKERS):
        return URLClassification(url_type="INTERMEDIATE", confidence=0.6, reason="intermediate_pattern")
    if any(x in host for x in ["thenkiri", "dramakey", "newtoxic", "anizone", "fzmovies", "goojara"]):
        return URLClassification(url_type="DETAIL", confidence=0.6)
    return URLClassification(url_type="UNKNOWN", confidence=0.3)


async def resolve_redirects(url: str, max_redirects: int = 10, timeout: float = 15.0):
    chain: list[str] = []
    cur = url
    parsed = urlparse(cur)
    if parsed.scheme.lower() in REJECTED_SCHEMES:
        raise ValueError(f"Rejected scheme: {parsed.scheme}")
    async with httpx.AsyncClient(follow_redirects=False, timeout=timeout, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
        for _ in range(max_redirects + 1):
            try:
                resp = await client.get(cur, follow_redirects=False)
            except Exception:
                break
            if resp.is_redirect:
                loc = resp.headers.get("location")
                if not loc: break
                # handle relative
                if not urlparse(loc).scheme:
                    loc = urljoin(cur, loc)
                if urlparse(loc).scheme.lower() not in ALLOWED_SCHEMES and urlparse(loc).scheme:
                    raise ValueError(f"Disallowed redirect scheme: {loc}")
                chain.append(cur)
                cur = loc
                continue
            # final
            return cur, chain, dict(resp.headers)
        return cur, chain, {}


async def inspect_candidate(url: str, timeout: float = 15.0) -> tuple[ValidationResult, dict]:
    info = {"url": url, "final_url": url, "redirect_chain": []}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.head(url, follow_redirects=True)
            info["final_url"] = str(resp.url)
            info["content_type"] = resp.headers.get("content-type", "")
            cl = resp.headers.get("content-length")
            try: info["content_length"] = int(cl) if cl else None
            except: info["content_length"] = None
            info["status"] = resp.status_code
            if resp.history:
                info["redirect_chain"] = [str(r.url) for r in resp.history]
            ct = info["content_type"] or ""
            is_media, reasons = _is_media(ct, info["content_length"], resp.status_code)
            vr = ValidationResult(is_media=is_media, confidence=0.85 if is_media else 0.15, content_type=ct or None, content_length=info["content_length"], extension=_ext_from_ct(ct), reasons=reasons, rejection_reason=None if is_media else reasons[0] if reasons else "unknown")
            return vr, info
    except Exception as e:
        vr = ValidationResult(is_media=False, confidence=0.0, reasons=[f"inspection_error:{str(e)[:60]}"], rejection_reason="inspection_failed")
        return vr, info


def _is_media(ct: str, clen, status: int):
    reasons=[]
    if status >= 400:
        return False, [f"error_status:{status}"]
    ctl = ct.lower().strip() if ct else ""
    if ctl.startswith("video/") or ctl.startswith("audio/"):
        reasons.append(f"media_ct:{ctl}")
        return True, reasons
    if ctl == "application/octet-stream":
        reasons.append("octet_stream")
        return True, reasons
    if ctl.startswith("text/html"):
        reasons.append("html_response")
        return False, reasons
    if ctl.startswith("application/json"):
        reasons.append("json_response")
        return False, reasons
    if not ctl:
        reasons.append("no_content_type")
        return False, reasons
    reasons.append(f"unknown_ct:{ctl}")
    return False, reasons


def _ext_from_ct(ct: str):
    m={"video/mp4":".mp4","video/x-matroska":".mkv","video/webm":".webm","video/quicktime":".mov","video/x-msvideo":".avi"}
    return m.get(ct.lower().strip().split(";")[0], None)


def score_candidate(c: DownloadCandidate) -> CandidateScoring:
    pos=[]; neg=[]
    score=0.5
    ct=(c.content_type or "").lower()
    if ct.startswith("video/"): score+=0.3; pos.append(f"video_ct:{ct}")
    elif ct.startswith("audio/"): score+=0.2; pos.append(f"audio_ct:{ct}")
    elif ct=="application/octet-stream": score+=0.1; pos.append("octet")
    elif ct.startswith("text/html"): score-=0.4; neg.append("html_ct")
    ext=(c.extension or "").lower()
    if ext in (".mp4",".mkv",".webm",".mov",".avi"): score+=0.2; pos.append(f"ext:{ext}")
    cl=c.content_length
    if cl is not None:
        if 1_000_000 < cl < 500_000_000: score+=0.1; pos.append(f"size_ok:{cl}")
        elif cl and cl < 1024: score-=0.3; neg.append(f"tiny:{cl}")
    if c.redirect_chain and len(c.redirect_chain)>5: score-=0.15; neg.append(f"many_redirects:{len(c.redirect_chain)}")
    if c.host and any(h in c.host for h in ["pixeldrain","mega.nz","gofile"]): score+=0.1; pos.append(f"known_host:{c.host}")
    score=max(0.0,min(1.0,score))
    return CandidateScoring(positive=pos, negative=neg, score=score)


def should_accept(score: float, threshold: float = 0.6) -> bool:
    return score >= threshold
