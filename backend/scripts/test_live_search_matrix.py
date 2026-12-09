import asyncio
import json
import os
from dotenv import load_dotenv
load_dotenv()

from movie_agent.ai.search_engine import ai_search_engine

async def run_tests():
    queries = [
        # Query 1: The exact CDRAMA plot from user's screenshot
        ("a cdrama movie where good and evil twin sisters switch husbands", 0),
        # Query 2: Misspelled title from user's screenshot
        ("stary love", 0),
        # Query 3: KDRAMA plot description
        ("the korean drama with a girl who works at a hotel and meets a rich guy", 0),
        # Query 4: Actor plot description
        ("movie where keanu reeves avenges his dog", 0),
        # Query 5: Series and Season specific query
        ("squid game season 2", 0),
        # Query 6: Exact title Hollywood
        ("Interstellar", 0),
    ]

    for q, g_id in queries:
        print(f"\n========================================================")
        print(f"SEARCH QUERY: \"{q}\" (Genre filter: {g_id})")
        print(f"========================================================")
        res = await ai_search_engine.search(q, genre_id=g_id, limit=6)
        print(f"Intent: {res.get('intent')}")
        print(f"Did you mean: {res.get('did_you_mean')}")
        print(f"Explanation: {res.get('explanation')}")
        print(f"High Confidence Matches ({len(res.get('high_confidence_matches', []))}):")
        for m in res.get('high_confidence_matches', []):
            print(f"  - [{m.get('genre')}] {m.get('title')} (score: {m.get('match_score')}, conf: {m.get('confidence')}) -> URL: {m.get('url')}")
            print(f"    Reasons: {m.get('match_reasons')}")
        print(f"Suggestions ({len(res.get('suggestions', []))}):")
        for s in res.get('suggestions', []):
            print(f"  - [{s.get('genre')}] {s.get('title')} (score: {s.get('match_score')}, conf: {s.get('confidence')}) -> URL: {s.get('url')}")
            print(f"    Reasons: {s.get('match_reasons')}")

if __name__ == "__main__":
    asyncio.run(run_tests())
