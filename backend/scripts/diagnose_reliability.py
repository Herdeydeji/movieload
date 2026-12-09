"""Offline reproduction harness for the three reported production failures.

Run from the backend directory:
    python scripts/diagnose_reliability.py

It uses local stubs only -- no network, no upstream scraping, no Render impact.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import httpx
from fastapi.testclient import TestClient

import movie
import movie_agent.server.routes as routes
from movie_agent.server import device_download as dd
from movie_agent.server.app import app

PAYLOAD = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"X" * 20480


async def repro_catalog() -> None:
    """Site 0: per-site timeouts are serialised in waves and poster enrichment is unbounded."""
    source_starts: list[float] = []
    poster_inflight = 0
    max_poster_inflight = 0

    async def fake_fetch_catalog(site, max_items=40, search_query="", page=1):
        source_starts.append(time.monotonic())
        # Each source stays just below the hard-coded 14s per-site timeout.
        await asyncio.sleep(13.5)
        return [
            {
                "title": f"Love Story {site}",
                "url": f"https://example.test/title-{site}",
                "year": "2024",
                "episodes": "Complete",
            }
        ]

    async def fake_poster(title, genre=""):
        nonlocal poster_inflight, max_poster_inflight
        poster_inflight += 1
        max_poster_inflight = max(max_poster_inflight, poster_inflight)
        await asyncio.sleep(5.0)
        poster_inflight -= 1
        return None

    original_fetch, original_poster = movie.fetch_catalog, routes.resolve_poster_for_title
    movie.fetch_catalog = fake_fetch_catalog
    routes.resolve_poster_for_title = fake_poster
    routes.CATALOG_CACHE.clear()
    routes.CATALOG_LOCKS.clear()
    try:
        with TestClient(app) as client:
            started = time.monotonic()
            response = client.get(
                "/api/catalog",
                params={"site": 0, "query": "love", "page": 1, "limit": 5},
            )
            elapsed = time.monotonic() - started
    finally:
        movie.fetch_catalog, routes.resolve_poster_for_title = original_fetch, original_poster

    body = response.json()
    first_wave = sum(1 for t in source_starts if t - source_starts[0] < 1.0)
    print("[catalog] status:", response.status_code)
    print(f"[catalog] elapsed: {elapsed:.2f}s  (Render proxy limit ~30s)")
    print(f"[catalog] source calls: {len(source_starts)}  first wave: {first_wave}")
    print(f"[catalog] max concurrent poster lookups: {max_poster_inflight}")
    print(f"[catalog] items: {len(body.get('items', []))}  error: {body.get('error')!r}")


def repro_range() -> None:
    """Range stream: upstream ignores Range, server relays 200 from byte zero."""
    seen_ranges: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ranges.append(request.headers.get("range"))
        return httpx.Response(
            200,
            content=PAYLOAD,
            headers={"content-type": "video/mp4", "accept-ranges": "bytes"},
        )

    transport = httpx.MockTransport(handler)
    fake_client = httpx.AsyncClient(transport=transport, follow_redirects=True)

    async def client_override(self):
        return fake_client

    original_client = dd.DeviceDownloadBroker.client
    dd.DeviceDownloadBroker.client = client_override

    ticket = dd.DeviceTicket(
        ticket_id="diag-ticket",
        url="https://example.test/movie.mp4",
        referer="https://example.test/",
        filename="movie.mp4",
        content_type="video/mp4",
        size=len(PAYLOAD),
        kind="media",
        episode_num=1,
        title="Movie",
        is_series=False,
    )
    try:
        with TestClient(app) as client:
            asyncio.run(dd.broker.issue(ticket))
            response = client.get(
                "/api/device/stream/diag-ticket",
                headers={"Range": "bytes=100-199"},
            )
            print("[range] status:", response.status_code, "(expected 206)")
            print("[range] content-range:", response.headers.get("content-range"))
            print("[range] bytes returned:", len(response.content), "(expected 100)")
            print("[range] first 4 bytes:", response.content[:4], "(expected bytes at offset 100)")
            print("[range] upstream Range seen:", seen_ranges)

            huge = client.get(
                "/api/device/stream/diag-ticket",
                headers={"Range": "bytes=999999999999999999999999-"},
            )
            print("[range] huge request status:", huge.status_code, "(expected 416)")
            print("[range] upstream Range for huge request:", seen_ranges[-1])
    finally:
        dd.DeviceDownloadBroker.client = original_client
        asyncio.run(fake_client.aclose())
        asyncio.run(dd.broker.release("diag-ticket"))


if __name__ == "__main__":
    print("=== Reproduction: reported production failures (no network) ===")
    asyncio.run(repro_catalog())
    repro_range()
    print("=== Done ===")
