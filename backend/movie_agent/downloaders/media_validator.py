"""Media validator — determines whether bytes/file is actual media."""

from __future__ import annotations

import os
from pathlib import Path

from movie_agent.types import ValidationResult

# Minimum valid media size (bytes) — smaller is likely HTML/error
MIN_MEDIA_BYTES = 1024 * 10  # 10KB
HTML_MARKERS = [b"<!doctype html", b"<html", b"<head", b"<body"]

# Magic signatures: (offset, bytes, mime)
MEDIA_SIGNATURES = [
    (0, b"\x00\x00\x00", "video/mp4"),  # ftyp box placeholder, check 4-8
    (4, b"ftyp", "video/mp4"),
    (0, b"\x1a\x45\xdf\xa3", "video/mkv"),  # EBML
    (0, b"RIFF", "video/avi"),  # + AVI at 8
    (0, b"\x00\x00\x01\xba", "video/mpeg"),
    (0, b"\x00\x00\x01\xb3", "video/mpeg"),
]

def _coerce_cl(cl) -> int | None:
    if cl is None: return None
    if isinstance(cl, int): return cl
    try: return int(str(cl).strip())
    except: return None

def validate_bytes(head: bytes, content_type: str | None = None, content_length: int | str | None = None) -> ValidationResult:
    content_length = _coerce_cl(content_length)
    reasons: list[str] = []
    ct = (content_type or "").lower().strip().split(";")[0]
    is_media = False
    # Content-type signals
    if ct.startswith("video/") or ct.startswith("audio/"):
        is_media = True
        reasons.append(f"ct_media:{ct}")
    elif ct == "application/octet-stream":
        is_media = True
        reasons.append("ct_octet")
    elif ct.startswith("text/html"):
        reasons.append("ct_html")
        return ValidationResult(is_media=False, confidence=0.05, content_type=ct, content_length=content_length, reasons=reasons, rejection_reason="html_content_type")
    elif ct.startswith("application/json"):
        reasons.append("ct_json")
        return ValidationResult(is_media=False, confidence=0.05, content_type=ct, content_length=content_length, reasons=reasons, rejection_reason="json_content_type")
    elif ct:
        reasons.append(f"ct_unknown:{ct}")
    # Size
    if content_length is not None and content_length < MIN_MEDIA_BYTES:
        reasons.append(f"tiny_cl:{content_length}")
        # don't reject solely on size, but penalize
    # Head inspection
    if not head:
        reasons.append("no_bytes")
        return ValidationResult(is_media=False, confidence=0.1, content_type=ct or None, content_length=content_length, reasons=reasons, rejection_reason="no_bytes")
    low = head[:2048].lower()
    if any(m in low for m in HTML_MARKERS):
        reasons.append("html_signature")
        return ValidationResult(is_media=False, confidence=0.05, content_type=ct or None, content_length=content_length, reasons=reasons, rejection_reason="html_signature")
    # Magic
    if len(head) >= 8 and head[4:8] == b"ftyp":
        is_media = True
        reasons.append("magic_ftyp")
    elif head.startswith(b"\x1a\x45\xdf\xa3"):
        is_media = True
        reasons.append("magic_ebml")
    elif head.startswith(b"RIFF") and len(head) >= 12 and head[8:12] == b"AVI ":
        is_media = True
        reasons.append("magic_avi")
    elif not is_media and ct and ct.startswith("video/"):
        # trust CT if no html
        is_media = True
        reasons.append("ct_trusted")
    confidence = 0.9 if is_media and any("magic" in r for r in reasons) else 0.75 if is_media else 0.2
    if content_length and content_length < MIN_MEDIA_BYTES:
        confidence *= 0.5
    rejection = None if is_media else "no_media_signature"
    ext = _ext_from_ct(ct) if is_media else None
    if not ext and is_media:
        if b"ftyp" in head[:12]: ext = ".mp4"
        elif head.startswith(b"\x1a\x45"): ext = ".mkv"
    return ValidationResult(is_media=is_media, confidence=confidence, content_type=ct or None, content_length=content_length, extension=ext, magic_bytes=head[:16], reasons=reasons, rejection_reason=rejection)

def validate_file(path: str | Path, content_type: str | None = None) -> ValidationResult:
    p = Path(path)
    if not p.exists():
        return ValidationResult(is_media=False, confidence=0.0, reasons=["file_not_found"], rejection_reason="file_not_found")
    size = p.stat().st_size
    if size < MIN_MEDIA_BYTES:
        return ValidationResult(is_media=False, confidence=0.1, content_length=size, reasons=[f"file_tiny:{size}"], rejection_reason="file_tiny")
    try:
        with open(p, "rb") as f:
            head = f.read(4096)
    except Exception as e:
        return ValidationResult(is_media=False, confidence=0.0, reasons=[f"read_error:{e}"], rejection_reason="read_error")
    return validate_bytes(head, content_type=content_type, content_length=size)

def validate_content_type(ct: str | None) -> tuple[bool, str | None]:
    if not ct: return False, "no_ct"
    ctl = ct.lower().strip().split(";")[0]
    if ctl.startswith("video/") or ctl.startswith("audio/") or ctl == "application/octet-stream":
        return True, None
    if ctl.startswith("text/html"): return False, "html"
    if ctl.startswith("application/json"): return False, "json"
    return False, f"unknown:{ctl}"

def _ext_from_ct(ct: str) -> str | None:
    m = {"video/mp4":".mp4","video/x-matroska":".mkv","video/webm":".webm","video/quicktime":".mov","video/x-msvideo":".avi","audio/mpeg":".mp3"}
    return m.get(ct.lower().strip(), None)

async def range_probe(url: str, timeout: float = 10.0) -> ValidationResult:
    """Probe first 1KB via Range request to check signature without full download."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent":"Mozilla/5.0"}, follow_redirects=True) as c:
            resp = await c.get(url, headers={"Range":"bytes=0-1023"})
            head = resp.content[:2048]
            ct = resp.headers.get("content-type","")
            cl = resp.headers.get("content-length")
            try: cl_i = int(cl) if cl else None
            except: cl_i = None
            # if server ignored Range and returned html, head will be html
            return validate_bytes(head, content_type=ct, content_length=cl_i)
    except Exception as e:
        return ValidationResult(is_media=False, confidence=0.0, reasons=[f"range_error:{e}"], rejection_reason="range_error")
