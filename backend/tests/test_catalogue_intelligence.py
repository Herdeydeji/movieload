import pytest
import os
import json
import time
from movie_agent.catalogue_intelligence import (
    register_catalogue_item,
    detect_release_status,
    calculate_trend_score,
    calculate_recommendation_score,
    apply_diversity_ranking,
    get_newly_added_items,
    get_trending_items,
    get_recommended_items,
    save_intelligence_store,
    load_intelligence_store,
    INTELLIGENCE_STORE_PATH,
    INTELLIGENCE_STORE
)


@pytest.fixture(autouse=True)
def clean_intelligence_store(tmp_path, monkeypatch):
    """Isolate intelligence file to temporary directory for unit testing."""
    test_file = tmp_path / ".catalogue_intelligence.json"
    monkeypatch.setattr("movie_agent.catalogue_intelligence.INTELLIGENCE_STORE_PATH", test_file)
    INTELLIGENCE_STORE.clear()
    yield str(test_file)
    INTELLIGENCE_STORE.clear()


def test_timestamp_persistence():
    """Verify arrival timestamp is preserved permanently across re-fetches."""
    item = {
        "title": "Queen of Tears (2024)",
        "url": "https://example.com/kdrama/queen-of-tears",
        "genre": "KDRAMA",
        "site": 1,
        "episodes": "16"
    }

    # First registration
    rec1 = register_catalogue_item(item)
    added_at_1 = rec1.get("catalogue_added_at")
    assert added_at_1 is not None and added_at_1 > 0

    # Wait briefly and re-register
    time.sleep(0.01)
    rec2 = register_catalogue_item(item)

    # Ingestion timestamp must NOT reset to now
    assert rec2.get("catalogue_added_at") == added_at_1
    assert rec2.get("last_updated_at", 0) >= added_at_1


def test_ongoing_series_detection():
    """Verify release status detection for ongoing, partially available, and completed series."""
    status = detect_release_status("Solo Leveling Season 2", "Episode 6")
    assert status in ("ONGOING", "PARTIALLY_AVAILABLE")

    status_partial = detect_release_status("Kingdom Season 3", "6 / 12 Episodes Added")
    assert status_partial in ("ONGOING", "PARTIALLY_AVAILABLE")

    status_comp = detect_release_status("Crash Landing on You (Complete)", "16 Episodes")
    assert status_comp == "COMPLETED"


def test_trend_and_recommendation_scoring():
    """Verify multi-signal scoring formulas produce expected scores and signals."""
    item = {
        "title": "Demon Slayer Season 4",
        "genre": "Anime",
        "poster": "https://example.com/poster.jpg",
        "overview": "High stakes anime action.",
        "episodes": "12",
        "year": "2024",
        "site": 5
    }

    record = register_catalogue_item(item)
    record["download_count"] = 15
    record["search_hit_count"] = 45

    trend_score, trend_signals = calculate_trend_score(record)
    assert trend_score >= 50
    assert any("Search" in s or "Download" in s or "Fresh" in s or "Demand" in s or "Anime" in s for s in trend_signals)

    rec_score, rec_signals, reason = calculate_recommendation_score(record)
    assert 50 <= rec_score <= 100
    assert len(rec_signals) > 0
    assert len(reason) > 0


def test_cross_genre_diversity_ranking():
    """Verify controlled diversity re-ranking prevents a single genre from monopolizing feeds."""
    items = []
    # Create 6 KDRAMA items and 4 Anime items
    for i in range(6):
        items.append({
            "title": f"KDRAMA Title {i}",
            "genre": "KDRAMA",
            "site": 1,
            "recommendation_score": 99 - i
        })
    for i in range(4):
        items.append({
            "title": f"Anime Title {i}",
            "genre": "Anime",
            "site": 5,
            "recommendation_score": 90 - i
        })

    # Apply diversity ranking with max 2 per genre in top slots
    diverse = apply_diversity_ranking(items, max_per_genre=2)

    top_4_genres = [it.get("genre") for it in diverse[:4]]
    kdrama_count_in_top_4 = top_4_genres.count("KDRAMA")
    anime_count_in_top_4 = top_4_genres.count("Anime")

    # KDRAMA should not exceed max_per_genre in the top 4
    assert kdrama_count_in_top_4 <= 2
    assert anime_count_in_top_4 >= 2


def test_deduplication_and_persistence(clean_intelligence_store):
    """Verify saving to and reloading from disk preserves intelligence state."""
    item = {
        "title": "Squid Game Season 2",
        "genre": "KDRAMA",
        "url": "https://example.com/squid-game-2",
        "site": 1
    }
    rec = register_catalogue_item(item)
    rec["download_count"] = 8
    save_intelligence_store()

    assert os.path.exists(clean_intelligence_store)

    # Reload from disk
    reloaded_store = load_intelligence_store()
    assert len(reloaded_store) >= 1
    newly_added = get_newly_added_items(candidate_items=[item], site=1, limit=10)
    assert isinstance(newly_added, list)
    assert len(newly_added) >= 1
    assert newly_added[0]["title"] == "Squid Game Season 2"
