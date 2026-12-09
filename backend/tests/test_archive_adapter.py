"""Unit tests for ArchiveAdapter and archive_scraper."""
import asyncio
import pytest

from movie_agent.scrapers.archive_scraper import _parse_search_response, fetch_catalog, OPEN_MEDIA_CATALOG
from movie_agent.adapters.archive_adapter import ArchiveAdapter
from movie_agent.types import DownloadCandidate


def test_parse_search_response():
    results = _parse_search_response(OPEN_MEDIA_CATALOG, max_items=2, query="hollywood")
    assert len(results) <= 2
    assert all("hollywood" in r["genre"] or "hollywood" in r["title"].lower() for r in results)


def test_fetch_catalog_all_genres():
    results = asyncio.run(fetch_catalog("7", max_items=10))
    genres = {r["genre"] for r in results}
    assert "hollywood" in genres
    assert "bollywood" in genres
    assert "nollywood" in genres
    assert "anime" in genres
    assert "kdrama" in genres
    assert "cdrama" in genres


def test_archive_adapter_contract():
    adapter = ArchiveAdapter()
    assert adapter.source_key == "7"
    assert adapter.capabilities.catalog
    assert adapter.capabilities.search

    h = asyncio.run(adapter.health_check())
    assert h.status == "AVAILABLE"

    cat = asyncio.run(adapter.get_catalog())
    assert len(cat) >= 6

    details = asyncio.run(adapter.get_details(cat[0]["url"]))
    assert details is not None
    assert details["title"]

    eps = asyncio.run(adapter.get_episodes(cat[0]["url"]))
    assert len(eps) >= 1

    cands = asyncio.run(adapter.get_download_candidates(eps[0]))
    assert len(cands) >= 1
    assert cands[0].url.endswith(".mp4") or cands[0].url.endswith(".mkv")
