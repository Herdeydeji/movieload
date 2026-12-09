"""Unit tests for the AI Search & Discovery Engine and Task Runner on-disk deduplication."""

import pytest
import os
import asyncio
from unittest.mock import AsyncMock, patch

from movie_agent.ai.search_engine import (
    compute_string_similarity,
    _levenshtein_distance,
    SearchEntityAnalysis,
    AISearchEngine,
)
from movie_agent.content_identity import normalize_title
from movie_agent.server.task_runner import TaskRunner


def test_string_similarity_identical():
    assert compute_string_similarity("John Wick", "John Wick") == 1.0
    # Normalized title comparison matches 1.0
    assert compute_string_similarity(normalize_title("Interstellar (2014)"), "interstellar") == 1.0


def test_string_similarity_typo():
    sim = compute_string_similarity("stary love", "The Starry Love")
    assert sim >= 0.65

    sim_batman = compute_string_similarity("batmn", "Batman")
    assert sim_batman >= 0.80


def test_string_similarity_empty():
    assert compute_string_similarity("", "Interstellar") == 0.0
    assert compute_string_similarity("   ", "") == 0.0


def test_levenshtein_distance():
    assert _levenshtein_distance("kitten", "sitting") == 3
    assert _levenshtein_distance("batman", "batmn") == 1
    assert _levenshtein_distance("", "hello") == 5


@pytest.mark.asyncio
async def test_search_engine_scoring_and_confidence_separation():
    engine = AISearchEngine()

    mock_analysis = SearchEntityAnalysis(
        intent="typo_correction",
        corrected_title="John Wick",
        target_titles=["John Wick"],
        did_you_mean="John Wick",
        genre="Hollywood",
        confidence=0.9
    )

    mock_catalog = [
        {"title": "John Wick Chapter 4 (2023)", "url": "https://example.com/jw4", "site": 3, "genre": "Hollywood"},
        {"title": "John Wick (2014)", "url": "https://example.com/jw1", "site": 3, "genre": "Hollywood"},
        {"title": "Totally Unrelated Movie", "url": "https://example.com/unrelated", "site": 1, "genre": "KDRAMA"},
    ]

    with patch("movie_agent.ai.search_engine.analyze_query_with_llm", new=AsyncMock(return_value=mock_analysis)):
        with patch("movie.fetch_catalog", new=AsyncMock(return_value=mock_catalog)):
            res = await engine.search("jhon wick", genre_id=0)

            assert res["intent"] == "typo_correction"
            assert res["did_you_mean"] == "John Wick"
            assert len(res["high_confidence_matches"]) >= 2
            top_titles = [m["title"] for m in res["high_confidence_matches"]]
            assert "John Wick (2014)" in top_titles
            assert "John Wick Chapter 4 (2023)" in top_titles

            # Unrelated movie should NOT be in high confidence
            assert "Totally Unrelated Movie" not in top_titles


def test_task_runner_on_disk_matching_deduplication(tmp_path, monkeypatch):
    monkeypatch.setattr("movie_agent.server.task_runner.DOWNLOADS_BASE", str(tmp_path))
    runner = TaskRunner()

    # Create dummy folder with a completed media file
    folder_name = "Spring_of_the_Blade_S01"
    folder = tmp_path / folder_name
    folder.mkdir()
    valid_file = folder / "Spring.of.The.Blade.S01E10.(DRAMAKEY.COM).mkv"
    valid_file.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00" * 20000)  # > 10KB MKV header

    episodes = [
        {"episode_num": 9, "text": "Episode 9", "href": "https://example.com/ep9"},
        {"episode_num": 10, "text": "Episode 10", "href": "https://example.com/ep10"},
    ]

    status = runner.check_content_download_status(
        title="Spring of the Blade S01",
        folder_name=folder_name,
        episodes=episodes
    )

    # Episode 10 must be recognized as completed from on-disk file
    ep10_status = next(e for e in status["episodes"] if e["episode_num"] == 10)
    assert ep10_status["status"] == "completed"
    assert ep10_status["file_exists"] is True
    assert ep10_status["file_name"] == "Spring.of.The.Blade.S01E10.(DRAMAKEY.COM).mkv"

    # Episode 9 is missing on disk so it remains downloadable
    ep9_status = next(e for e in status["episodes"] if e["episode_num"] == 9)
    assert ep9_status["status"] == "not_downloaded"
    assert ep9_status["can_download"] is True
