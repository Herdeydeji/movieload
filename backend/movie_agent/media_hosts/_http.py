"""Phase 6 — Shared HTTP resolution helper for legitimate, publicly accessible hosts.

This helper performs the authoritative validation path (HEAD/Range + magic bytes)
and converts the outcome into a ``ResolutionResult``. Host resolvers call this
rather than duplicating validation logic.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from movie_agent.media.resolution_result import (
    ResolutionResult,
    ResolutionStatus,
    CandidateNode,
    CandidateNodeType,
)
from movie_agent.media.detectors import detect_human_verification, is_html_bytes
from movie_agent.network.client import DEFAULT_USER_AGENT
from movie_agent.network.url_classifier import classify_url
from movie_agent.downloaders.media_validator import validate_bytes, range_probe
from movie_agent.types import ResolvedMedia

logger = logging.getLogger(__name__)


def _unsupported(host: str, reason: str):
    return ResolutionResult(
        status=ResolutionStatus.UNSUPPORTED,
        blocked_reason=reason,
        retryable=False,
        evidence=[f"{host}:{reason}"],
    )


async def validate_url_as_media(url: str, timeout: float = 15.0):
    """Probe ``url`` and return (is_media, vr, final_url, error)."""
    try:
        async with httpx.AsyncClient(
            verify=False,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        ) as c:
            # Prefer a Range probe; servers that ignore Range still return bytes.
            try:
                r = await c.get(url, headers={"Range": "bytes=0-1023"})
                head = r.content[:2048]
                ct = r.headers.get("content-type", "")
                cl = r.headers.get("content-length")
                try:
                    cl_i = int(cl) if cl else None
                except Exception:
                    cl_i = None
            except Exception:
                # Fallback to HEAD
                r = await c.head(url, follow_redirects=True)
                head = b""
                ct = r.headers.get("content-type", "")
                cl_i = None
            # Human-verification gate on the landing page text/url.
            body_for_hv = ""
            try:
                body_for_hv = r.text[:5000]
            except Exception:
                body_for_hv = ""
            hv = detect_human_verification(body_for_hv, url)
            if hv.detected:
                return False, None, str(r.url), "HUMAN_VERIFICATION"
            vr = validate_bytes(head, content_type=ct, content_length=cl_i)
            # Respect the central validator's tiny-content signal: a response that
            # is tiny (below MIN_MEDIA_BYTES) is not a valid media resource, even
            # if it carries a video/* content-type. Content > extension/ct.
            if vr.is_media and any("tiny_cl" in reason for reason in vr.reasons):
                return False, vr, str(r.url), None
            return vr.is_media, vr, str(r.url), None
    except Exception as e:  # network/timeout — retryable
        return False, None, url, f"network:{type(e).__name__}"


async def resolve_direct_or_file_host(
    url: str,
    host_label: str,
    *,  # force keyword for clarity
    resolver_name: str,
) -> ResolutionResult:
    """Generic resolution for a direct-media or known file-host URL.

    - If the URL itself is direct media -> RESOLVED with one candidate.
    - If it is HTML (landing/intermediate) -> probe for human verification;
      otherwise INTERMEDIATE (caller may continue resolution).
    - Never bypasses verification.
    """
    evidence: list[str] = []
    cls = classify_url(url)
    host = HostShim.host_of(url)
    is_media, vr, final_url, err = await validate_url_as_media(url)
    if err == "HUMAN_VERIFICATION":
        return ResolutionResult(
            status=ResolutionStatus.HUMAN_VERIFICATION_REQUIRED,
            blocked_reason="HUMAN_VERIFICATION_REQUIRED",
            retryable=False,
            evidence=["url_human_verification_marker"],
            human_verification=True,
            file_host_count=1,
        )
    if is_media and vr is not None:
        media = ResolvedMedia(
            original_url=url,
            final_url=final_url,
            content_type=vr.content_type,
            content_length=vr.content_length,
            extension=vr.extension,
            is_media=True,
            confidence=vr.confidence,
            validation=vr,
        )
        node = CandidateNode(
            url=final_url,
            classification=CandidateNodeType.DIRECT_MEDIA,
            host=host,
            confidence=vr.confidence,
            evidence=["magic_validation"],
            resolved_media=media,
        )
        return ResolutionResult(
            status=ResolutionStatus.RESOLVED,
            candidates=[_to_download_candidate(node)],
            nodes=[node],
            resolved_media=media,
            direct_media_count=1,
            best_confidence=vr.confidence,
            evidence=["direct_media_validated"],
        )
    # Not direct media: report as intermediate/unknown (caller decides next step).
    node_type = (
        CandidateNodeType.INTERMEDIATE
        if cls.url_type in ("INTERMEDIATE", "FILE_HOST", "UNKNOWN")
        else CandidateNodeType.UNKNOWN
    )
    node = CandidateNode(
        url=final_url,
        classification=node_type,
        host=host,
        confidence=0.3,
        evidence=["not_direct_media"],
    )
    return ResolutionResult(
        status=ResolutionStatus.INTERMEDIATE,
        candidates=[],
        nodes=[node],
        blocked_reason="not_direct_media",
        retryable=True,
        evidence=["html_or_unknown_landing"],
    )


def _to_download_candidate(node: CandidateNode):
    from movie_agent.types import DownloadCandidate
    m = node.resolved_media
    return DownloadCandidate(
        url=node.url,
        source_url=node.url,
        host=node.host,
        title=node.url.split("/")[-1] or node.host,
        confidence=node.confidence,
        content_type=m.content_type if m else None,
        content_length=m.content_length if m else None,
        extension=m.extension if m else None,
        is_direct_media=node.classification == CandidateNodeType.DIRECT_MEDIA,
    )


class HostShim:
    @staticmethod
    def host_of(url: str) -> str:
        from urllib.parse import urlparse
        return (urlparse(url).hostname or "").lower()
