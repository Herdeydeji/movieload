"""Nollywood regression tests §10 — mirrors Hollywood."""

import pytest
from movie_agent.scrapers.nollywood_scraper import _parse_page_html
from movie_agent.network.url_classifier import classify_url
from movie_agent.downloaders.media_validator import validate_bytes

# Fixture: mimics newtoxic movie-grid used as Nollywood fallback
NOLLYWOOD_HTML = """
<html><body>
<div class="movie-grid">
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Anikulapo-2024.html"><div class="movie-title">Anikulapo 2024</div></a>
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Black-Book-2023.html"><div class="movie-title">Black Book 2023</div></a>
<a class="movie-item" href="https://ratedwap.com/new/1/Downloads/movie/Anikulapo-2024.html"><div class="movie-title">Anikulapo 2024</div></a>
</div>
<a href="/category/nollywood">Nollywood Category</a>
<a href="/tag/action">Tag</a>
<a href="/page/2">Next</a>
<a href="https://ad.doubleclick.net/track">Ad</a>
</body></html>
"""

# FZMovies-like HTML (owl-item etc) — hypothetical but based on scraper selectors
FZMOVIES_HTML = """
<html><body>
<ul class="owl-item">
<li><a href="/ Nollywood-Movie-1.html">Nollywood Movie 1 2023</a></li>
<li><a href="/category/nollywood">Category</a></li>
</ul>
<article><h2><a href="/Anikulapo-2024.html">Anikulapo 2024 Complete</a></h2></article>
</body></html>
"""

DETAIL_HTML = """
<html><body>
<h1>Anikulapo 2024</h1>
<div class="movie-details"><img src="poster.jpg"><p>Nollywood movie 2024</p></div>
<a href="https://ratedwap.com/new/1/27003/Full-HD-Movie/">Full-HD-Movie</a>
<a href="https://ratedwap.com/new/262105/Downloads/Anikulapo-2024.mp4.html">Download .mp4.html</a>
<a href="https://areyouhuman.net/verify">areyouhuman</a>
</body></html>
"""

def test_nollywood_movie_card_extraction():
    items = _parse_page_html(NOLLYWOOD_HTML, max_items=10)
    titles = [i["title"] for i in items]
    assert "Anikulapo 2024" in titles
    assert "Black Book 2023" in titles
    # duplicate removed
    assert len(items) == 2

def test_category_tag_filtering():
    items = _parse_page_html(NOLLYWOOD_HTML, max_items=10)
    urls = [i["url"] for i in items]
    assert not any("/category/" in u for u in urls)
    assert not any("/tag/" in u for u in urls)
    assert not any("/page/" in u for u in urls)
    assert not any("doubleclick" in u for u in urls)

def test_duplicate_removal():
    items = _parse_page_html(NOLLYWOOD_HTML, max_items=10)
    urls = [i["url"] for i in items]
    assert len(urls) == len(set(urls))

def test_fzmovies_fallback_parsing():
    # Ensure generic fallback can parse FZMovies-like structure, even if not primary
    items = _parse_page_html(FZMOVIES_HTML, max_items=10)
    # Should at least find Anikulapo article, not category
    assert any("Anikulapo" in i["title"] for i in items)
    assert not any("/category/" in i["url"] for i in items)

def test_detail_page_validation():
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(DETAIL_HTML, "html.parser")
    title = soup.select_one("h1")
    assert title and "Anikulapo" in title.get_text()
    c = classify_url("https://ratedwap.com/new/1/Downloads/movie/Anikulapo-2024.html")
    assert c.url_type in ("DETAIL","UNKNOWN","DOWNLOAD_PAGE")

def test_candidate_extraction_classification():
    urls = [
        "https://ratedwap.com/new/262105/Downloads/Anikulapo-2024.mp4.html",
        "https://pixeldrain.com/u/abc123",
        "https://ad.doubleclick.net/track",
    ]
    types = [classify_url(u).url_type for u in urls]
    # .mp4.html is NOT direct media
    assert classify_url(urls[0]).url_type != "DIRECT_MEDIA"
    assert classify_url(urls[1]).url_type == "FILE_HOST"
    assert classify_url(urls[2]).url_type == "ADVERTISEMENT"

def test_human_verification_detection():
    assert "areyouhuman" in DETAIL_HTML
    vr = validate_bytes(b"<!DOCTYPE html><html>areyouhuman verification</html>", content_type="text/html")
    assert not vr.is_media
    assert vr.rejection_reason in ("html_content_type","html_signature")

def test_html_masquerading():
    vr = validate_bytes(b"<html>Fake Video</html>", content_type="video/mp4")
    assert not vr.is_media
    assert vr.rejection_reason == "html_signature"

def test_fallback_behavior():
    from movie_agent.types import PipelineResult, ResultStatusEnum
    from movie_agent.ai.agent import decide_next_action
    # fzmovies DNS failure -> fallback to newtoxic
    r = PipelineResult(status=ResultStatusEnum.PARTIAL, blocked_stage="SOURCE_HEALTH", reason="DNS_FAILURE", retryable=True, fallback_available=True)
    d = decide_next_action(r)
    assert d["action"] == "FALLBACK_SOURCE"
    # human verification not retryable
    r2 = PipelineResult(status="PARTIAL", blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=False, completed_stages=["SEARCH","DETAIL"])
    d2 = decide_next_action(r2)
    assert d2["action"] == "REPORT_PARTIAL"
    assert d2["retryable"] == False

def test_partial_propagation_nollywood():
    from movie_agent.types import PipelineResult, StageResult
    stages = [
        StageResult(stage="CATALOG", status="PASS"),
        StageResult(stage="DETAIL", status="PASS"),
        StageResult(stage="MEDIA_RESOLUTION", status="PARTIAL", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False),
    ]
    pr = PipelineResult(status="PARTIAL", blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", completed_stages=["CATALOG","DETAIL"], stage_results=stages, candidate_count=1)
    d = pr.to_compact_dict()
    assert d["status"] == "PARTIAL"
    assert d["blocked_stage"] == "MEDIA_RESOLUTION"
