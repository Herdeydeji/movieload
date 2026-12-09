"""Phase 6 — Human-verification detector tests (offline)."""

from movie_agent.media.detectors import (
    detect_human_verification,
    detect_intermediate_page,
    is_html_bytes,
    HumanVerificationDetection,
)


def test_turnstile_url():
    hv = detect_human_verification(None, "https://host.com/verify?turnstile=1")
    assert hv.detected
    assert hv.confidence >= 0.8


def test_areyouhuman_content():
    hv = detect_human_verification("<div>areyouhuman check</div>", "https://host.com/x")
    assert hv.detected
    assert "areyouhuman" in hv.evidence[0]


def test_cloudflare_challenge():
    hv = detect_human_verification("<title>Just a moment...</title><p>Checking your browser</p>", "https://host.com/x")
    assert hv.detected


def test_recaptcha():
    hv = detect_human_verification('<div class="g-recaptcha"></div>', "https://host.com/x")
    assert hv.detected
    assert hv.provider == "recaptcha"


def test_verify_you_are_human():
    hv = detect_human_verification("Please verify you are human to continue", "https://host.com/x")
    assert hv.detected


def test_no_false_positive():
    hv = detect_human_verification("<html><body>Welcome to our movie site</body></html>", "https://host.com/movie")
    assert not hv.detected


def test_detect_intermediate_html():
    assert detect_intermediate_page("<html><body>click to download</body></html>", "text/html")
    assert not detect_intermediate_page("ftyp mp4 data", "video/mp4")


def test_is_html_bytes():
    assert is_html_bytes(b"<!DOCTYPE html><html>")
    assert not is_html_bytes(b"\x00\x00\x00\x18ftypmp42")
