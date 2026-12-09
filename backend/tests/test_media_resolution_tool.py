"""Phase 6 — resolve_media AI tool contract tests."""

import asyncio

from movie_agent.ai.tools import resolve_media, TOOL_DISPATCH
from movie_agent.media.resolution_result import ResolutionStatus


def test_resolve_media_in_dispatch():
    assert "resolve_media" in TOOL_DISPATCH


def test_resolve_media_tool_compact_and_gated(media_server):
    """Tool returns compact JSON and only reports success when media resolved."""
    res = asyncio.run(resolve_media(media_server + "/sample.mp4", title="Sample"))
    assert res["success"] is True
    assert res["result"]["status"] == ResolutionStatus.RESOLVED.value
    # No raw HTML in output
    blob = str(res)
    assert "<html" not in blob.lower()
    assert "<!doctype" not in blob.lower()


def test_resolve_media_tool_no_false_success_on_html(media_server):
    res = asyncio.run(resolve_media(media_server + "/fake.mp4", title="X"))
    assert res["success"] is False
    assert res["result"]["status"] != ResolutionStatus.RESOLVED.value


def test_resolve_media_tool_human_verification(media_server):
    res = asyncio.run(resolve_media(media_server + "/verify_human", title="X"))
    assert res["success"] is False
    assert res["result"]["human_verification"] is True
    assert res["result"]["retryable"] is False


def test_resolve_media_tool_invalid_scheme():
    res = asyncio.run(resolve_media("javascript:alert(1)"))
    assert res["success"] is False
