"""Phase 6 — Media host resolver tests (offline via patched validation)."""

import asyncio
from unittest.mock import patch

import pytest

from movie_agent.media_hosts import (
    PixeldrainResolver,
    GoogleDriveResolver,
    MegaResolver,
    HubCloudResolver,
    KwikResolver,
    DownloadWellaResolver,
)
from movie_agent.media.resolution_result import ResolutionStatus, CandidateNodeType
from movie_agent.media_hosts import _http as httplib
from movie_agent.types import ValidationResult


def _make_vr(is_media, ct="video/mp4", cl=20_000_000):
    return ValidationResult(
        is_media=is_media,
        confidence=0.9 if is_media else 0.1,
        content_type=ct,
        content_length=cl,
        extension=".mp4",
        reasons=["magic_ftyp"] if is_media else ["html_signature"],
        rejection_reason=None if is_media else "html_signature",
    )


def _fake_validate(is_media, final_url, status="RESOLVED"):
    async def fake(url, timeout=15.0):
        if status == "HV":
            return False, None, final_url, "HUMAN_VERIFICATION"
        return is_media, _make_vr(is_media, cl=20_000_000), final_url, None
    return fake


def test_pixeldrain_supports_and_id():
    r = PixeldrainResolver()
    assert r.supports("https://pixeldrain.com/u/AbC123")
    assert not r.supports("https://example.com/x")


def test_pixeldrain_resolves_direct(monkeypatch):
    r = PixeldrainResolver()
    with patch.object(httplib, "validate_url_as_media", _fake_validate(True, "https://pixeldrain.com/api/file/AbC123?download")):
        res = asyncio.run(r.resolve("https://pixeldrain.com/u/AbC123", type("_C", (), {})()))
    assert res.status == ResolutionStatus.RESOLVED
    assert res.direct_media_count >= 1


def test_pixeldrain_no_id_unsupported():
    r = PixeldrainResolver()
    # A URL with no file-id path segment at all (root) cannot be resolved.
    res = asyncio.run(r.resolve("https://pixeldrain.com/", type("_C", (), {})()))
    assert res.status == ResolutionStatus.UNSUPPORTED


def test_gdrive_supports():
    r = GoogleDriveResolver()
    assert r.supports("https://drive.google.com/file/d/XYZ/view")
    assert r.supports("https://drive.google.com/uc?id=XYZ")


def test_gdrive_html_interstitial_is_intermediate(monkeypatch):
    r = GoogleDriveResolver()
    with patch.object(httplib, "validate_url_as_media", _fake_validate(False, "https://drive.google.com/uc?export=download&id=XYZ")):
        res = asyncio.run(r.resolve("https://drive.google.com/file/d/XYZ/view", type("_C", (), {})()))
    assert res.status == ResolutionStatus.INTERMEDIATE
    assert "gdrive_html_interstitial_not_media" in res.evidence


def test_gdrive_direct_media_resolves(monkeypatch):
    r = GoogleDriveResolver()
    with patch.object(httplib, "validate_url_as_media", _fake_validate(True, "https://drive.google.com/uc?export=download&id=XYZ")):
        res = asyncio.run(r.resolve("https://drive.google.com/file/d/XYZ/view", type("_C", (), {})()))
    assert res.status == ResolutionStatus.RESOLVED


def test_mega_unsupported():
    r = MegaResolver()
    assert r.supports("https://mega.nz/file/abc")
    res = asyncio.run(r.resolve("https://mega.nz/file/abc", type("_C", (), {})()))
    assert res.status == ResolutionStatus.UNSUPPORTED
    assert res.retryable is False


def test_hubcloud_kwik_downloadwella_support():
    assert HubCloudResolver().supports("https://hubcloud.to/x")
    assert KwikResolver().supports("https://kwik.si/x")
    assert DownloadWellaResolver().supports("https://downloadwella.com/x")


def test_intermediate_host_html_landing(monkeypatch):
    for cls in (HubCloudResolver, KwikResolver, DownloadWellaResolver):
        r = cls()
        with patch.object(httplib, "validate_url_as_media", _fake_validate(False, "https://x/host/page")):
            res = asyncio.run(r.resolve("https://x/host/page", type("_C", (), {})()))
        assert res.status == ResolutionStatus.INTERMEDIATE


def test_host_resolver_human_verification(monkeypatch):
    r = DownloadWellaResolver()
    with patch.object(httplib, "validate_url_as_media", _fake_validate(False, "https://downloadwella.com/x", status="HV")):
        res = asyncio.run(r.resolve("https://downloadwella.com/x", type("_C", (), {})()))
    assert res.status == ResolutionStatus.HUMAN_VERIFICATION_REQUIRED
    assert res.retryable is False
