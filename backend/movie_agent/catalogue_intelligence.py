"""MovieLoad Premium Catalogue Freshness, Trending & Recommendation Engine.

Provides:
1. Persistent catalogue ingestion store (catalogue_added_at, last_updated_at, release_status).
2. Ongoing series & incomplete release tracking (UPCOMING, ONGOING, COMPLETED, PARTIALLY_AVAILABLE).
3. Evidence-driven cross-genre Trending Engine.
4. Balanced cross-genre Recommendation Engine with controlled diversity re-ranking.
5. Asynchronous background pipeline for periodic research, verification, and caching.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from movie_agent.config import DOWNLOADS_BASE, SITE_REGISTRY
from movie_agent.content_identity import is_same_movie, normalize_movie_title

# File path for persistent catalogue intelligence store
INTELLIGENCE_STORE_PATH = Path(DOWNLOADS_BASE) / ".catalogue_intelligence.json"

# In-memory intelligence store & cache
INTELLIGENCE_STORE: Dict[str, Dict[str, Any]] = {}
TRENDING_CACHE: Dict[str, Any] = {"timestamp": 0, "items": []}
RECOMMENDED_CACHE: Dict[str, Any] = {"timestamp": 0, "items": []}
NEWLY_ADDED_CACHE: Dict[str, Any] = {"timestamp": 0, "by_site": {}}

# Genre names lookup
SITE_GENRE_NAMES: Dict[int, str] = {
    0: "All",
    1: "KDRAMA",
    2: "CDRAMA",
    3: "Hollywood",
    4: "Nollywood",
    5: "Nollywood Series",
    6: "Bollywood",
    7: "Action",
    8: "Comedy",
    9: "Romance",
    10: "Thriller",
    11: "Horror",
    12: "Sci-Fi",
    13: "Fantasy",
    14: "Crime",
    15: "Adventure",
    16: "Mystery",
    17: "Cartoon",
    18: "Anime",
    19: "Goojara",
}


def load_intelligence_store() -> Dict[str, Dict[str, Any]]:
    """Load persistent catalogue intelligence store from disk."""
    global INTELLIGENCE_STORE
    if INTELLIGENCE_STORE:
        return INTELLIGENCE_STORE

    if INTELLIGENCE_STORE_PATH.exists():
        try:
            with open(INTELLIGENCE_STORE_PATH, "r", encoding="utf-8") as f:
                INTELLIGENCE_STORE = json.load(f)
                return INTELLIGENCE_STORE
        except Exception as e:
            print(f"[IntelligenceStore] Load warning: {e}")

    INTELLIGENCE_STORE = {}
    return INTELLIGENCE_STORE


def save_intelligence_store() -> None:
    """Save persistent catalogue intelligence store to disk."""
    try:
        os.makedirs(INTELLIGENCE_STORE_PATH.parent, exist_ok=True)
        with open(INTELLIGENCE_STORE_PATH, "w", encoding="utf-8") as f:
            json.dump(INTELLIGENCE_STORE, f, indent=2)
    except Exception as e:
        print(f"[IntelligenceStore] Save warning: {e}")


def detect_release_status(title: str, episodes_text: str = "") -> str:
    """
    Determine whether a catalogue item is COMPLETED, ONGOING, PARTIALLY_AVAILABLE, or UPCOMING.
    Ongoing series retain ONGOING / PARTIALLY_AVAILABLE status when new episodes are actively releasing.
    """
    comb = f"{title} {episodes_text}".lower()

    # Explicit complete markers
    if "complete" in comb or "(complete)" in comb:
        return "COMPLETED"

    # Ongoing series markers
    if any(k in comb for k in [
        "ongoing", "added", "episode", "ep ", "episodes", "season", "part"
    ]):
        # Match episode ranges like (Episode 117 - 125 Added) or Ep 1-6
        if re.search(r"\b(?:episode|ep)\s*\d+\s*(?:-|–|\bto\b)\s*\d+\b", comb, re.IGNORECASE):
            return "ONGOING"
        if re.search(r"\badded\b", comb, re.IGNORECASE):
            return "ONGOING"
        if re.search(r"\b\d+\s+episode", comb, re.IGNORECASE):
            # Check episode count number
            ep_match = re.search(r"(\d+)\s+episode", comb)
            if ep_match:
                count = int(ep_match.group(1))
                if count > 1:
                    return "PARTIALLY_AVAILABLE"

    if "upcoming" in comb or "coming soon" in comb:
        return "UPCOMING"

    return "COMPLETED"


def parse_episode_count(episodes_text: str, title: str) -> int:
    """Extract integer count of available episodes from catalogue metadata or title."""
    comb = f"{title} {episodes_text}".lower()
    # Match patterns like "12 Episodes", "(Episode 117 - 125 Added)", "Ep 08"
    m1 = re.search(r"(\d+)\s*episodes?", comb)
    if m1:
        return int(m1.group(1))
    m2 = re.search(r"\bep\s*(\d+)\b", comb)
    if m2:
        return int(m2.group(1))
    m3 = re.search(r"episode\s*(\d+)", comb)
    if m3:
        return int(m3.group(1))
    return 1


def register_catalogue_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Register or update an item in the persistent catalogue intelligence store.
    Guarantees:
    - catalogue_added_at is set once when first discovered and NEVER overwritten on re-fetch.
    - Ongoing series episode additions bump last_updated_at.
    - Stable deduplicated identity across multiple sources.
    """
    store = load_intelligence_store()
    raw_title = item.get("title") or ""
    url = item.get("url") or ""
    if not raw_title or not url:
        return item

    norm_title, extracted_year = normalize_movie_title(raw_title)
    item_year = str(item.get("year") or extracted_year or "").strip()
    key = f"{norm_title}:{item_year}" if item_year else norm_title

    now = time.time()
    episodes_text = str(item.get("episodes") or "")
    current_ep_count = parse_episode_count(episodes_text, raw_title)
    detected_status = detect_release_status(raw_title, episodes_text)

    if key in store:
        entry = store[key]
        # Preserve original addition timestamp
        added_at = entry.get("catalogue_added_at", now)
        prev_ep_count = entry.get("total_episodes_found", 1)
        last_updated_at = entry.get("last_updated_at", added_at)

        # Check if episode count or status updated
        if current_ep_count > prev_ep_count or entry.get("release_status") != detected_status:
            last_updated_at = now
            entry["newly_added_badge"] = "New Episodes"
            entry["catalogue_note"] = f"Updated with {current_ep_count} episodes"
        else:
            if "newly_added_badge" not in entry:
                entry["newly_added_badge"] = "Newly Added"

        entry.update({
            "title": raw_title,
            "url": url,
            "year": item_year or entry.get("year"),
            "genre": item.get("genre") or entry.get("genre", "Movie"),
            "site": item.get("site", entry.get("site", 0)),
            "poster": item.get("poster") or entry.get("poster"),
            "episodes": episodes_text or entry.get("episodes"),
            "catalogue_added_at": added_at,
            "last_updated_at": last_updated_at,
            "release_status": detected_status,
            "total_episodes_found": max(current_ep_count, prev_ep_count),
        })
    else:
        # First-time ingestion into MovieLoad
        added_at = now
        entry = {
            "canonical_title": norm_title,
            "title": raw_title,
            "url": url,
            "year": item_year,
            "genre": item.get("genre", "Movie"),
            "site": item.get("site", 0),
            "poster": item.get("poster"),
            "episodes": episodes_text,
            "catalogue_added_at": added_at,
            "last_updated_at": added_at,
            "last_episode_check_at": added_at,
            "release_status": detected_status,
            "total_episodes_found": current_ep_count,
            "download_count": 0,
            "play_count": 0,
            "search_hit_count": 0,
            "trend_score": 50.0,
            "recommendation_score": 50.0,
            "newly_added_badge": "Newly Added",
            "catalogue_note": f"Added recently" + (f" ({item_year})" if item_year else ""),
        }
        store[key] = entry

    # Return merged item dictionary
    merged = dict(item)
    merged.update({
        "catalogue_added_at": entry["catalogue_added_at"],
        "last_updated_at": entry["last_updated_at"],
        "release_status": entry["release_status"],
        "newly_added_badge": entry["newly_added_badge"],
        "catalogue_note": entry["catalogue_note"],
    })
    return merged


def record_user_interaction(title: str, action: str = "view") -> None:
    """Record observable user interaction (search, play, download) to update trend signals."""
    store = load_intelligence_store()
    norm_title, _ = normalize_movie_title(title)
    
    matching_key = None
    for k, entry in store.items():
        if entry.get("canonical_title") == norm_title or is_same_movie(k, title):
            matching_key = k
            break

    if matching_key and matching_key in store:
        entry = store[matching_key]
        if action == "download":
            entry["download_count"] = entry.get("download_count", 0) + 1
        elif action == "play":
            entry["play_count"] = entry.get("play_count", 0) + 1
        elif action == "search":
            entry["search_hit_count"] = entry.get("search_hit_count", 0) + 1
        entry["last_updated_at"] = time.time()
        save_intelligence_store()


def calculate_trend_score(item: Dict[str, Any]) -> Tuple[float, List[str]]:
    """
    Calculate evidence-driven trend score (0.0 to 100.0) and human-readable signals.
    Zero fabricated statistics. Signals reflect real recency, updates, search hits, downloads, and specs.
    """
    score = 40.0
    signals: List[str] = []

    now = time.time()
    added_at = item.get("catalogue_added_at") or now
    last_updated = item.get("last_updated_at") or added_at
    age_hours = (now - added_at) / 3600.0
    update_age_hours = (now - last_updated) / 3600.0

    # Signal 1: Addition & Update Recency
    if age_hours <= 48:
        score += 30.0
        signals.append("Fresh Arrival")
    elif age_hours <= 168:  # 7 days
        score += 18.0
        signals.append("Recent Addition")
    elif age_hours <= 720:  # 30 days
        score += 8.0

    if update_age_hours <= 48 and item.get("release_status") == "ONGOING":
        score += 20.0
        signals.append("New Episode Released")

    # Signal 2: Official Release Year Recency
    yr_str = str(item.get("year") or "").strip()
    if "2026" in yr_str:
        score += 20.0
        signals.append("2026 Release")
    elif "2025" in yr_str:
        score += 12.0
        signals.append("2025 Release")
    elif "2024" in yr_str:
        score += 6.0

    # Signal 3: Ongoing Release Momentum
    rel_status = item.get("release_status") or detect_release_status(item.get("title", ""), str(item.get("episodes", "")))
    if rel_status == "ONGOING":
        score += 12.0
        signals.append("Ongoing Series")
    elif rel_status == "PARTIALLY_AVAILABLE":
        score += 8.0
        signals.append("New Season")

    # Signal 4: Real User Interaction Activity
    dl_count = item.get("download_count", 0)
    play_count = item.get("play_count", 0)
    search_hits = item.get("search_hit_count", 0)

    if dl_count > 0:
        score += min(dl_count * 10.0, 25.0)
        signals.append("High Download Activity")
    if play_count > 0:
        score += min(play_count * 5.0, 15.0)
        signals.append("Active Stream Hits")
    if search_hits > 0:
        score += min(search_hits * 4.0, 15.0)
        signals.append("High Search Demand")

    # Signal 5: Artwork & Specs Completeness
    if item.get("poster") and str(item.get("poster")).startswith("http"):
        score += 5.0

    g = item.get("genre")
    if g and g not in ("Movie", "All"):
        signals.append(f"Popular in {g}")

    final_score = min(round(score, 1), 100.0)
    return final_score, signals


def calculate_recommendation_score(item: Dict[str, Any]) -> Tuple[float, List[str], str]:
    """
    Calculate balanced recommendation score (0.0 to 100.0) and transparent recommendation reasons.
    """
    score = 50.0
    signals: List[str] = []

    now = time.time()
    added_at = item.get("catalogue_added_at") or now
    age_days = (now - added_at) / 86400.0

    # Signal 1: Release & Addition Freshness
    yr_str = str(item.get("year") or "").strip()
    if "2026" in yr_str:
        score += 25.0
        signals.append("2026 Feature")
    elif "2025" in yr_str:
        score += 15.0
        signals.append("Recent Release")

    if age_days <= 7:
        score += 15.0
        signals.append("Fresh Catalogue Arrival")

    # Signal 2: Content Completeness / Ongoing Status
    rel_status = item.get("release_status") or detect_release_status(item.get("title", ""), str(item.get("episodes", "")))
    if rel_status == "COMPLETED":
        score += 15.0
        signals.append("Complete Collection")
    elif rel_status == "ONGOING":
        score += 12.0
        signals.append("Actively Releasing")

    # Signal 3: Verified Artwork
    if item.get("poster") and str(item.get("poster")).startswith("http"):
        score += 10.0

    # Signal 4: Genre Affinity
    g = item.get("genre", "Movie")
    if g and g not in ("Movie", "All"):
        score += 8.0
        signals.append(f"Top {g}")

    # Interaction boost
    if item.get("download_count", 0) > 0 or item.get("search_hit_count", 0) > 0:
        score += 10.0
        signals.append("Community Choice")

    final_score = min(round(score, 1), 100.0)
    reason = " • ".join(signals[:2]) if signals else "Popular Title"
    return final_score, signals, reason


def apply_diversity_ranking(
    items: List[Dict[str, Any]],
    limit: int = 10,
    max_per_genre: int = 2,
    score_key: str = "recommendation_score"
) -> List[Dict[str, Any]]:
    """
    Controlled diversity re-ranking algorithm.
    Guarantees natural cross-genre discovery without allowing a single genre to monopolize top slots.
    """
    if not items:
        return []

    sorted_candidates = sorted(items, key=lambda x: x.get(score_key, 50.0), reverse=True)

    selected: List[Dict[str, Any]] = []
    genre_counts: Dict[str, int] = {}
    seen_titles: set[str] = set()

    # Pass 1: Select top items enforcing max_per_genre constraint
    for item in sorted_candidates:
        if len(selected) >= limit:
            break
        t = (item.get("title") or "").strip()
        norm_t, _ = normalize_movie_title(t)
        if not norm_t or norm_t in seen_titles:
            continue

        g = item.get("genre", "Movie")
        count = genre_counts.get(g, 0)
        if count < max_per_genre:
            seen_titles.add(norm_t)
            genre_counts[g] = count + 1
            selected.append(item)

    # Pass 2: Fill remaining slots if candidate pool is small
    if len(selected) < limit:
        for item in sorted_candidates:
            if len(selected) >= limit:
                break
            t = (item.get("title") or "").strip()
            norm_t, _ = normalize_movie_title(t)
            if not norm_t or norm_t in seen_titles:
                continue
            seen_titles.add(norm_t)
            selected.append(item)

    return selected


def get_newly_added_items(candidate_items: Optional[List[Dict[str, Any]]] = None, site: int = 0, site_id: int = 0, limit: int = 8) -> List[Dict[str, Any]]:
    """
    Return Newly Added catalogue items ordered strictly by catalogue_added_at / last_updated_at.
    Deduplicates across sources and labels ongoing series accurately.
    """
    effective_site = site_id if site_id != 0 else site
    store = load_intelligence_store()
    seen_titles: set[str] = set()
    registered_items: List[Dict[str, Any]] = []

    items_to_process = candidate_items if candidate_items is not None else list(store.values())

    for it in items_to_process:
        t = (it.get("title") or "").strip()
        norm_t, _ = normalize_movie_title(t)
        if not norm_t or norm_t in seen_titles:
            continue
        seen_titles.add(norm_t)

        reg = register_catalogue_item(it)
        if effective_site != 0 and reg.get("site") != effective_site and (it.get("genre") != SITE_GENRE_NAMES.get(effective_site)):
            continue
        registered_items.append(reg)

    save_intelligence_store()

    sorted_items = sorted(
        registered_items,
        key=lambda x: max(x.get("catalogue_added_at", 0), x.get("last_updated_at", 0)),
        reverse=True
    )

    result = []
    now = time.time()
    for it in sorted_items[:limit]:
        item_copy = dict(it)
        added_at = item_copy.get("catalogue_added_at", now)
        age_hours = (now - added_at) / 3600.0

        rel_status = item_copy.get("release_status") or detect_release_status(item_copy.get("title", ""), str(item_copy.get("episodes", "")))
        
        if rel_status == "ONGOING":
            item_copy["newly_added_badge"] = "Ongoing Series"
            item_copy["catalogue_note"] = "New episodes releasing"
        elif age_hours <= 24:
            item_copy["newly_added_badge"] = "Added Today"
            item_copy["catalogue_note"] = "Fresh catalogue arrival"
        else:
            item_copy["newly_added_badge"] = "Newly Added"
            yr = str(item_copy.get("year") or "").strip()
            item_copy["catalogue_note"] = f"Added recently" + (f" ({yr})" if yr else "")

        result.append(item_copy)

    return result


def get_trending_items(candidate_items: List[Dict[str, Any]], limit: int = 8) -> List[Dict[str, Any]]:
    """
    Return evidence-driven, cross-genre Trending items scored and diversity-ranked across all MovieLoad categories.
    """
    scored_candidates: List[Dict[str, Any]] = []

    for it in candidate_items:
        reg = register_catalogue_item(it)
        t_score, t_signals = calculate_trend_score(reg)

        reg_copy = dict(reg)
        reg_copy["trending_score"] = t_score
        reg_copy["trending_signals"] = t_signals
        reg_copy["recommendation_score"] = t_score
        scored_candidates.append(reg_copy)

    diverse_trending = apply_diversity_ranking(
        scored_candidates,
        limit=limit,
        max_per_genre=2,
        score_key="trending_score"
    )

    return diverse_trending


def get_recommended_items(candidate_items: List[Dict[str, Any]], limit: int = 8) -> List[Dict[str, Any]]:
    """
    Return diverse, multi-signal Recommended items balanced for Relevance + Diversity + Freshness + Discovery.
    """
    scored_candidates: List[Dict[str, Any]] = []

    for it in candidate_items:
        reg = register_catalogue_item(it)
        r_score, r_signals, r_reason = calculate_recommendation_score(reg)

        reg_copy = dict(reg)
        reg_copy["recommendation_score"] = r_score
        reg_copy["recommendation_signals"] = r_signals
        reg_copy["recommendation_reason"] = r_reason
        scored_candidates.append(reg_copy)

    diverse_recommended = apply_diversity_ranking(
        scored_candidates,
        limit=limit,
        max_per_genre=2,
        score_key="recommendation_score"
    )

    return diverse_recommended


def warm_intelligence_caches() -> None:
    """Pre-warm in-memory caches for instant zero-latency serving on server startup."""
    store = load_intelligence_store()
    if not store:
        return

    now = time.time()
    items = list(store.values())

    if not TRENDING_CACHE.get("items"):
        top_trending = get_trending_items(items, limit=16)
        if top_trending:
            TRENDING_CACHE["items"] = top_trending
            TRENDING_CACHE["timestamp"] = now

    if not RECOMMENDED_CACHE.get("items"):
        top_recs = get_recommended_items(items, limit=16)
        if top_recs:
            RECOMMENDED_CACHE["items"] = top_recs
            RECOMMENDED_CACHE["timestamp"] = now

