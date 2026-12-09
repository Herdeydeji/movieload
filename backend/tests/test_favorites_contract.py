"""Guards for the client-owned favourites feature."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "frontend/src"


def test_favorites_store_uses_versioned_local_storage():
    source = (SRC / "utils/favorites.ts").read_text(encoding="utf-8")
    assert "movieload.favorites.v1" in source
    assert "useSyncExternalStore" in source
    assert "storage" in source  # cross-tab sync
    assert "localStorage.setItem" in source


def test_favorites_page_and_nav_are_wired():
    app = (SRC / "App.tsx").read_text(encoding="utf-8")
    assert "'favorites'" in app
    assert "FavoritesView" in app
    assert "Heart" in app

    page = (SRC / "components/FavoritesView.tsx").read_text(encoding="utf-8")
    for marker in ("New Episodes", "Ongoing", "Downloaded", "Paused", "Marked as seen"):
        assert marker in page


def test_pin_controls_exist_on_cards_and_details():
    discovery = (SRC / "components/DiscoveryView.tsx").read_text(encoding="utf-8")
    details = (SRC / "components/MovieDetailsView.tsx").read_text(encoding="utf-8")
    assert "PinButton" in discovery
    assert "PinButton" in details


def test_job_snapshots_survive_reload():
    source = (SRC / "utils/deviceDownloads.ts").read_text(encoding="utf-8")
    assert "movieload.device.jobs.v1" in source
    assert "function loadJobs" in source
    assert "function persistJobs" in source
    assert "href: episode.href" in source
