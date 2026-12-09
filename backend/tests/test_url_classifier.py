from movie_agent.network.url_classifier import classify_url, score_candidate
from movie_agent.types import DownloadCandidate

def test_direct_media():
    c = classify_url("https://example.com/video.mp4")
    assert c.url_type == "DIRECT_MEDIA"

def test_ad():
    c = classify_url("https://ad.doubleclick.net/track")
    assert c.url_type == "ADVERTISEMENT"

def test_file_host():
    c = classify_url("https://pixeldrain.com/u/abc")
    assert c.url_type == "FILE_HOST"

def test_unknown():
    c = classify_url("https://thenkiri.com/drama/xyz")
    assert c.url_type in ("DETAIL","UNKNOWN","CATALOG")

def test_score_video_ct():
    cand = DownloadCandidate(url="https://pixeldrain.com/u/123", source_url="https://thenkiri.com/x", host="pixeldrain.com", content_type="video/mp4", extension=".mp4", content_length=50_000_00)
    sc = score_candidate(cand)
    assert sc.score > 0.6
    assert any("video_ct" in p for p in sc.positive)

def test_score_html_rejected():
    cand = DownloadCandidate(url="https://example.com/page.html", source_url="https://thenkiri.com/x", host="example.com", content_type="text/html", extension=".html", content_length=2000)
    sc = score_candidate(cand)
    assert sc.score < 0.6
    assert "html_ct" in sc.negative
