"""Source-level guards for the device download flow.

Folder mode stays the automatic default on supported desktop browsers. Mobile
and LAN browsers have no File System Access API, so their browser-managed path
hands one episode at a time, queues the rest, and may auto-chain further saves
when Chrome allows multiple automatic downloads. No ZIP UI is exposed.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_folder_mode_is_default_and_transfers_retry():
    source = read("frontend/src/utils/deviceDownloads.ts")
    assert "value === null ? true" in source
    assert "MAX_TRANSFER_ATTEMPTS = 4" in source
    assert "await transferToFolder(snapshot, episode)" in source
    assert "await prepareBrowserSave(snapshot, episode)" in source


def test_browser_queue_replaces_zip_ui():
    """Mobile users get a visible per-episode save action, never a ZIP prompt."""
    source = read("frontend/src/components/DownloadsView.tsx")
    assert "Save Episode" in source
    assert "browserAutoChain(job.id)" in source
    assert "setBrowserAutoChain(job.id" in source
    assert "saveSeriesZip" not in source
    assert "prepareSeriesZip" not in source
    assert "Save all" not in source
    assert "ZIP" not in source


def test_browser_jobs_prepare_one_and_chain_when_allowed():
    engine = read("frontend/src/utils/deviceDownloads.ts")
    assert "void prepareSeriesZip" not in engine
    # One episode is prepared at a time; the runner stops after a browser save.
    assert "void runJob(jobId);" in engine
    assert "stop = true;" in engine
    # Hybrid auto-advance: probe permission, then chain without more taps.
    assert "'multiple-downloads'" in engine
    assert "function scheduleChain" in engine
    assert "setBrowserAutoChain" in engine
    assert "clearChain(jobId);" in engine


def test_mobile_never_picks_a_folder_and_gateway_errors_are_retried():
    engine = read("frontend/src/utils/deviceDownloads.ts")
    assert "export function isMobileDevice" in engine
    assert "!isMobileDevice() &&" in engine
    assert "if (isMobileDevice()) return false;" in engine
    # The stored handle is reused with a permission request, not a new pick.
    assert "pendingHandle" in engine
    assert "requestPermission" in engine
    # Transient 502/503/504 from the API proxy get bounded retries.
    assert "new Set([502, 503, 504])" in engine
    assert "fetchWithRetry" in engine
    assert "Reconnecting to server" in engine


def test_mobile_header_and_sticky_search_are_scroll_safe():
    app = read("frontend/src/App.tsx")
    assert "min-h-[64px]" in app

    # A `hidden` body becomes a non-scrolling scroll container and breaks every
    # sticky descendant; `clip` on the root is the safe horizontal guard.
    html = read("frontend/index.html")
    assert "overflow-x-hidden" not in html
    css = read("frontend/src/index.css")
    assert "overflow-x: clip" in css

    discovery = read("frontend/src/components/DiscoveryView.tsx")
    assert "sticky top-[64px] z-20" in discovery
