"""Guards for the installable PWA shell and its no-cache API policy."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend" / "public"


def test_manifest_is_installable():
    manifest = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["background_color"].startswith("#")
    assert len(manifest["icons"]) >= 2
    assert any(icon["sizes"] == "192x192" for icon in manifest["icons"])
    assert any(icon["sizes"] == "512x512" for icon in manifest["icons"])
    assert any(icon.get("purpose") == "maskable" for icon in manifest["icons"])


def test_icons_exist():
    for name in (
        "icon-192.png",
        "icon-512.png",
        "icon-maskable-192.png",
        "icon-maskable-512.png",
    ):
        path = PUBLIC / "icons" / name
        assert path.is_file(), name
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", name


def test_service_worker_never_caches_live_routes():
    sw = (PUBLIC / "sw.js").read_text(encoding="utf-8")
    assert "addEventListener('fetch'" in sw
    assert "url.pathname.startsWith('/api/')" in sw
    assert "url.pathname.startsWith('/ws')" in sw
    assert "request.mode === 'navigate'" in sw
    assert "url.pathname.startsWith('/assets/')" in sw
    assert ".keys()" in sw  # stale shells are purged on activate


def test_app_registers_manifest_and_worker():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest"' in html and "/manifest.webmanifest" in html
    assert 'rel="apple-touch-icon"' in html
    main = (ROOT / "frontend" / "src" / "main.tsx").read_text(encoding="utf-8")
    assert "navigator.serviceWorker.register('/sw.js')" in main
    assert "import.meta.env.PROD" in main


def test_backend_serves_pwa_files_without_spa_fallback():
    app_py = (ROOT / "backend" / "movie_agent" / "server" / "app.py").read_text(encoding="utf-8")
    assert '@app.get("/manifest.webmanifest"' in app_py
    assert '@app.get("/sw.js"' in app_py
    assert '@app.get("/icons/{filename}"' in app_py
    assert '"manifest.webmanifest", "sw.js"' in app_py
    assert '"no-cache, no-store, must-revalidate"' in app_py
