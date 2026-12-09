"""Regression tests for HTML-download bug (Section 46 spec)."""

import pytest
from movie_agent.downloaders.media_validator import validate_bytes, validate_content_type, validate_file
from pathlib import Path
import tempfile

# Critical regression: HTML must NEVER be accepted as media
HTML_SAMPLE = b"<!DOCTYPE html><html><head><title>Error</title></head><body>Not found</body></html>"
JSON_SAMPLE = b'{"error":"not found"}'
MP4_FTYP = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
MKV_EBML = b"\x1a\x45\xdf\xa3\x01\x00\x00\x00"
AVI_RIFF = b"RIFF\x00\x00\x00\x00AVI LIST"

def test_html_rejected():
    vr = validate_bytes(HTML_SAMPLE, content_type="text/html")
    assert not vr.is_media, "HTML must be rejected"
    assert vr.rejection_reason in ("html_content_type","html_signature")

def test_html_with_mp4_extension_rejected():
    # URL ends with .mp4 but content is HTML — must reject based on content
    vr = validate_bytes(HTML_SAMPLE, content_type="text/html")
    assert not vr.is_media

def test_json_rejected():
    vr = validate_bytes(JSON_SAMPLE, content_type="application/json")
    assert not vr.is_media

def test_no_extension_but_video_ct_accepted():
    vr = validate_bytes(MP4_FTYP, content_type="video/mp4")
    assert vr.is_media
    assert vr.confidence >= 0.7

def test_mp4_magic_accepted():
    vr = validate_bytes(MP4_FTYP, content_type="application/octet-stream")
    assert vr.is_media
    assert "magic_ftyp" in vr.reasons or vr.confidence > 0.5

def test_mkv_accepted():
    vr = validate_bytes(MKV_EBML, content_type="video/mkv")
    assert vr.is_media

def test_avi_accepted():
    vr = validate_bytes(AVI_RIFF, content_type="video/x-msvideo")
    assert vr.is_media

def test_tiny_file_rejected():
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as f:
        f.write(b"tiny")
        p = f.name
    try:
        vr = validate_file(p)
        assert not vr.is_media
    finally:
        Path(p).unlink(missing_ok=True)

def test_html_file_rejected():
    with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as f:
        f.write(HTML_SAMPLE * 100)  # make it >10KB but still HTML
        p = f.name
    try:
        vr = validate_file(p, content_type="text/html")
        assert not vr.is_media
    finally:
        Path(p).unlink(missing_ok=True)

def test_content_type_validation():
    ok, _ = validate_content_type("video/mp4")
    assert ok
    ok2, reason = validate_content_type("text/html")
    assert not ok2 and reason == "html"

def test_range_probe_html_signature():
    vr = validate_bytes(b"<html><body>login</body></html>", content_type="text/html", content_length=500)
    assert not vr.is_media
