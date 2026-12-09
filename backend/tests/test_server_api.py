"""Tests for MovieLoad FastAPI REST endpoints and WebSockets."""

import pytest
from fastapi.testclient import TestClient
from movie_agent.server.app import app

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "MovieLoad"


def test_genres_endpoint():
    resp = client.get("/api/genres")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["genres"]) >= 19
    genre_names = [g["name"] for g in data["genres"]]
    assert "All" in genre_names
    assert "KDRAMA" in genre_names
    assert "Anime" in genre_names
    assert "Cartoon" in genre_names
    assert "Goojara" in genre_names


def test_catalog_endpoint():
    resp = client.get("/api/catalog?site=7")
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert len(data["items"]) > 0
    assert "title" in data["items"][0]
    assert "url" in data["items"][0]


def test_tasks_endpoint():
    resp = client.get("/api/tasks")
    assert resp.status_code == 200
    data = resp.json()
    assert "tasks" in data
    assert isinstance(data["tasks"], list)


def test_library_endpoint():
    resp = client.get("/api/library")
    assert resp.status_code == 200
    data = resp.json()
    assert "library" in data
    assert isinstance(data["library"], list)


def test_verification_click_endpoint():
    resp = client.post("/api/verification/click", json={
        "session_id": "non_existent_session",
        "x_pct": 0.5,
        "y_pct": 0.5
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is False  # Correct because session doesn't exist


def test_frontend_index_serving():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "MovieLoad" in resp.text or "Movie Agent" in resp.text
    assert "<div id=\"root\"></div>" in resp.text


def test_websocket_connection():
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "ping"})
        data = ws.receive_json()
        assert data == {"type": "pong"}

