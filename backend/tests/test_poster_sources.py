"""Regression guards for poster artwork used by movie cards.

The Cartoon and Archive catalogues previously used Wikimedia URLs that are
blocked in this environment, so cards fell back to the branded "sticker"
placeholder instead of showing real artwork.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
POSTER_RE = re.compile(r'["\']poster["\']:\s*["\'](https?://[^"\']+)["\']')


def _static_poster_urls():
    found = []
    for path in (ROOT / "backend" / "movie_agent").rglob("*.py"):
        for line_no, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            for url in POSTER_RE.findall(line):
                found.append((path, line_no, url))
    return found


def test_no_blocked_poster_hosts():
    bad = [(str(p), n, url) for p, n, url in _static_poster_urls()
           if "upload.wikimedia.org" in url or "googleapis.com/gtv-videos-bucket/sample/images" in url]
    assert not bad, f"Blocked poster sources: {bad}"


def test_open_movie_posters_use_official_artwork():
    urls = [url for _, _, url in _static_poster_urls()]
    sintel = [u for u in urls if "sintel_cover.jpg" in u]
    bunny = [u for u in urls if "title_anouncement.jpg" in u]
    assert sintel, "Sintel should use the verified durian.blender.org cover"
    assert bunny, "Big Buck Bunny should use the verified peach.blender.org artwork"
    assert all("durian.blender.org" in u for u in sintel)
    assert all("peach.blender.org" in u for u in bunny)


def test_poster_component_has_no_offscreen_failure_deadline():
    source = (ROOT / "frontend/src/components/MovieCardPoster.tsx").read_text(encoding="utf-8")
    assert "IMAGE_LOAD_TIMEOUT_MS" not in source
    assert "setTimeout(() => setHasFailed" not in source
