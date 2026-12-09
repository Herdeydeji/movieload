"""Phase 6 — Media Resolution Engine unit tests.

Covers the authoritative validation gate, classification, human-verification
detection, and the resolver outcome mapping. Uses the authorized local media
server (conftest) for the real validation path and deterministic inputs for the
rest. No live external sites required.
"""

import asyncio

import pytest

from movie_agent.media.resolver import MediaResolver
from movie_agent.media.resolution_result import (
    ResolutionStatus,
    CandidateNodeType,
    CandidateNode,
)
from movie_agent.media.detectors import (
    detect_human_verification,
    detect_intermediate_page,
    HumanVerificationDetection,
)
from movie_agent.network.url_classifier import classify_url
from movie_agent.types import DownloadCandidate


def test_direct_mp4_resolves(media_server):
    async def run():
        r = MediaResolver()
        res = await r.resolve_candidate(url=media_server + "/sample.mp4", title="Sample")
        return res
    res = asyncio.run(run())
    assert res.status == ResolutionStatus.RESOLVED
    assert res.resolved_media is not None
    assert res.direct_media_count >= 1
    assert res.resolved_media.is_media is True
    assert res.best_confidence >= 0.7


def test_direct_mkv_resolves(media_server):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/sample.mkv", title="Sample")
    res = asyncio.run(run())
    assert res.status == ResolutionStatus.RESOLVED
    assert res.resolved_media is not None
    assert res.direct_media_count >= 1


def test_html_as_mp4_rejected(media_server):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/fake.mp4", title="X")
    res = asyncio.run(run())
    # HTML disguised as media -> INTERMEDIATE (not resolved), no media candidate.
    assert res.status != ResolutionStatus.RESOLVED
    assert res.resolved_media is None


def test_html_mp4_html_name_is_intermediate(media_server):
    """movie.mp4.html must be INTERMEDIATE, never DIRECT_MEDIA."""
    cls = classify_url(media_server + "/sample.html.mp4")
    assert cls.url_type == "INTERMEDIATE"
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/sample.html.mp4")
    res = asyncio.run(run())
    assert res.status != ResolutionStatus.RESOLVED


def test_json_rejected(media_server):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/data.json")
    res = asyncio.run(run())
    assert res.resolved_media is None
    assert res.status != ResolutionStatus.RESOLVED


def test_tiny_file_rejected(media_server):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/tiny.mp4")
    res = asyncio.run(run())
    assert res.resolved_media is None


def test_advertisement_classified_and_excluded(media_server):
    url = "https://ad.doubleclick.net/click?x=1"
    cls = classify_url(url)
    assert cls.url_type == "ADVERTISEMENT"
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=url)
    res = asyncio.run(run())
    # Advertisement is recorded but never yields a downloadable candidate.
    assert not any(n.classification == CandidateNodeType.DIRECT_MEDIA for n in res.nodes)
    assert res.resolved_media is None


@pytest.mark.parametrize(
    "scheme",
    ["javascript:alert(1)", "data:text/html,<html>", "file:///etc/passwd", "ftp://host/x"],
)
def test_invalid_schemes_rejected(scheme):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=scheme)
    res = asyncio.run(run())
    assert res.status == ResolutionStatus.INVALID
    assert res.resolved_media is None


def test_turnstile_detected(media_server):
    """A landing page containing Turnstile text must be reported as human verification."""
    url = media_server + "/verify_human"
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=url)
    res = asyncio.run(run())
    assert res.human_verification is True
    assert res.status == ResolutionStatus.HUMAN_VERIFICATION_REQUIRED
    assert res.retryable is False


def test_captcha_text_detected():
    hv = detect_human_verification("<html><body>please solve the captcha</body></html>", "https://x.com/page")
    assert hv.detected
    assert hv.provider == "captcha"
    assert hv.confidence >= 0.8


def test_turnstile_text_detected():
    hv = detect_human_verification("<div class='cf-turnstile'></div>", "https://x.com/x")
    assert hv.detected
    assert "turnstile" in hv.evidence[0]


def test_intermediate_landing_detected(media_server):
    async def run():
        r = MediaResolver()
        return await r.resolve_candidate(url=media_server + "/neutral_landing")
    res = asyncio.run(run())
    assert res.status == ResolutionStatus.INTERMEDIATE
    assert res.resolved_media is None


def test_human_in_the_loop_status_enum():
    assert ResolutionStatus.HUMAN_IN_THE_LOOP == "HUMAN_IN_THE_LOOP"
    assert ResolutionStatus.HUMAN_IN_THE_LOOP.value == "HUMAN_IN_THE_LOOP"


def test_resolve_interactive_invalid_scheme():
    async def run():
        r = MediaResolver()
        return await r.resolve_interactive("ftp://example.com/file.mp4")
    res = asyncio.run(run())
    assert res.status == ResolutionStatus.INVALID
    assert res.blocked_reason == "invalid_scheme"
    assert "rejected_scheme:ftp" in res.evidence[0]
