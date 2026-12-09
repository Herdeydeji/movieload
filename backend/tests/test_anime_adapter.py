"""Anime regression tests per hardening spec §5."""

import pytest
from movie_agent.adapters.anime import AnimeAdapter

adapter = AnimeAdapter()

def test_normal_detail_page():
    html = """
    <html><body>
    <h1>Naruto Shippuden</h1>
    <a href="https://anizone.to/anime/naruto/episode/1">Episode 1</a>
    <a href="https://anizone.to/anime/naruto/episode/2">Episode 2</a>
    <a href="https://anizone.to/anime/naruto/watch/3">Watch Episode 3</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Naruto", "https://anizone.to/anime/naruto")
    assert len(eps) == 3
    assert eps[0].episode == 1 and eps[1].episode == 2 and eps[2].episode == 3
    assert all(e.series_title == "Naruto" for e in eps)

def test_multiple_episode_representations():
    html = """
    <html><body>
    <h1>Test</h1>
    <a href="https://anizone.to/anime/test/episode/1">Episode 1</a>
    <a href="https://anizone.to/anime/test/episode/2">Episode 01</a>
    <a href="https://anizone.to/anime/test/3">E1</a>
    <a href="https://anizone.to/anime/test/4">EP01</a>
    <a href="https://anizone.to/anime/test/5">Episode 001</a>
    <a href="https://anizone.to/anime/test/6">S01E01</a>
    <a href="https://anizone.to/anime/test/7">1</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Test", "https://anizone.to/anime/test")
    # Each valid representation should produce an episode, deduped by URL not by number
    # All 7 have distinct URLs, so 7 episodes, each normalized to numeric
    assert len(eps) == 7
    # Check normalization: S01E01 -> season 1 episode 1
    s01e01 = [e for e in eps if "S01E01" in e.title]
    assert s01e01[0].season == 1 and s01e01[0].episode == 1

def test_duplicate_urls():
    html = """
    <html><body>
    <h1>DupTest</h1>
    <a href="https://anizone.to/anime/dup/episode/1">Episode 1</a>
    <a href="https://anizone.to/anime/dup/episode/1/">Episode 1</a>
    <a href="https://anizone.to/anime/dup/episode/1?foo=bar">Episode 1</a>
    <a href="https://anizone.to/anime/dup/episode/1#section">Episode 1</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "DupTest", "https://anizone.to/anime/dup")
    assert len(eps) == 1, f"duplicates should collapse to 1, got {len(eps)}"
    assert eps[0].episode == 1

def test_single_double_digit_ordering():
    html = """
    <html><body>
    <h1>Order</h1>
    <a href="https://anizone.to/anime/order/episode/10">Episode 10</a>
    <a href="https://anizone.to/anime/order/episode/2">Episode 2</a>
    <a href="https://anizone.to/anime/order/episode/1">Episode 1</a>
    <a href="https://anizone.to/anime/order/episode/11">Episode 11</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Order", "https://anizone.to/anime/order")
    nums = [e.episode for e in eps]
    assert nums == [1,2,10,11], f"numeric ordering failed: {nums}"

def test_missing_episode_number_conservative():
    html = """
    <html><body>
    <h1>Missing</h1>
    <a href="https://anizone.to/anime/missing/episode/5">Episode 5</a>
    <a href="https://anizone.to/anime/missing/info">About</a>
    <a href="https://anizone.to/anime/missing/episode/unknown">Watch Now</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Missing", "https://anizone.to/anime/missing")
    # Only episode 5 should be extracted; About and unknown without number should be skipped
    assert len(eps) == 1
    assert eps[0].episode == 5

def test_advertisement_rejected():
    html = """
    <html><body>
    <h1>Ads</h1>
    <a href="https://anizone.to/anime/ads/episode/1">Episode 1</a>
    <a href="https://popads.net/click">PopAds</a>
    <a href="https://ad.doubleclick.net/track">Ad</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Ads", "https://anizone.to/anime/ads")
    assert len(eps) == 1
    assert eps[0].episode == 1

def test_category_tag_rejected():
    html = """
    <html><body>
    <h1>Tags</h1>
    <a href="https://anizone.to/tag/comedy">comedy</a>
    <a href="https://anizone.to/genre/action">action</a>
    <a href="https://anizone.to/anime/tags/episode/1">Episode 1</a>
    <a href="https://anizone.to/category/anime">Category</a>
    </body></html>
    """
    eps = adapter._parse_episodes_from_html(html, "Tags", "https://anizone.to/anime/tags")
    # tag/genre/category links must be rejected, only episode/1 valid
    assert len(eps) == 1
    assert eps[0].episode == 1
