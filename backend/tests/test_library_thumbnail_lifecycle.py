"""Tests for Library thumbnail lifecycle, persistence, and fallback resolution."""

import json
import os
import tempfile
import pytest
from unittest.mock import patch, AsyncMock
from pathlib import Path

from movie_agent.server.task_runner import TaskRunner, TaskProgress, persist_series_metadata
from movie_agent.server.routes import DownloadRequest


def test_download_request_model_accepts_artwork_metadata():
    """DownloadRequest schema must accept poster, backdrop, year, and detail_url."""
    req = DownloadRequest(
        title="Inception",
        folder_name="Inception_2010",
        genre="Hollywood",
        episodes=[{"text": "Full Movie", "href": "http://example.com/inception.mp4"}],
        poster="https://images.example.com/inception_poster.jpg",
        backdrop="https://images.example.com/inception_backdrop.jpg",
        year="2010",
        detail_url="https://example.com/movies/inception",
    )
    assert req.poster == "https://images.example.com/inception_poster.jpg"
    assert req.backdrop == "https://images.example.com/inception_backdrop.jpg"
    assert req.year == "2010"
    assert req.detail_url == "https://example.com/movies/inception"


def test_task_runner_stores_and_persists_artwork_metadata():
    """TaskRunner.queue_download must store artwork in TaskProgress and persist to .series_metadata.json."""
    runner = TaskRunner()
    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            with patch("asyncio.create_task"):
                res = runner.queue_download(
                    title="Alchemy of Souls",
                    folder_name="Alchemy_of_Souls",
                    genre="KDRAMA",
                    episode_items=[{"text": "Episode 1", "href": "http://example.com/ep1", "episode_num": 1}],
                    poster="https://art.example.com/alchemy_poster.jpg",
                    backdrop="https://art.example.com/alchemy_backdrop.jpg",
                    year="2022",
                    detail_url="https://dramakey.com/alchemy-of-souls",
                )

            task_id = res["task_id"]
            task = runner.get_task(task_id)
            assert task is not None
            assert task.poster == "https://art.example.com/alchemy_poster.jpg"
            assert task.backdrop == "https://art.example.com/alchemy_backdrop.jpg"
            assert task.year == "2022"
            assert task.detail_url == "https://dramakey.com/alchemy-of-souls"

            # Check .series_metadata.json written on disk
            meta_path = os.path.join(tmpdir, "Alchemy_of_Souls", ".series_metadata.json")
            assert os.path.exists(meta_path)
            with open(meta_path, "r", encoding="utf-8") as f:
                disk_meta = json.load(f)

            assert disk_meta["poster"] == "https://art.example.com/alchemy_poster.jpg"
            assert disk_meta["backdrop"] == "https://art.example.com/alchemy_backdrop.jpg"
            assert disk_meta["year"] == "2022"
            assert disk_meta["detail_url"] == "https://dramakey.com/alchemy-of-souls"
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base


@pytest.mark.asyncio
async def test_library_endpoint_returns_poster_from_metadata():
    """get_library endpoint must include poster and backdrop in the returned LibraryItem."""
    from fastapi.testclient import TestClient
    from movie_agent.server.app import app
    import movie_agent.server.routes as routes_mod

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_base = routes_mod.DOWNLOADS_BASE
        routes_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder_name = "Vincenzo_2021"
            folder_path = os.path.join(tmpdir, folder_name)
            os.makedirs(folder_path, exist_ok=True)

            # Create media file
            media_file = os.path.join(folder_path, "vincenzo_ep01.mp4")
            with open(media_file, "wb") as f:
                f.write(b"\x00" * 20000)

            # Create metadata file with poster
            meta_file = os.path.join(folder_path, ".series_metadata.json")
            meta_data = {
                "title": "Vincenzo",
                "folder": folder_name,
                "genre": "KDRAMA",
                "year": "2021",
                "poster": "https://img.example.com/vincenzo.jpg",
                "backdrop": "https://img.example.com/vincenzo_bg.jpg",
                "total_episodes": 1,
                "completed_episodes": 1,
                "status": "completed",
            }
            with open(meta_file, "w", encoding="utf-8") as f:
                json.dump(meta_data, f)

            client = TestClient(app)
            response = client.get("/api/library")
            assert response.status_code == 200
            data = response.json()
            items = data.get("library", [])
            assert len(items) >= 1

            vincenzo_item = next((i for i in items if i["folder"] == folder_name), None)
            assert vincenzo_item is not None
            assert vincenzo_item["poster"] == "https://img.example.com/vincenzo.jpg"
            assert vincenzo_item["backdrop"] == "https://img.example.com/vincenzo_bg.jpg"
            assert vincenzo_item["genre"] == "KDRAMA"
        finally:
            routes_mod.DOWNLOADS_BASE = orig_base


@pytest.mark.asyncio
async def test_library_endpoint_retroactively_enriches_missing_poster():
    """If a library folder has no poster in metadata, /api/library must resolve and enrich it."""
    from fastapi.testclient import TestClient
    from movie_agent.server.app import app
    import movie_agent.server.routes as routes_mod

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_base = routes_mod.DOWNLOADS_BASE
        routes_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder_name = "Retro_Movie_2024"
            folder_path = os.path.join(tmpdir, folder_name)
            os.makedirs(folder_path, exist_ok=True)

            media_file = os.path.join(folder_path, "movie.mp4")
            with open(media_file, "wb") as f:
                f.write(b"\x00" * 20000)

            # Metadata with null poster
            meta_file = os.path.join(folder_path, ".series_metadata.json")
            meta_data = {
                "title": "Retro Movie",
                "folder": folder_name,
                "genre": "Hollywood",
                "poster": None,
                "status": "completed",
            }
            with open(meta_file, "w", encoding="utf-8") as f:
                json.dump(meta_data, f)

            with patch("movie_agent.server.routes.resolve_poster_for_title", new_callable=AsyncMock) as mock_resolve:
                mock_resolve.return_value = "https://resolved.example.com/retro_artwork.jpg"

                client = TestClient(app)
                response = client.get("/api/library")
                assert response.status_code == 200
                data = response.json()
                items = data.get("library", [])
                target = next((i for i in items if i["folder"] == folder_name), None)
                assert target is not None
                assert target["poster"] == "https://resolved.example.com/retro_artwork.jpg"

                # Verify metadata on disk was enriched
                with open(meta_file, "r", encoding="utf-8") as f:
                    updated_meta = json.load(f)
                assert updated_meta["poster"] == "https://resolved.example.com/retro_artwork.jpg"
        finally:
            routes_mod.DOWNLOADS_BASE = orig_base
