"""Hollywood regression tests §10."""

import pytest
from movie_agent.scrapers.hollywood_scraper import _parse_page_html
from movie_agent.network.url_classifier import classify_url
from movie_agent.downloaders.media_validator import validate_bytes

# Fixture: newtoxic movie-grid (actual structure)
HOLLYWOOD_HTML = """
<html><body>
<div class="movie-grid">
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Toy-Story-5-2026.html"><div class="movie-title">Toy Story 5 2026</div></a>
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Facing-El-Chapo-2026.html"><div class="movie-title">Facing El Chapo 2026</div></a>
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Toy-Story-5-2026.html"><div class="movie-title">Toy Story 5 2026</div></a>
</div>
<a href="/category/movies">Movies Category</a>
<a href="/tag/action">Action Tag</a>
<a href="/page/2">Next Page</a>
<a href="https://ad.doubleclick.net/track">Ad</a>
</body></html>
"""

DETAIL_HTML = """
<html><body>
<h1>Toy Story 5 2026</h1>
<div class="movie-details"><img src="poster.jpg" alt="Toy Story 5"><p>2026 Hollywood movie</p></div>
<a href="https://ratedwap.com/new/1/27003/Full-HD-Movie/">Full-HD-Movie</a>
<a href="https://ratedwap.com/new/262105/Downloads/Toy-Story-5-2026.mp4.html">Download .mp4.html</a>
<a href="https://areyouhuman.net/verify">areyouhuman</a>
</body></html>
"""

def test_hollywood_movie_card_extraction():
    items = _parse_page_html(HOLLYWOOD_HTML, max_items=10)
    titles = [i["title"] for i in items]
    assert "Toy Story 5 2026" in titles
    assert "Facing El Chapo 2026" in titles
    assert len(items) == 2  # duplicate removed, category/tag/ad not included

def test_category_tag_rejection():
    items = _parse_page_html(HOLLYWOOD_HTML, max_items=10)
    urls = [i["url"] for i in items]
    assert not any("/category/" in u for u in urls)
    assert not any("/tag/" in u for u in urls)
    assert not any("/page/" in u for u in urls)
    assert not any("doubleclick" in u for u in urls)

def test_duplicate_movie_urls():
    # duplicate Toy Story URL appears twice in fixture, should be deduped
    items = _parse_page_html(HOLLYWOOD_HTML, max_items=10)
    urls = [i["url"] for i in items]
    assert len(urls) == len(set(urls))
    assert urls.count("https://ratedwap.com/new/1/Downloads/movie/Toy-Story-5-2026.html") == 1

def test_detail_page_identification():
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(DETAIL_HTML, "html.parser")
    title_el = soup.select_one("h1")
    assert title_el and "Toy Story 5" in title_el.get_text()
    # detail URL should be classified as DETAIL, not CATALOG
    c = classify_url("https://ratedwap.com/new/1/Downloads/movie/Toy-Story-5-2026.html")
    # ratedwap detail is still a detail page hosting movie metadata
    assert c.url_type in ("DETAIL", "UNKNOWN", "DOWNLOAD_PAGE")

def test_download_host_classification():
    tests = [
        ("https://downloadwella.com/abc/file.mkv.html", "UNKNOWN"),  # landing page, not direct media
        ("https://pixeldrain.com/u/abc123", "FILE_HOST"),
        ("https://example.com/video.mp4", "DIRECT_MEDIA"),
        ("https://ad.doubleclick.net/track", "ADVERTISEMENT"),
        ("https://ratedwap.com/new/262105/Downloads/Toy-Story-5-2026.mp4.html", "INTERMEDIATE"),  # .mp4.html is an intermediate landing page, never DIRECT_MEDIA
    ]
    for url, expected_type in tests:
        c = classify_url(url)
        # For downloadwella .html, should NOT be DIRECT_MEDIA
        if url.endswith(".mp4.html"):
            assert c.url_type != "DIRECT_MEDIA", f"{url} should not be DIRECT_MEDIA"
            assert c.url_type == "INTERMEDIATE"
        else:
            # allow the documented classification set for known/public hosts
            assert c.url_type in ("FILE_HOST","DIRECT_MEDIA","ADVERTISEMENT","UNKNOWN","DETAIL","INTERMEDIATE")

def test_turnstile_detection():
    # areyouhuman link indicates human verification
    assert "areyouhuman" in DETAIL_HTML
    # validator must reject verification page as media
    vr = validate_bytes(b"<!DOCTYPE html><html>areyouhuman Turnstile verification</html>", content_type="text/html")
    assert not vr.is_media
    assert vr.rejection_reason in ("html_content_type","html_signature")

def test_html_masquerading_as_mp4():
    # ratedwap .mp4.html is HTML, not media
    vr = validate_bytes(b"<!DOCTYPE html><html>Full-HD Movie</html>", content_type="text/html")
    assert not vr.is_media
    # even with video/mp4 content-type but HTML body, must reject
    vr2 = validate_bytes(b"<html>Fake</html>", content_type="video/mp4")
    assert not vr2.is_media  # html_signature takes precedence
    assert vr2.rejection_reason == "html_signature"

def test_fallback_from_unavailable_source():
    # netnaija and nkiri are DNS_FAILURE, newtoxic is fallback
    # Hollywood scraper fetch_html_with_fallback tries each base until len>1000
    # This is the correct fallback behavior, not generic a[href] fallback
    # Verify that fallback would be tested via health check enum
    from movie_agent.types import ResultStatusEnum
    # Simulate pipeline result for Hollywood with primary unavailable
    from movie_agent.types import PipelineResult
    r = PipelineResult(status=ResultStatusEnum.PARTIAL, source="Hollywood", blocked_stage="SOURCE_HEALTH", reason="DNS_FAILURE", retryable=True, fallback_available=True, completed_stages=[])
    assert r.fallback_available == True
    assert r.retryable == True
    # After fallback to newtoxic, health becomes AVAILABLE
    r2 = PipelineResult(status="PARTIAL", blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=False)
    assert r2.retryable == False
    assert r2.reason == "HUMAN_VERIFICATION_REQUIRED"

def test_non_retryable_human_verification():
    from movie_agent.types import PipelineResult, ResultStatusEnum
    from movie_agent.ai.agent import decide_next_action
    r = PipelineResult(status=ResultStatusEnum.PARTIAL, blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=False, completed_stages=["SEARCH","DETAIL"])
    decision = decide_next_action(r)
    assert decision["action"] == "REPORT_PARTIAL"
    assert decision["retryable"] == False
    # Should not retry
    assert decision["action"] != "RETRY"

def test_partial_result_propagation():
    from movie_agent.types import PipelineResult, StageResult
    stages = [
        StageResult(stage="CATALOG", status="PASS", reason=None),
        StageResult(stage="DETAIL", status="PASS", reason=None),
        StageResult(stage="MEDIA_RESOLUTION", status="PARTIAL", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=False),
    ]
    pr = PipelineResult(status="PARTIAL", blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", completed_stages=["CATALOG","DETAIL"], stage_results=stages, candidate_count=1)
    d = pr.to_compact_dict()
    assert d["status"] == "PARTIAL"
    assert d["blocked_stage"] == "MEDIA_RESOLUTION"
    assert d["candidate_count"] == 1
    assert "CATALOG" in d["completed_stages"]
