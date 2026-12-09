"""Tests for Goojara Scraper, Provider, Adapter, and Content Normalization."""

import pytest
from unittest.mock import patch, AsyncMock

from movie_agent.scrapers.goojara_scraper import _parse_page_html
from movie_agent.providers.goojara_provider import GoojaraProvider
from movie_agent.providers.base import NormalizedContent
from movie_agent.adapters.goojara import GoojaraAdapter
from movie_agent.adapters import get_adapter
from movie_agent.network.url_classifier import classify_url


SAMPLE_GOOJARA_HTML = """
<!DOCTYPE html>
<html>
<head><title>Goojara - Watch Movies Online</title></head>
<body>
<div class="dflex">
    <div class="citem">
        <a href="/watch-movie-interstellar-2014">
            <div class="thumbnail">
                <img src="https://img.goojara.to/posters/interstellar.jpg" alt="Interstellar (2014)">
            </div>
            <div class="title">Interstellar (2014)</div>
            <span class="year">2014</span>
        </a>
    </div>
    <div class="citem">
        <a href="/watch-series-stranger-things">
            <div class="thumbnail">
                <img data-src="https://img.goojara.to/posters/stranger_things.jpg" alt="Stranger Things">
            </div>
            <div class="title">Stranger Things</div>
            <span class="year">2016</span>
            <span class="episodes">Season 4</span>
        </a>
    </div>
    <div class="citem">
        <a href="/contact">
            <div class="title">Contact Us</div>
        </a>
    </div>
</div>
</body>
</html>
"""


def test_goojara_parse_page_html():
    """_parse_page_html must extract valid movies/series and filter out navigation links."""
    items = _parse_page_html(SAMPLE_GOOJARA_HTML, max_items=10)
    assert len(items) == 2

    m1 = items[0]
    assert m1["title"] == "Interstellar"
    assert "2014" in m1["year"]
    assert m1["poster"] == "https://img.goojara.to/posters/interstellar.jpg"
    assert "watch-movie-interstellar-2014" in m1["url"]

    m2 = items[1]
    assert m2["title"] == "Stranger Things"
    assert m2["poster"] == "https://img.goojara.to/posters/stranger_things.jpg"
    assert "Series" in m2["episodes"] or "Season" in m2["episodes"]


def test_goojara_url_classification():
    """classify_url must identify Goojara watch URLs as DETAIL."""
    res1 = classify_url("https://www.goojara.to/watch-movie-inception")
    assert res1.url_type == "DETAIL"

    res2 = classify_url("https://ww1.goojara.to/watch-series-breaking-bad")
    assert res2.url_type == "DETAIL"


def test_goojara_adapter_registry():
    """GoojaraAdapter must be registered in the adapter registry."""
    adapter_cls = get_adapter("19")
    assert adapter_cls is GoojaraAdapter

    adapter_by_name = get_adapter("goojara")
    assert adapter_by_name is GoojaraAdapter

    inst = adapter_cls()
    assert inst.primary_url == "https://www.goojara.to"
    assert "https://ww1.goojara.to" in inst.fallback_urls
    assert inst.capabilities["search"] is True


@pytest.mark.asyncio
async def test_goojara_provider_normalization():
    """GoojaraProvider must return standardized NormalizedContent objects."""
    provider = GoojaraProvider()
    assert provider.name == "goojara"
    assert provider.priority >= 3

    mock_items = [
        {
            "title": "Dune: Part Two",
            "url": "https://www.goojara.to/watch-movie-dune-2",
            "year": "2024",
            "episodes": "Feature Movie",
            "poster": "https://img.goojara.to/dune2.jpg",
        }
    ]

    with patch("movie_agent.providers.goojara_provider.fetch_catalog", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = mock_items
        results = await provider.search("Dune", max_items=5)

        assert len(results) == 1
        res = results[0]
        assert isinstance(res, NormalizedContent)
        assert res.title == "Dune: Part Two"
        assert res.year == "2024"
        assert res.poster == "https://img.goojara.to/dune2.jpg"
        assert res.type == "movie"

        cat_dict = res.to_catalog_dict(default_site=19)
        assert cat_dict["title"] == "Dune: Part Two"
        assert cat_dict["poster"] == "https://img.goojara.to/dune2.jpg"
        assert cat_dict["site"] == 19
