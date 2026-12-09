"""Phase 5 — Deterministic E2E: Download Manager + HTML-as-Media Protection.

These tests exercise the real orchestration path
  resolve -> classify -> media validate -> aria2c download -> file validate
using the authorized local media server (AGENTS.md §30/§5). They guarantee a
FILE_VALIDATED result under our own control and prove the critical invariant:
an HTML document served as `.mp4`/`.mkv` is never reported as successful media.
"""

import os
import asyncio
from pathlib import Path

import pytest

from movie_agent.types import ResolvedMedia, DownloadJob
from movie_agent.downloaders.downloader import download_sync, _build_cmd
from movie_agent.downloaders.media_validator import (
    validate_bytes,
    validate_file,
    range_probe,
)
from movie_agent.network.url_classifier import classify_url, resolve_redirects


DOWNLOADS = Path(__file__).resolve().parent.parent / "downloads" / "phase5"


def _clean(folder: str):
    target = DOWNLOADS / folder
    if target.exists():
        for p in target.iterdir():
            try:
                if p.is_file():
                    p.unlink()
            except Exception:
                pass
    return target


# ---------------------------------------------------------------------------
# Section: HTML-as-Media protection (CRITICAL regression)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path,name",
    [
        ("/fake.mp4", "html_as_mp4"),
        ("/fake.mkv", "html_as_mkv"),
        ("/fake.mp4.html", "html_dot_mp4_html"),
    ],
)
def test_html_as_media_rejected_and_deleted(media_server, path, name):
    """HTML served under a media name must NOT become a successful download."""
    target = _clean(name)
    url = media_server + path
    media = ResolvedMedia(
        original_url=url, final_url=url, is_media=True, confidence=0.9
    )
    res = download_sync(media, destination=str(DOWNLOADS), folder_name=name)
    # The system must report failure on HTML content.
    assert res.success is False, "HTML must never be reported as successful media"
    assert res.file_valid is False
    # Any HTML file produced must be deleted by post-download validation.
    html_files = [
        p
        for p in target.iterdir()
        if p.is_file() and b"<html" in (p.read_bytes()[:2048].lower())
    ]
    assert not html_files, "invalid HTML file must be deleted, not left on disk"


def test_real_mp4_downloaded_and_validated(media_server):
    """Real MP4 magic bytes -> accepted -> downloaded -> FILE_VALIDATED."""
    name = "real_mp4"
    target = _clean(name)
    url = media_server + "/sample.mp4"
    media = ResolvedMedia(
        original_url=url,
        final_url=url,
        content_type="video/mp4",
        is_media=True,
        confidence=0.95,
    )
    res = download_sync(media, destination=str(DOWNLOADS), folder_name=name)
    assert res.success is True, res.error
    assert res.file_valid is True
    assert Path(res.file_path).exists()
    assert Path(res.file_path).stat().st_size >= 1024 * 10
    # Re-validate the on-disk file independently.
    vr = validate_file(res.file_path)
    assert vr.is_media is True
    assert "magic_ftyp" in vr.reasons


def test_real_mkv_downloaded_and_validated(media_server):
    """Real MKV (EBML) magic bytes -> accepted -> downloaded -> FILE_VALIDATED."""
    name = "real_mkv"
    target = _clean(name)
    url = media_server + "/sample.mkv"
    media = ResolvedMedia(
        original_url=url,
        final_url=url,
        content_type="video/x-matroska",
        is_media=True,
        confidence=0.95,
    )
    res = download_sync(media, destination=str(DOWNLOADS), folder_name=name)
    assert res.success is True, res.error
    assert res.file_valid is True
    vr = validate_file(res.file_path)
    assert vr.is_media is True


def test_tiny_file_rejected(media_server):
    """A file smaller than MIN_MEDIA_SIZE is rejected and removed."""
    name = "tiny_file"
    _clean(name)
    url = media_server + "/tiny.mp4"
    media = ResolvedMedia(original_url=url, final_url=url, is_media=True, confidence=0.9)
    res = download_sync(media, destination=str(DOWNLOADS), folder_name=name)
    assert res.success is False
    assert res.file_valid is False


@pytest.mark.parametrize("path", ["/data.json"])
def test_json_content_rejected(media_server, path):
    """JSON responses must be rejected by media validation."""
    url = media_server + path
    async def probe():
        return await range_probe(url)
    vr = asyncio.run(probe())
    assert vr.is_media is False
    assert vr.rejection_reason in ("json_content_type", "no_media_signature") or not vr.is_media


# ---------------------------------------------------------------------------
# Section: URL classification & scheme guards
# ---------------------------------------------------------------------------


def test_bad_scheme_rejected_by_downloader(media_server):
    """javascript:/data:/file: schemes must never reach aria2c."""
    name = "bad_scheme"
    _clean(name)
    media = ResolvedMedia(original_url="javascript:alert(1)", final_url="javascript:alert(1)", is_media=True)
    res = download_sync(media, destination=str(DOWNLOADS), folder_name=name)
    assert res.success is False
    assert "rejected_scheme" in (res.error or "")


def test_advertisement_classified_and_filtered():
    cls = classify_url("https://doubleclick.net/click?x=1")
    assert cls.url_type == "ADVERTISEMENT"


def test_direct_media_classified():
    cls = classify_url("https://host.com/path/video.mp4")
    assert cls.url_type == "DIRECT_MEDIA"


@pytest.mark.asyncio
async def test_redirect_loop_protection(media_server):
    """Redirect loops must not hang; resolver caps at MAX_REDIRECTS and returns."""
    import time as _t
    start = _t.time()
    final, chain, headers = await resolve_redirects(
        media_server + "/loop1", max_redirects=10
    )
    elapsed = _t.time() - start
    # Must terminate quickly (no infinite loop) and report a final URL.
    assert elapsed < 5.0
    assert isinstance(final, str) and final


# ---------------------------------------------------------------------------
# Section: aria2c invocation shape (no shell)
# ---------------------------------------------------------------------------


def test_aria2c_invoked_via_arg_array():
    """download_sync must call aria2c via an argument array, not a shell string."""
    captured = {}

    import movie_agent.downloaders.downloader as dlmod

    real_run = dlmod.subprocess.run

    def fake_run(cmd, *a, **k):
        captured["cmd"] = cmd
        # Return a harmless "no file" result so we don't actually download.
        class R:
            returncode = 0
            stderr = ""
        return R()

    dlmod.subprocess.run = fake_run
    try:
        from movie_agent.types import ResolvedMedia
        media = ResolvedMedia(original_url="http://127.0.0.1/none.mp4", final_url="http://127.0.0.1/none.mp4", is_media=True)
        dlmod.download_sync(media, destination=str(DOWNLOADS), folder_name="invoke_check")
    finally:
        dlmod.subprocess.run = real_run

    assert isinstance(captured["cmd"], list), "aria2c must be invoked via arg list"
    assert captured["cmd"][0].endswith("aria2c")
    flat = " ".join(captured["cmd"])
    assert ";" not in flat and "|" not in flat and "&" not in flat


# ---------------------------------------------------------------------------
# Section: Episode sequencing, natural sorting, and sequence integrity
# ---------------------------------------------------------------------------


def test_extract_episode_num_various_formats():
    from movie import extract_episode_num
    assert extract_episode_num("https://example.com/s01e01.mkv", "Episode 1") == 1
    assert extract_episode_num("https://example.com/Show.S02E24.mkv", "Show S02E24") == 24
    assert extract_episode_num("https://example.com/Show_ep_05.mp4", "") == 5
    assert extract_episode_num("https://example.com/Show_Episode_12.mp4", "") == 12
    assert extract_episode_num("https://anizone.to/anime/abc123/1", "Start Watching") == 1
    assert extract_episode_num("https://anizone.to/anime/abc123/12", "Episode 12") == 12
    assert extract_episode_num("https://downloadwella.com/xyz/Veil.of.Shadows.S01E09.mkv.html", "Download Episode") == 9


def test_sort_and_verify_episodes():
    from movie import sort_and_verify_episodes
    unordered = [
        {"href": "https://example.com/Show.S01E24.mkv", "text": "Episode 24"},
        {"href": "https://example.com/Show.S01E02.mkv", "text": "Episode 2"},
        {"href": "https://example.com/Show.S01E01.mkv", "text": "Episode 1"},
        {"href": "https://example.com/Show.S01E03.mkv", "text": "Episode 3"},
    ]
    sorted_items, ep_nums, missing = sort_and_verify_episodes(unordered)
    assert ep_nums == [1, 2, 3, 24]
    assert sorted_items[0]["episode_num"] == 1
    assert sorted_items[1]["episode_num"] == 2
    assert sorted_items[2]["episode_num"] == 3
    assert sorted_items[3]["episode_num"] == 24
    assert 4 in missing and 23 in missing and len(missing) == 20

    duplicates = [
        {"href": "http://example.com/Show.S01E01.mkv", "text": "Episode 1"},
        {"href": "https://example.com/Show.S01E01.mkv", "text": "Episode 1 Mirror"},
        {"href": "https://example.com/Show.S01E02.mkv", "text": "Episode 2"},
    ]
    sorted_items, ep_nums, missing = sort_and_verify_episodes(duplicates)
    assert len(sorted_items) == 2
    assert ep_nums == [1, 2]
    assert missing == []

