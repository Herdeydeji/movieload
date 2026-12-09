"""End-to-end regression: HTML must never be reported as successful download."""

import tempfile, os
from pathlib import Path
from movie_agent.downloaders.media_validator import validate_bytes, validate_file
from movie_agent.types import ResolvedMedia
from unittest.mock import patch, MagicMock

HTML = b"<!DOCTYPE html><html><head></head><body>Error 404</body></html>" * 200  # >10KB but still html
MP4_HEAD = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00" + b"\x00"*5000

def test_pre_validation_rejects_html_with_mp4_ext():
    # URL ends .mp4 but content is html -> must reject
    vr = validate_bytes(HTML[:2048], content_type="text/html", content_length=len(HTML))
    assert not vr.is_media, "HTML with text/html must be rejected even if URL is .mp4"

def test_pre_validation_accepts_mp4_without_ext():
    vr = validate_bytes(MP4_HEAD, content_type="video/mp4")
    assert vr.is_media
    assert vr.confidence > 0.6

def test_post_validation_deletes_html_file(tmp_path=None):
    # Simulate file written by aria2c that is actually HTML
    import tempfile
    d = Path(tempfile.mkdtemp())
    f = d / "movie.mp4"
    f.write_bytes(HTML)
    vr = validate_file(f)
    assert not vr.is_media
    # ensure our downloader would delete it
    # mimic post-validation loop
    assert vr.rejection_reason in ("html_signature","html_content_type","file_tiny","html_signature")
    f.unlink(missing_ok=True)
    d.rmdir()

def test_download_sync_no_false_success_on_html():
    # Mock subprocess to create an HTML file, then ensure download_sync reports failure
    from movie_agent.downloaders.downloader import download_sync
    import tempfile
    base = Path(tempfile.mkdtemp())
    dest = base / "downloads"
    dest.mkdir()
    html_file = dest / "TestMovie" / "video.mp4"
    # We will patch subprocess.run to create HTML file instead of actually invoking aria2c
    def fake_run(cmd, capture_output=True, text=True, timeout=None):
        out_dir = Path(cmd[cmd.index("-d")+1])
        out_dir.mkdir(parents=True, exist_ok=True)
        # aria2c would create a file based on URL; we simulate HTML
        # Find list file and read url, then create a dummy
        list_file = Path(cmd[cmd.index("-i")+1])
        # create a file that looks like mp4 but is html
        target = out_dir / "fake_video.mp4"
        target.write_bytes(HTML)
        m = MagicMock()
        m.returncode = 0
        m.stdout = ""
        m.stderr = ""
        return m

    rm = ResolvedMedia(original_url="https://example.com/video.mp4", final_url="https://example.com/video.mp4", content_type="video/mp4", is_media=True, confidence=0.9)
    with patch("movie_agent.downloaders.downloader.subprocess.run", side_effect=fake_run):
        # Need to ensure we create the list file path expected
        # download_sync will write list file to dest/TestMovie/episodes.txt
        result = download_sync(rm, destination=str(dest), folder_name="TestMovie")
        # Should report failure because file is HTML
        assert not result.success, f"HTML file should not be reported success, got {result}"
        assert "validation" in result.error.lower() or "html" in result.error.lower() or "failed" in result.error.lower()
        # File should be deleted
        remaining = list((dest / "TestMovie").glob("*.mp4")) if (dest / "TestMovie").exists() else []
        assert len(remaining) == 0, "HTML file should be deleted"

def test_javascript_scheme_rejected():
    from movie_agent.downloaders.downloader import download_sync
    rm = ResolvedMedia(original_url="javascript:alert(1)", final_url="javascript:alert(1)", is_media=False)
    res = download_sync(rm, destination=tempfile.gettempdir(), folder_name="TmpTestJS")
    assert not res.success
    assert "scheme" in res.error.lower()

def test_tiny_file_rejected():
    import tempfile
    d = Path(tempfile.mkdtemp())
    f = d / "tiny.mp4"
    f.write_bytes(b"tiny")
    vr = validate_file(f)
    assert not vr.is_media
    f.unlink(); d.rmdir()
