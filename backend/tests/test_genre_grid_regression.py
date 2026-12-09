import asyncio
import time

import movie
import movie_agent.catalogue_intelligence as catalogue_intelligence
from movie_agent.server import routes


KDRAMA_ITEM = {
    "title": "Regression Korean Drama S01 (Complete) | Korean Drama",
    "url": "https://thenkiri.com/regression-korean-drama/",
    "year": "2026",
    "episodes": "Complete",
    "poster": "https://thenkiri.com/regression.webp",
    "genre": "KDRAMA",
    "site": 1,
}

CDRAMA_ITEM = {
    "title": "Regression Chinese Drama S01 (Complete) | Chinese Drama",
    "url": "https://dramakey.com/regression-chinese-drama/",
    "year": "2026",
    "episodes": "Complete",
    "poster": "https://dramakey.com/regression.webp",
    "genre": "CDRAMA",
    "site": 2,
}


def test_newly_added_reads_site_catalog_cache(monkeypatch):
    monkeypatch.setattr(
        routes,
        "CATALOG_CACHE",
        {
            "1::p1": (time.time(), [KDRAMA_ITEM]),
            "2::p1": (time.time(), [CDRAMA_ITEM]),
        },
    )
    calls = []

    async def fake_fetch_catalog(*args, **kwargs):
        calls.append((args, kwargs))
        return []

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch_catalog)
    data = asyncio.run(routes.get_newly_added(site=1, limit=3))

    assert calls == []
    assert data["site"] == 1
    assert any(item["title"] == KDRAMA_ITEM["title"] for item in data["items"])
    assert all(item.get("site") == 1 for item in data["items"])


def test_newly_added_empty_candidates_uses_intelligence_store(monkeypatch):
    monkeypatch.setattr(routes, "CATALOG_CACHE", {})
    observed = {}
    original = catalogue_intelligence.get_newly_added_items

    def spy(candidate_items, **kwargs):
        observed["candidate_items"] = candidate_items
        return original(candidate_items, **kwargs)

    async def fake_fetch_catalog(*args, **kwargs):
        return []

    monkeypatch.setattr(catalogue_intelligence, "get_newly_added_items", spy)
    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch_catalog)
    data = asyncio.run(routes.get_newly_added(site=2, limit=2))

    assert observed["candidate_items"] is None
    assert data["site"] == 2
    assert isinstance(data["items"], list)
