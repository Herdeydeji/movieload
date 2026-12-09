"""Phase 6 — Deterministic content/HTML detectors for the resolution engine.

Detection is conservative: it inspects HTML/text bytes and URL shape for explicit
challenge/landing signals. A positive detection NEVER auto-bypasses; it simply
reports the barrier so the resolver can stop or try another candidate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from movie_agent.media.resolution_result import CandidateNodeType

# Explicit human-verification challenge signals (low false-positive set).
_HV_PATTERNS: list[tuple[str, str]] = [
    (r"turnstile", "cloudflare_turnstile"),
    (r"areyouhuman", "areyouhuman"),
    (r"hcaptcha", "hcaptcha"),
    (r"recaptcha", "recaptcha"),
    (r"g-recaptcha", "recaptcha"),
    (r"captcha", "captcha"),
    (r"cloudflare", "cloudflare_challenge"),
    (r"verify you are human", "verify_you_are_human"),
    (r"verify\s+you['’]?re human", "verify_you_are_human"),
    (r"human verification", "human_verification"),
    (r"human-verification", "human_verification"),
    (r"checking your browser", "browser_check"),
    (r"enable javascript and cookies to continue", "cf_challenge"),
    (r"just a moment", "cf_challenge"),
]

_HV_COMPILED = [(re.compile(p, re.I), name) for p, name in _HV_PATTERNS]

# HTML landing/intermediate markers — only meaningful for text/html responses.
_INTERMEDIATE_PATTERNS: list[tuple[str, str]] = [
    (r"download\s+(now|here|button)", "download_button"),
    (r"your download (will|should) (begin|start)", "download_pending"),
    (r"get\s?download\s?link", "get_download_link"),
    (r"generate\s+link", "generate_link"),
    (r"please wait", "please_wait"),
    (r"click (here|the button) to (start|download)", "click_to_download"),
    (r"continue to download", "continue_to_download"),
]

_INTERMEDIATE_COMPILED = [(re.compile(p, re.I), name) for p, name in _INTERMEDIATE_PATTERNS]

HTML_SIGNATURE = b"<!doctype html"
HTML_SIGNATURE2 = b"<html"


@dataclass
class HumanVerificationDetection:
    detected: bool
    provider: str | None = None
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)


def detect_human_verification(text: str | None, url: str = "") -> HumanVerificationDetection:
    """Detect explicit human-verification challenge signals in HTML/text.

    Returns structured detection. Caller decides the resolution status.
    """
    evidence: list[str] = []
    provider: str | None = None
    low = (text or "").lower()
    low_url = (url or "").lower()
    # URL-based markers are strongest.
    for rx, name in _HV_COMPILED:
        if rx.search(low_url):
            evidence.append(f"url:{name}")
            provider = provider or name
    for rx, name in _HV_COMPILED:
        if rx.search(low):
            evidence.append(f"content:{name}")
            provider = provider or name
    if evidence:
        return HumanVerificationDetection(
            detected=True,
            provider=provider,
            confidence=0.92 if len(evidence) > 1 else 0.8,
            evidence=evidence[:6],
        )
    return HumanVerificationDetection(detected=False, confidence=0.0, evidence=[])


def detect_intermediate_page(text: str | None, content_type: str | None = None) -> bool:
    """Heuristically detect an HTML landing/intermediate page (not direct media)."""
    ct = (content_type or "").lower()
    if "text/html" in ct:
        return True
    body = (text or "")
    low = body.lower()
    if HTML_SIGNATURE in body[:512].lower().encode() or HTML_SIGNATURE2 in body[:512].lower().encode():
        return True
    for rx, name in _INTERMEDIATE_COMPILED:
        if rx.search(low):
            return True
    return False


def is_html_bytes(head: bytes) -> bool:
    low = head[:2048].lower()
    return HTML_SIGNATURE in low or HTML_SIGNATURE2 in low
