"""Repro harness for 3 reported failures."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import asyncio

async def test_hollywood():
    from movie_agent.scrapers.hollywood_scraper import fetch_catalog
    r = await fetch_catalog('3', max_items=10)
    assert len(r) >= 5, f"Hollywood catalog empty: {r}"
    assert all('a - z' not in x['title'].lower() for x in r), "nav leak"
    assert all('latest' not in x['title'].lower() for x in r), "nav leak"
    print(f"[PASS] Hollywood {len(r)} items, first={r[0]['title']}")

async def test_anime_tags():
    from movie_agent.scrapers.anime_scraper import fetch_catalog
    r = await fetch_catalog('5', max_items=40)
    tags = ["manga","shounen","comedy","sports","boxing","post-apocalyptic","idol","daily life","the arts","seinen","performance","tragedy","thriller","fantasy","game","action"]
    found = [x for x in r if x['title'].lower() in tags]
    assert len(found)==0, f"tag leak {found}"
    assert not any("/tag/" in x['url'] for x in r), "tag url leak"
    assert len(r) >= 15, f"anime too few {len(r)}"
    print(f"[PASS] Anime {len(r)} items, no tags")

async def test_anime_detail():
    from movie import fetch_page_links
    r = await fetch_page_links('http://anizone.to/anime/qtskwpje')
    assert len(r) >= 1, f"anizone detail 0 {r}"
    assert any("/anime/" in x['href'] and x['href'].rstrip('/').split('/')[-1].isdigit() or "/episode/" in x['href'] for x in r), f"no episode link {r}"
    print(f"[PASS] Anizone detail {len(r)} ep links")

async def test_ratedwap():
    from movie import fetch_page_links
    r = await fetch_page_links('https://ratedwap.com/new/1/Downloads/movie/Thunder-Rescue-2025.html')
    assert len(r) >= 1, f"ratedwap 0 {r}"
    print(f"[PASS] Ratedwap {len(r)} links: {r[0]['href'][:60]}")

async def main():
    await test_hollywood()
    await test_anime_tags()
    await test_anime_detail()
    await test_ratedwap()
    print("ALL HARNESS PASS")

asyncio.run(main())
