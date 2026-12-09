"""All-sites (site 0) catalogue aggregation: isolation, budgets, cleanup."""

from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

import movie
import movie_agent.server.routes as routes
from movie_agent.scrapers import goojara_scraper
from movie_agent.server import intelligence_pipeline
from movie_agent.server.app import app

QUERY_PARAMS = {"site": 0, "query": "love", "page": 1, "limit": 5}


def _item(site: int, index: int = 0) -> dict:
    return {
        "title": f"Love Story {site} {index}".strip(),
        "url": f"https://example.test/{site}/{index}",
        "year": "2024",
        "episodes": "Complete",
    }


@pytest.fixture
def catalog_env(monkeypatch):
    """Keep tests offline and isolate them from the startup warm-up crawl."""

    async def no_background_loop():
        return

    async def no_goojara(**kwargs):
        return []

    async def no_poster(title, genre=""):
        return None

    monkeypatch.setattr(
        intelligence_pipeline, "background_pipeline_loop", no_background_loop
    )
    monkeypatch.setattr(goojara_scraper, "fetch_catalog", no_goojara)
    monkeypatch.setattr(routes, "resolve_poster_for_title", no_poster)
    routes.CATALOG_CACHE.clear()
    routes.CATALOG_LOCKS.clear()
    yield
    routes.CATALOG_CACHE.clear()
    routes.CATALOG_LOCKS.clear()


def _get_catalog():
    with TestClient(app) as client:
        return client.get("/api/catalog", params=QUERY_PARAMS)


def test_site0_aggregation_success(catalog_env, monkeypatch):
    calls: list[str] = []

    async def fake_fetch(site, max_items=40, search_query="", page=1):
        calls.append(str(site))
        return [_item(int(site))]

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch)

    response = _get_catalog()
    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {"site", "query", "page", "has_more", "total", "items", "cached"}
    assert body["site"] == 0 and body["query"] == "love" and body["page"] == 1
    assert body["total"] == 7 and len(body["items"]) == 7
    assert set(calls) == {"1", "2", "3", "4", "5", "6", "7"}
    assert {item["site"] for item in body["items"]} == {1, 2, 3, 4, 5, 6, 7}
    assert all(item["genre"] for item in body["items"])
    assert "error" not in body


def test_one_unavailable_source_does_not_break_aggregation(catalog_env, monkeypatch):
    async def fake_fetch(site, max_items=40, search_query="", page=1):
        if str(site) == "3":
            raise RuntimeError("site 3 is unreachable")
        return [_item(int(site))]

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch)

    response = _get_catalog()
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 6
    assert {item["site"] for item in body["items"]} == {1, 2, 4, 5, 6, 7}
    assert "error" not in body


def test_all_sources_unavailable_returns_honest_empty_catalog(
    catalog_env, monkeypatch
):
    async def fake_fetch(site, max_items=40, search_query="", page=1):
        raise RuntimeError("all sources down")

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch)

    response = _get_catalog()
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [] and body["total"] == 0
    assert body["has_more"] is False
    assert body["cached"] is False
    # No fabricated results: an empty catalog is the honest answer here.
    assert all("Love Story" not in str(item) for item in body["items"])


def test_site0_is_bounded_and_keeps_partial_results_on_deadline(
    catalog_env, monkeypatch
):
    inflight = 0
    max_inflight = 0
    cancelled = 0

    async def fake_fetch(site, max_items=40, search_query="", page=1):
        nonlocal inflight, max_inflight, cancelled
        inflight += 1
        max_inflight = max(max_inflight, inflight)
        try:
            if str(site) in ("5", "6", "7"):
                await asyncio.sleep(30)  # hung sources occupy a semaphore slot
            else:
                await asyncio.sleep(0.1)
            return [_item(int(site))]
        except asyncio.CancelledError:
            cancelled += 1
            raise
        finally:
            inflight -= 1

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch)
    monkeypatch.setattr(routes, "CATALOG_REQUEST_TIMEOUT", 0.5)

    started = time.monotonic()
    response = _get_catalog()
    elapsed = time.monotonic() - started

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert {item["site"] for item in body["items"]} == {1, 2, 3, 4}
    assert cancelled == 3
    assert max_inflight <= 4
    assert inflight == 0  # cancelled sources unwound, no orphaned work
    assert elapsed < 2.0  # well inside the ~30s proxy limit


def test_poster_enrichment_is_bounded_and_deadlined(catalog_env, monkeypatch):
    poster_inflight = 0
    max_poster_inflight = 0

    async def fake_poster(title, genre=""):
        nonlocal poster_inflight, max_poster_inflight
        poster_inflight += 1
        max_poster_inflight = max(max_poster_inflight, poster_inflight)
        try:
            await asyncio.sleep(1.0)
            return None
        finally:
            poster_inflight -= 1

    async def fake_fetch(site, max_items=40, search_query="", page=1):
        return [_item(int(site), index) for index in range(10)]

    monkeypatch.setattr(movie, "fetch_catalog", fake_fetch)
    monkeypatch.setattr(routes, "resolve_poster_for_title", fake_poster)
    monkeypatch.setattr(routes, "CATALOG_POSTER_CONCURRENCY", 2)
    monkeypatch.setattr(routes, "CATALOG_POSTER_TIMEOUT", 0.3)

    started = time.monotonic()
    response = _get_catalog()
    elapsed = time.monotonic() - started

    assert response.status_code == 200
    assert response.json()["total"] == 70
    assert 0 < max_poster_inflight <= 2
    assert poster_inflight == 0
    assert elapsed < 2.0
