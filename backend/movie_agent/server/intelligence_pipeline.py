"""Asynchronous Background Intelligence Pipeline Manager for MovieLoad.

Handles non-blocking background discovery, research, verification, trend evaluation,
recommendation recalculation, and multi-tiered caching without freezing UI requests.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List

from movie_agent.catalogue_intelligence import (
    RECOMMENDED_CACHE,
    TRENDING_CACHE,
    NEWLY_ADDED_CACHE,
    SITE_GENRE_NAMES,
    get_newly_added_items,
    get_recommended_items,
    get_trending_items,
    load_intelligence_store,
    save_intelligence_store,
)

# Background pipeline state
PIPELINE_RUNNING = False
LAST_PIPELINE_RUN = 0.0
PIPELINE_INTERVAL_SECONDS = 900.0  # 15 minutes


async def run_intelligence_cycle() -> Dict[str, Any]:
    """
    Execute one complete asynchronous background intelligence cycle:
    DISCOVER -> RESEARCH -> VERIFY -> NORMALIZE -> DEDUPLICATE -> CLASSIFY -> CALCULATE FRESHNESS -> TREND SIGNALS -> RECOMMENDATIONS -> DIVERSITY RANKING -> CACHE
    """
    global LAST_PIPELINE_RUN
    t0 = time.time()
    print("[IntelligencePipeline] Starting background research & trend evaluation cycle...")

    from movie import fetch_catalog
    from movie_agent.server.routes import CATALOG_CACHE

    candidate_items: List[Dict[str, Any]] = []

    # 1. Collect from existing CATALOG_CACHE
    for cache_key, (ts, items) in CATALOG_CACHE.items():
        if items and not cache_key.endswith(":q"):
            candidate_items.extend(items)

    # 2. Asynchronously scan primary genre sites if cache is sparse
    if len(candidate_items) < 30:
        primary_sites = ["1", "2", "3", "4", "6", "18"]
        sem = asyncio.Semaphore(3)

        async def _fetch_site(s_id: str):
            async with sem:
                try:
                    res = await asyncio.wait_for(fetch_catalog(s_id, max_items=12), timeout=10.0)
                    g_name = SITE_GENRE_NAMES.get(int(s_id), "Movie")
                    out = []
                    for it in res:
                        it_dict = dict(it)
                        it_dict["genre"] = g_name
                        it_dict["site"] = int(s_id)
                        out.append(it_dict)
                    return out
                except Exception as e:
                    print(f"[IntelligencePipeline] Fetch notice site {s_id}: {e}")
                    return []

        tasks = [_fetch_site(s) for s in primary_sites]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, list):
                candidate_items.extend(res)

    # 3. Deduplicate candidates across sites
    from movie_agent.content_identity import normalize_movie_title
    seen_keys: set[str] = set()
    deduped_candidates: List[Dict[str, Any]] = []

    for it in candidate_items:
        t = (it.get("title") or "").strip()
        if not t:
            continue
        norm_t, yr = normalize_movie_title(t)
        k = f"{norm_t}:{yr}" if yr else norm_t
        if k in seen_keys:
            continue
        seen_keys.add(k)
        deduped_candidates.append(it)

    # 4. Compute evidence-driven Trending and Recommended lists with controlled diversity
    trending_list = get_trending_items(deduped_candidates, limit=12)
    recommended_list = get_recommended_items(deduped_candidates, limit=12)

    # 5. Update global pre-computed caches
    now = time.time()
    TRENDING_CACHE["items"] = trending_list
    TRENDING_CACHE["timestamp"] = now

    RECOMMENDED_CACHE["items"] = recommended_list
    RECOMMENDED_CACHE["timestamp"] = now

    save_intelligence_store()
    LAST_PIPELINE_RUN = now
    elapsed = time.time() - t0
    print(f"[IntelligencePipeline] Intelligence cycle completed in {elapsed:.2f}s ({len(trending_list)} trending, {len(recommended_list)} recommended).")

    return {
        "status": "success",
        "elapsed_seconds": round(elapsed, 2),
        "candidates_evaluated": len(deduped_candidates),
        "trending_count": len(trending_list),
        "recommended_count": len(recommended_list),
    }


async def background_pipeline_loop():
    """Background daemon task running periodic intelligence research loops."""
    global PIPELINE_RUNNING
    if PIPELINE_RUNNING:
        return
    PIPELINE_RUNNING = True

    # Initial warm-up run after 3 seconds
    await asyncio.sleep(3.0)
    try:
        await run_intelligence_cycle()
    except Exception as e:
        print(f"[IntelligencePipeline] Initial loop error: {e}")

    while PIPELINE_RUNNING:
        await asyncio.sleep(PIPELINE_INTERVAL_SECONDS)
        try:
            await run_intelligence_cycle()
        except Exception as e:
            print(f"[IntelligencePipeline] Background loop error: {e}")
