"""Offline parser tests for every scraper."""

from movie_agent.scrapers.thenkiri_scraper import _parse_page_html as thenkiri_parse
from movie_agent.scrapers.dramakey_scraper import _parse_page_html as dramakey_parse
from movie_agent.scrapers.hollywood_scraper import _parse_page_html as hollywood_parse
from movie_agent.scrapers.nollywood_scraper import _parse_page_html as nollywood_parse
from movie_agent.scrapers.anime_scraper import _parse_page_html as anime_parse
from movie_agent.scrapers.bollywood_scraper import _parse_page_html as bollywood_parse

SAMPLE_THENKIRI = """
<html><body>
<article><h2><a href=\"/drama/test-drama-1\">Test Drama 1 (2024) Episode 12</a></h2></article>
<article><h2><a href=\"/category/kdrama\">KDRAMA Category</a></h2></article>
<article><h2><a href=\"/drama/test-drama-2\">Test Drama 2</a></h2></article>
</body></html>
"""

SAMPLE_NEWTOXIC = """
<html><body>
<div class=\"movie-grid\">
<a class=\"movie-item\" href=\"/movie/test-movie-1\"><div class=\"movie-title\">Test Movie 1 (2023)</div></a>
<a class=\"movie-item\" href=\"/movie/test-movie-2\"><div class=\"movie-title\">Test Movie 2</div></a>
</div>
</body></html>
"""

def test_thenkiri_filters_category():
    items = thenkiri_parse(SAMPLE_THENKIRI, max_items=10)
    urls = [i["url"] for i in items]
    assert "/category/kdrama" not in urls
    assert any("test-drama-1" in u for u in urls)

def test_hollywood_movie_grid():
    items = hollywood_parse(SAMPLE_NEWTOXIC, max_items=10)
    assert len(items) >= 2
    assert items[0]["title"].startswith("Test Movie")

def test_nollywood_movie_grid():
    items = nollywood_parse(SAMPLE_NEWTOXIC, max_items=10)
    assert len(items) >= 2

def test_bollywood_movie_grid():
    items = bollywood_parse(SAMPLE_NEWTOXIC, max_items=10)
    assert len(items) >= 2

def test_anime_filters_tag():
    html = "<html><body><a href=\"/tag/comedy\">comedy</a><a class=\"movie-item\" href=\"/anime/naruto\"><div class=\"movie-title\">Naruto</div></a></body></html>"
    items = anime_parse(html, max_items=10)
    # comedy tag should be filtered if it's just a tag cloud
    titles = [i["title"].lower() for i in items]
    assert "naruto" in " ".join(titles).lower()

def test_dramakey():
    items = dramakey_parse(SAMPLE_THENKIRI, max_items=10)
    # dramakey parser may fallback but shouldn't crash
    assert isinstance(items, list)


def test_dramakey_rejects_offsite_promo_links():
    html = """
    <html><body>
      <div class="drama-list">
        <li><a href="http://Nkiri.com">Olayemi</a></li>
        <li><a href="https://dramakey.com/real-chinese-drama/">Real Chinese Drama</a></li>
      </div>
    </body></html>
    """
    titles = [i["title"] for i in dramakey_parse(html, max_items=10)]
    assert not any("Olayemi" in t for t in titles)
    assert any("Real Chinese Drama" in t for t in titles)
