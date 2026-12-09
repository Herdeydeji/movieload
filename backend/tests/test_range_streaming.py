"""HTTP byte-range behaviour of the zero-retention device stream endpoint."""

from __future__ import annotations

import asyncio
import io
import zipfile
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from conftest import RANGE_PAYLOAD
from movie_agent.server import device_download
from movie_agent.server.app import app
from movie_agent.server.device_download import (
    DeviceDownloadBroker,
    DeviceDownloadError,
)

TOTAL = len(RANGE_PAYLOAD)


@pytest.fixture
def range_ticket(range_media_server, monkeypatch):
    """Prepare tickets backed by the local range-capable file host."""
    monkeypatch.setattr(device_download, "DEVICE_ALLOW_PRIVATE_HOSTS", True)
    issued: list[str] = []

    @contextmanager
    def make(path: str = "range.mp4", is_series: bool = False, episode_num: int = 1):
        async def fake_resolve(page, title):
            return f"{range_media_server}/{path}"

        monkeypatch.setattr(
            DeviceDownloadBroker,
            "_resolve_media_url",
            staticmethod(fake_resolve),
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/device/prepare",
                json={
                    "title": "Range Movie",
                    "year": "2026",
                    "is_series": is_series,
                    "episode": {"href": f"{range_media_server}/landing"},
                    "episode_num": episode_num,
                },
            )
            assert response.status_code == 200, response.text
            ticket = response.json()
            issued.append(ticket["ticket_id"])
            yield client, ticket

    yield make
    for ticket_id in issued:
        asyncio.run(device_download.broker.release(ticket_id))


def test_valid_closed_range_returns_206_with_exact_bytes(range_ticket):
    with range_ticket() as (client, ticket):
        response = client.get(
            ticket["stream_url"], headers={"Range": "bytes=100-199"}
        )
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 100-199/{TOTAL}"
        assert response.headers["content-length"] == "100"
        assert response.headers["accept-ranges"] == "bytes"
        assert response.headers["cache-control"] == "no-store"
        assert response.content == RANGE_PAYLOAD[100:200]


def test_open_ended_range_streams_to_eof(range_ticket):
    with range_ticket() as (client, ticket):
        response = client.get(
            ticket["stream_url"], headers={"Range": "bytes=20400-"}
        )
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 20400-{TOTAL - 1}/{TOTAL}"
        assert response.headers["content-length"] == "80"
        assert response.content == RANGE_PAYLOAD[20400:]


def test_suffix_range_returns_last_bytes(range_ticket):
    with range_ticket() as (client, ticket):
        response = client.get(ticket["stream_url"], headers={"Range": "bytes=-64"})
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes {TOTAL - 64}-{TOTAL - 1}/{TOTAL}"
        assert response.headers["content-length"] == "64"
        assert response.content == RANGE_PAYLOAD[-64:]


@pytest.mark.parametrize(
    "header",
    [
        f"bytes={TOTAL}-",
        "bytes=999999999999999999999999-",
        "bytes=500-400",
        "bytes=abc-def",
        "items=0-1",
        "bytes=-0",
        "bytes=0-1,2-3",
    ],
)
def test_invalid_and_out_of_range_requests_return_416(range_ticket, header):
    with range_ticket() as (client, ticket):
        response = client.get(ticket["stream_url"], headers={"Range": header})
        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{TOTAL}"
        assert response.headers["accept-ranges"] == "bytes"
        assert response.json()["detail"]["code"] == "RANGE_NOT_SATISFIABLE"


def test_invalid_range_is_refused_before_any_upstream_connection(
    range_ticket, monkeypatch
):
    with range_ticket() as (client, ticket):
        async def forbidden(*args, **kwargs):
            raise AssertionError("upstream must not be contacted for an invalid range")

        monkeypatch.setattr(DeviceDownloadBroker, "open_upstream", forbidden)
        response = client.get(
            ticket["stream_url"],
            headers={"Range": "bytes=999999999999999999999999-"},
        )
        assert response.status_code == 416


def test_upstream_that_ignores_range_is_sliced_to_exact_offsets(range_ticket):
    """The production failure: host answers 200 from byte zero for a Range."""
    with range_ticket("norange.mp4") as (client, ticket):
        response = client.get(
            ticket["stream_url"], headers={"Range": "bytes=1000-1199"}
        )
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes 1000-1199/{TOTAL}"
        assert response.headers["content-length"] == "200"
        assert response.content == RANGE_PAYLOAD[1000:1200]


def test_suffix_range_with_range_ignoring_upstream(range_ticket):
    with range_ticket("norange.mp4") as (client, ticket):
        response = client.get(ticket["stream_url"], headers={"Range": "bytes=-32"})
        assert response.status_code == 206
        assert response.content == RANGE_PAYLOAD[-32:]


def test_full_stream_still_returns_200(range_ticket):
    with range_ticket() as (client, ticket):
        response = client.get(ticket["stream_url"])
        assert response.status_code == 200
        assert response.headers["accept-ranges"] == "bytes"
        assert response.headers["content-encoding"] == "identity"
        assert response.content == RANGE_PAYLOAD


def test_expired_ticket_returns_410(range_ticket, monkeypatch):
    with range_ticket() as (client, ticket):
        monkeypatch.setattr(device_download, "DEVICE_TICKET_TTL", -1)
        response = client.get(ticket["stream_url"])
        assert response.status_code == 410
        assert response.json()["detail"]["code"] == "TICKET_EXPIRED"


def test_released_ticket_returns_410(range_ticket):
    with range_ticket() as (client, ticket):
        asyncio.run(device_download.broker.release(ticket["ticket_id"]))
        response = client.get(ticket["stream_url"])
        assert response.status_code == 410
        assert response.json()["detail"]["code"] == "TICKET_EXPIRED"


def test_zip_streaming_regression(range_ticket):
    """Range handling must not disturb the mobile ZIP download path."""
    with range_ticket(is_series=True, episode_num=1) as (client, first):
        second_response = client.post(
            "/api/device/prepare",
            json={
                "title": "Range Movie",
                "year": "2026",
                "is_series": True,
                "episode": {"href": "http://127.0.0.1/landing"},
                "episode_num": 2,
            },
        )
        assert second_response.status_code == 200, second_response.text
        second = second_response.json()
        try:
            response = client.get(
                "/api/device/zip",
                params={
                    "tickets": f"{first['ticket_id']},{second['ticket_id']}",
                    "name": "Range Series",
                },
            )
            assert response.status_code == 200
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                assert archive.namelist() == [
                    "Range Movie - S01E01.mp4",
                    "Range Movie - S01E02.mp4",
                ]
                assert archive.read(archive.namelist()[0]) == RANGE_PAYLOAD
        finally:
            asyncio.run(device_download.broker.release(second["ticket_id"]))


def test_stream_slot_is_released_when_relay_raises(range_ticket, monkeypatch):
    with range_ticket() as (client, ticket):
        opened = []
        original_open = DeviceDownloadBroker.open_upstream

        async def capture(self, ticket_obj, range_header):
            upstream = await original_open(self, ticket_obj, range_header)
            opened.append(upstream)
            return upstream

        monkeypatch.setattr(DeviceDownloadBroker, "open_upstream", capture)

        async def exploding(upstream, skip=0, limit=None):
            try:
                raise RuntimeError("simulated relay failure")
                yield b""  # pragma: no cover - makes this an async generator
            finally:
                await upstream.aclose()

        monkeypatch.setattr(
            DeviceDownloadBroker, "iter_upstream", staticmethod(exploding)
        )
        with pytest.raises(RuntimeError):
            client.get(ticket["stream_url"], headers={"Range": "bytes=0-9"})

        assert device_download.broker._active_streams == 0
        assert opened and all(response.is_closed for response in opened)


@pytest.mark.asyncio
async def test_iter_upstream_slices_across_chunk_boundaries():
    source = b"0123456789abcdefghijKLMNOPQRST"

    class Chunked:
        async def aiter_bytes(self, size):
            for offset in range(0, len(source), 10):
                yield source[offset : offset + 10]

        async def aclose(self):
            pass

    result = b"".join(
        [chunk async for chunk in DeviceDownloadBroker.iter_upstream(Chunked(), 8, 15)]
    )
    assert result == source[8:23]


@pytest.mark.asyncio
async def test_iter_upstream_closes_response_on_exception():
    class Exploding:
        closed = False

        async def aiter_bytes(self, size):
            yield b"abc"
            raise RuntimeError("boom")

        async def aclose(self):
            self.closed = True

    upstream = Exploding()
    with pytest.raises(RuntimeError):
        async for _ in DeviceDownloadBroker.iter_upstream(upstream):
            pass
    assert upstream.closed


def test_unknown_size_without_upstream_range_support_refuses(range_ticket):
    """Never claim range support when neither side knows the byte offsets."""
    with range_ticket("norange.mp4") as (client, ticket):
        asyncio.run(device_download.broker.get(ticket["ticket_id"])).size = None

        full = client.get(ticket["stream_url"])
        assert full.status_code == 200
        assert full.headers["accept-ranges"] == "none"

        partial = client.get(ticket["stream_url"], headers={"Range": "bytes=10-19"})
        assert partial.status_code == 501
        assert partial.json()["detail"]["code"] == "RANGE_UNSUPPORTED"
        assert partial.headers["accept-ranges"] == "none"
        assert device_download.broker._active_streams == 0


@pytest.mark.asyncio
async def test_unknown_total_plan_requires_verifiable_upstream_206():
    from movie_agent.server.range_requests import (
        RangeConflict,
        finalize_partial,
        plan_range,
    )

    plan = plan_range("bytes=100-199", None)
    assert plan.status == "upstream" and plan.upstream_range == "bytes=100-199"

    with pytest.raises(RangeConflict) as error:
        finalize_partial(plan, 200, None, "20480")
    assert error.value.reason == "UPSTREAM_RANGE_UNSUPPORTED"


def test_normalize_ticket_does_not_advertise_ranges(range_ticket, monkeypatch):
    """A remux is buffered in memory: never claim random access for it."""
    with range_ticket() as (client, ticket):
        device_ticket = asyncio.run(device_download.broker.get(ticket["ticket_id"]))
        device_ticket.normalize = True
        response = client.get(ticket["stream_url"], headers={"Range": "bytes=0-9"})
        assert response.status_code == 501
        assert response.headers["accept-ranges"] == "none"
