"""Zero-retention device download broker: naming, validation, streaming, ZIP."""

import asyncio
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from movie_agent.server import device_download
from movie_agent.server.device_download import (
    DeviceDownloadBroker,
    DeviceDownloadError,
    build_device_filename,
    sanitize_filename,
)
from movie_agent.server.app import app


def test_filename_is_ordered_and_safe():
    assert build_device_filename(
        title="Jawan | Download Bollywood Movie",
        year="2023",
        is_series=False,
        episode_num=1,
        extension=".mp4",
    ) == "Jawan (2023).mp4"

    series = build_device_filename(
        title="Veil of Shadows S01 (Complete)",
        year=None,
        is_series=True,
        episode_num=9,
        extension=".mkv",
    )
    assert series == "Veil of Shadows - S01E09.mkv"
    assert "/" not in series and ":" not in series


def test_sanitize_strips_reserved_characters():
    cleaned = sanitize_filename('Bad: Name? <with> "quotes" | here\\')
    for char in '<>:"/\\|?*':
        assert char not in cleaned


def test_quality_variant_keeps_movie_options_apart():
    first = build_device_filename(
        title="Jawan",
        year="2023",
        is_series=False,
        episode_num=1,
        extension=".mp4",
        variant="1080P",
    )
    second = build_device_filename(
        title="Jawan",
        year="2023",
        is_series=False,
        episode_num=1,
        extension=".mp4",
        variant="720P",
    )
    assert first == "Jawan (2023) [1080P].mp4"
    assert second == "Jawan (2023) [720P].mp4"
    assert first != second


def test_ticket_expires(monkeypatch):
    monkeypatch.setattr(device_download, "DEVICE_TICKET_TTL", -1)
    broker = DeviceDownloadBroker()
    ticket = asyncio.run(
        broker.issue(
            device_download.DeviceTicket(
                ticket_id="t1",
                url="https://example.com/x.mp4",
                referer="https://example.com/",
                filename="x.mp4",
                content_type="video/mp4",
                size=1024,
                kind="media",
                episode_num=1,
                title="X",
                is_series=False,
            )
        )
    )
    with pytest.raises(DeviceDownloadError) as err:
        asyncio.run(broker.get(ticket.ticket_id))
    assert err.value.code == "TICKET_EXPIRED"


@pytest.mark.asyncio
async def test_html_served_as_mp4_is_rejected(media_server, monkeypatch):
    monkeypatch.setattr(device_download, "DEVICE_ALLOW_PRIVATE_HOSTS", True)
    broker = DeviceDownloadBroker()
    monkeypatch.setattr(
        DeviceDownloadBroker,
        "_resolve_media_url",
        staticmethod(lambda page, title: asyncio.sleep(0, result=f"{media_server}/fake.mp4")),
    )
    with pytest.raises(DeviceDownloadError) as err:
        await broker.prepare_episode(
            title="Fake",
            year=None,
            is_series=False,
            episode={"href": f"{media_server}/landing"},
            episode_num=1,
        )
    assert err.value.code == "NOT_MEDIA"


@pytest.mark.asyncio
async def test_real_mp4_yields_ticket_without_disk_writes(media_server, monkeypatch, tmp_path):
    monkeypatch.setattr(device_download, "DEVICE_ALLOW_PRIVATE_HOSTS", True)
    broker = DeviceDownloadBroker()
    monkeypatch.setattr(
        DeviceDownloadBroker,
        "_resolve_media_url",
        staticmethod(lambda page, title: asyncio.sleep(0, result=f"{media_server}/sample.mp4")),
    )
    before = set(tmp_path.iterdir())
    ticket = await broker.prepare_episode(
        title="Sample Movie",
        year="2026",
        is_series=False,
        episode={"href": f"{media_server}/landing"},
        episode_num=1,
    )
    assert ticket.filename == "Sample Movie (2026).mp4"
    assert ticket.kind == "media"

    upstream, headers, kind = await broker.stream_media(ticket.ticket_id, None)
    body = b""
    async for chunk in broker.iter_upstream(upstream):
        body += chunk
    await broker.release_stream_slot()
    assert body.startswith(b"\x00\x00\x00\x18ftyp")
    assert headers["Content-Disposition"].startswith("attachment;")
    assert set(tmp_path.iterdir()) == before


def test_device_routes_stream_and_zip(media_server, monkeypatch):
    monkeypatch.setattr(device_download, "DEVICE_ALLOW_PRIVATE_HOSTS", True)
    monkeypatch.setattr(
        DeviceDownloadBroker,
        "_resolve_media_url",
        staticmethod(lambda page, title: asyncio.sleep(0, result=f"{media_server}/sample.mp4")),
    )
    # A context manager keeps one event loop alive for the shared HTTP client.
    with TestClient(app) as client:
        prepared = []
        for number in (1, 2):
            resp = client.post(
                "/api/device/prepare",
                json={
                    "title": "Sample Series S01",
                    "year": None,
                    "is_series": True,
                    "episode": {"href": f"{media_server}/landing"},
                    "episode_num": number,
                    "episode_title": f"Episode {number}",
                },
            )
            assert resp.status_code == 200, resp.text
            prepared.append(resp.json())

        assert [p["filename"] for p in prepared] == [
            "Sample Series - S01E01.mp4",
            "Sample Series - S01E02.mp4",
        ]

        single = client.get(prepared[0]["stream_url"])
        assert single.status_code == 200
        assert single.content.startswith(b"\x00\x00\x00\x18ftyp")

        archive = client.get(
            "/api/device/zip",
            params={
                "tickets": ",".join(p["ticket_id"] for p in prepared),
                "name": "Sample Series",
            },
        )
        assert archive.status_code == 200
        with zipfile.ZipFile(io.BytesIO(archive.content)) as zf:
            names = zf.namelist()
            assert names == ["Sample Series - S01E01.mp4", "Sample Series - S01E02.mp4"]
            assert zf.read(names[0]).startswith(b"\x00\x00\x00\x18ftyp")


def test_prepare_adds_quality_variant_and_never_touches_downloads(media_server, monkeypatch):
    from pathlib import Path
    from movie_agent.config import DOWNLOADS_BASE

    monkeypatch.setattr(device_download, "DEVICE_ALLOW_PRIVATE_HOSTS", True)
    monkeypatch.setattr(
        DeviceDownloadBroker,
        "_resolve_media_url",
        staticmethod(lambda page, title: asyncio.sleep(0, result=f"{media_server}/sample.mp4")),
    )
    downloads = Path(DOWNLOADS_BASE)
    before = sorted(p.name for p in downloads.iterdir()) if downloads.exists() else []

    with TestClient(app) as client:
        resp = client.post(
            "/api/device/prepare",
            json={
                "title": "Jawan",
                "year": "2023",
                "is_series": False,
                "episode": {"href": f"{media_server}/landing"},
                "episode_num": 1,
                "episode_title": "1080p",
                "variant": "1080P",
            },
        )
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["filename"] == "Jawan (2023) [1080P].mp4"
        streamed = client.get(payload["stream_url"])
        assert streamed.status_code == 200

    after = sorted(p.name for p in downloads.iterdir()) if downloads.exists() else []
    assert after == before


def test_legacy_download_route_is_disabled():
    with TestClient(app) as client:
        resp = client.post(
            "/api/download",
            json={
                "title": "Legacy",
                "folder_name": "Legacy",
                "genre": "Hollywood",
                "episodes": [{"href": "https://example.com/x"}],
            },
        )
    assert resp.status_code == 410
    assert resp.json()["detail"]["code"] == "DEVICE_DOWNLOADS_ONLY"


def test_legacy_task_restart_routes_are_disabled():
    """No web request may resume a server-side download by default."""
    with TestClient(app) as client:
        retry = client.post("/api/tasks/legacy-task/retry")
        resume = client.post("/api/tasks/legacy-task/resume")
    for resp in (retry, resume):
        assert resp.status_code == 410
        assert resp.json()["detail"]["code"] == "DEVICE_DOWNLOADS_ONLY"
