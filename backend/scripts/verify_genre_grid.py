import atexit
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BACKEND = "http://127.0.0.1:8000"
FRONTEND = "http://localhost:3000"
BAD_MARKERS = (
    "Zombie Sagashitemasu",
    "Forgotten Island",
    "Verity",
    "The Dog Stars",
    "Resident Evil",
    "Beware",
    "anizone.to",
)


def ready(url):
    try:
        return httpx.get(url, timeout=3).status_code < 500
    except Exception:
        return False


def ensure_servers():
    processes = []
    if not ready(f"{BACKEND}/health"):
        processes.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "movie_agent.server.app:app", "--host", "127.0.0.1", "--port", "8000"],
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
    if not ready(f"{FRONTEND}/api/genres"):
        processes.append(
            subprocess.Popen(
                ["cmd", "/c", "npm run dev"],
                cwd=ROOT / "frontend",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
    for _ in range(90):
        if ready(f"{BACKEND}/health") and ready(f"{FRONTEND}/api/genres"):
            break
        time.sleep(1)
    else:
        raise RuntimeError("backend or frontend failed to start")
    atexit.register(lambda: [p.terminate() for p in processes if p.poll() is None])
    return processes


def verify_genre(page, genre):
    page.get_by_role("button", name=genre, exact=True).click()
    page.locator("text=/Showing .* Curated Titles/").wait_for(timeout=120000)
    page.wait_for_timeout(10000)
    titles = page.locator("h3").all_inner_texts()
    bad = [title for title in titles if any(marker.lower() in title.lower() for marker in BAD_MARKERS)]
    assert not bad, f"{genre} grid leaked wrong-genre titles: {bad}"
    cards = page.locator("div.grid.grid-cols-2").last.locator("div.group.cursor-pointer")
    assert cards.count() >= 8, f"{genre} grid has {cards.count()} cards"
    first_title = cards.first.locator("h3").inner_text()
    with page.expect_response(lambda r: "/api/details" in r.url, timeout=180000) as response_info:
        cards.first.click()
    details = response_info.value.json()
    assert details.get("title"), f"{genre} details response has no title"
    assert len(details.get("episodes") or []) > 0, f"{genre} details response has no episodes"
    page.wait_for_function(
        "!document.body.innerText.includes('Resolving episode catalog')",
        timeout=120000,
    )
    body = page.locator("body").inner_text()
    assert genre in body, f"{genre} details page missing genre label"
    page.get_by_role("button", name="Back").first.click()
    page.get_by_role("button", name=genre, exact=True).wait_for(timeout=60000)
    return first_title, details["title"], len(details["episodes"])


def main():
    ensure_servers()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.goto(FRONTEND, wait_until="domcontentloaded", timeout=60000)
        page.get_by_role("button", name="KDRAMA", exact=True).wait_for(timeout=60000)
        for genre in ("KDRAMA", "CDRAMA"):
            card_title, details_title, episode_count = verify_genre(page, genre)
            print(f"PASS {genre}: card={card_title!r} details={details_title!r} episodes={episode_count}")
        browser.close()


if __name__ == "__main__":
    main()
