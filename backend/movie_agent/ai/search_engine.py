"""AI-Assisted Intelligent Movie Search & Discovery Engine.

Multi-stage pipeline:
1. Query Normalization & Preprocessing (abbreviations, variants, season/episodes, stopwords).
2. Intent & Entity Extraction via Master LLM (primary title, identified titles, genre, content type, plot keywords).
3. Targeted Multi-Source Candidate Retrieval (strict genre isolation, no cache cross-pollution).
4. Multi-Signal Relevance Scoring & Ranking:
   - Exact and fuzzy title similarity
   - Identified canonical title match
   - Non-stopword token overlap
   - Season alignment / mismatch penalty
   - Strict genre mismatch penalty (-80)
   - Movie vs Series content type alignment
5. Confidence Gating & Search Recovery:
   - Score >= 60.0: High Confidence Matches
   - 35.0 <= Score < 60.0: Relevant Suggestions
   - Score < 35.0: Discarded (no low-relevance junk)
   - Honest no-result explanations when an identified title is not hosted in the catalog.
"""

from __future__ import annotations
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from movie_agent.ai.query_normalizer import normalize_query, NormalizedQuery, STOPWORDS
from movie_agent.config import AI_MODEL, SITE_REGISTRY
from movie_agent.content_identity import normalize_title

# In-memory AI search cache: key = clean_query:genre_id -> (timestamp, result_dict)
AI_SEARCH_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
CACHE_TTL = 300  # 5 minutes


@dataclass
class SearchEntityAnalysis:
    intent: str = "exact_title"  # "exact_title", "typo_correction", "description_search", "actor_search", "unstructured_query"
    primary_title: Optional[str] = None
    corrected_title: Optional[str] = None
    target_titles: List[str] = field(default_factory=list)
    actors: List[str] = field(default_factory=list)
    characters: List[str] = field(default_factory=list)
    genre: Optional[str] = None
    content_type: Optional[str] = None  # "movie", "series", or None
    year: Optional[int] = None
    year_range: Optional[List[int]] = None
    plot_keywords: List[str] = field(default_factory=list)
    explanation: Optional[str] = None
    did_you_mean: Optional[str] = None
    confidence: float = 0.5


def _levenshtein_distance(s1: str, s2: str) -> int:
    """Compute basic Levenshtein distance between two strings."""
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        curr_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev_row[j + 1] + 1
            deletions = curr_row[j] + 1
            substitutions = prev_row[j] + (c1 != c2)
            curr_row.append(min(insertions, deletions, substitutions))
        prev_row = curr_row
    return prev_row[-1]


def compute_string_similarity(a: str, b: str) -> float:
    """Compute normalized similarity ratio (0.0 to 1.0) between two strings."""
    a_clean = re.sub(r'[\W_]+', '', a.lower())
    b_clean = re.sub(r'[\W_]+', '', b.lower())
    if not a_clean or not b_clean:
        return 0.0
    if a_clean == b_clean:
        return 1.0
    if a_clean in b_clean or b_clean in a_clean:
        shorter = min(len(a_clean), len(b_clean))
        longer = max(len(a_clean), len(b_clean))
        return round(0.75 + 0.25 * (shorter / longer), 3)

    dist = _levenshtein_distance(a_clean, b_clean)
    max_len = max(len(a_clean), len(b_clean))
    return max(0.0, round(1.0 - (dist / max_len), 3))


async def analyze_query_with_llm(query: str, genre_hint: str = "") -> SearchEntityAnalysis:
    """Use Groq LLM as master movie knowledge retrieval engine to extract entities, intent, and canonical titles."""
    from groq import AsyncGroq
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return _fallback_rule_based_analysis(query, genre_hint)

    system_prompt = (
        "You are a master movie & television knowledge retrieval engine.\n"
        "Your mission: Map user queries (including plot descriptions, scene descriptions, actor queries, vague memories, and typos) to their actual real-world movie or TV show titles.\n\n"
        "Examples:\n"
        "Query: 'a cdrama movie where good and evil twin sisters switch husbands'\n"
        "Output: {\"identified_titles\": [\"The Starry Love\"], \"primary_title\": \"The Starry Love\", \"genre\": \"CDRAMA\", \"content_type\": \"series\", \"year\": 2023, \"explanation\": \"The Starry Love (2023) features twin sisters who are accidentally switched on their wedding day to the heavenly realm and the void realm.\", \"confidence\": 0.95}\n\n"
        "Query: 'the korean drama with a girl who works at a hotel and meets a rich guy'\n"
        "Output: {\"identified_titles\": [\"King the Land\", \"Hotel Del Luna\"], \"primary_title\": \"King the Land\", \"genre\": \"KDRAMA\", \"content_type\": \"series\", \"year\": 2023, \"explanation\": \"King the Land (2023) follows hotelier Cheon Sa-rang and chaebol heir Gu Won at the King Hotel.\", \"confidence\": 0.92}\n\n"
        "Query: 'movie where keanu reeves avenges his dog'\n"
        "Output: {\"identified_titles\": [\"John Wick\"], \"primary_title\": \"John Wick\", \"genre\": \"Hollywood\", \"content_type\": \"movie\", \"year\": 2014, \"explanation\": \"John Wick (2014) stars Keanu Reeves hunting gangsters who killed his puppy.\", \"confidence\": 0.98}\n\n"
        "Query: 'stary love'\n"
        "Output: {\"identified_titles\": [\"The Starry Love\"], \"primary_title\": \"The Starry Love\", \"genre\": \"CDRAMA\", \"content_type\": \"series\", \"year\": 2023, \"explanation\": \"Spelling correction for 'The Starry Love' (2023).\", \"did_you_mean\": \"The Starry Love\", \"confidence\": 0.95}\n\n"
        "Respond ONLY in strict JSON with these keys:\n"
        "{\n"
        '  "intent": "exact_title" | "typo_correction" | "description_search" | "actor_search" | "unstructured_query",\n'
        '  "primary_title": "string or null",\n'
        '  "identified_titles": ["string"],\n'
        '  "genre": "KDRAMA" | "CDRAMA" | "Hollywood" | "Nollywood" | "Bollywood" | "Anime" | "Cartoon" | "Action" | "Romance" | "Comedy" | "Thriller" | null,\n'
        '  "content_type": "movie" | "series" | null,\n'
        '  "year": integer or null,\n'
        '  "actors": ["string"],\n'
        '  "characters": ["string"],\n'
        '  "plot_keywords": ["keyword1", "keyword2"],\n'
        '  "explanation": "concise explanation",\n'
        '  "did_you_mean": "Suggested title if query was misspelled or approximate, else null",\n'
        '  "confidence": 0.0 to 1.0\n'
        "}"
    )

    user_prompt = f"User Search Query: \"{query}\"\nContext Genre Filter: \"{genre_hint or 'All'}\""

    try:
        client = AsyncGroq(api_key=api_key)
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=AI_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1,
                max_tokens=600,
            ),
            timeout=5.0
        )
        raw_text = response.choices[0].message.content or "{}"
        raw_text = (
            raw_text.replace('\u2011', '-')
            .replace('\u2012', '-')
            .replace('\u2013', '-')
            .replace('\u2014', '-')
            .replace('\u2018', "'")
            .replace('\u2019', "'")
            .replace('\u201c', '"')
            .replace('\u201d', '"')
        )
        cleaned_text = re.sub(r'```(?:json)?\s*', '', raw_text)
        cleaned_text = re.sub(r'\s*```', '', cleaned_text)
        json_match = re.search(r'\{.*\}', cleaned_text, re.DOTALL)
        content = json_match.group(0) if json_match else cleaned_text
        content = re.sub(r',\s*([\}\]])', r'\1', content)
        parsed = json.loads(content)

        primary_title = parsed.get("primary_title")
        identified_titles = parsed.get("identified_titles") or []
        if primary_title and primary_title not in identified_titles:
            identified_titles.insert(0, primary_title)

        year_val = parsed.get("year")
        year_range = [year_val, year_val] if isinstance(year_val, int) else None

        return SearchEntityAnalysis(
            intent=parsed.get("intent", "description_search"),
            primary_title=primary_title,
            corrected_title=parsed.get("did_you_mean") or primary_title,
            target_titles=identified_titles,
            actors=parsed.get("actors") or [],
            characters=parsed.get("characters") or [],
            genre=parsed.get("genre"),
            content_type=parsed.get("content_type"),
            year=year_val if isinstance(year_val, int) else None,
            year_range=year_range,
            plot_keywords=parsed.get("plot_keywords") or [],
            explanation=parsed.get("explanation"),
            did_you_mean=parsed.get("did_you_mean"),
            confidence=float(parsed.get("confidence", 0.7))
        )
    except Exception as e:
        print(f"[AISearchEngine] LLM analysis warning: {e}. Using deterministic rule-based analysis.")
        return _fallback_rule_based_analysis(query, genre_hint)


def _fallback_rule_based_analysis(query: str, genre_hint: str = "") -> SearchEntityAnalysis:
    """Fast deterministic rule-based entity and typo analyzer when LLM is unreachable."""
    norm = normalize_query(query)
    q_clean = norm.clean
    q_lower = q_clean.lower()

    # Canonical titles with high-frequency queries
    KNOWN_TITLES = [
        ("The Starry Love", "CDRAMA", "series", 2023),
        ("King the Land", "KDRAMA", "series", 2023),
        ("Hotel Del Luna", "KDRAMA", "series", 2019),
        ("Interstellar", "Hollywood", "movie", 2014),
        ("John Wick", "Hollywood", "movie", 2014),
        ("Inception", "Hollywood", "movie", 2010),
        ("Squid Game", "KDRAMA", "series", 2021),
        ("Batman", "Hollywood", "movie", None),
        ("Avengers", "Hollywood", "movie", None),
        ("Spider-Man: No Way Home", "Hollywood", "movie", 2021),
        ("Spider-Man: Across the Spider-Verse", "Hollywood", "movie", 2023),
        ("Spring of the Blade", "CDRAMA", "series", 2024),
        ("The K2", "KDRAMA", "series", 2016),
        ("Death Note", "Anime", "series", 2006),
        ("Wura", "Nollywood", "series", 2023),
    ]

    did_you_mean = None
    primary_title = None
    target_titles: List[str] = []
    detected_genre = genre_hint if genre_hint and genre_hint.lower() != "all" else norm.genre_hint
    content_type = "series" if norm.is_series_intent else ("movie" if norm.is_movie_intent else None)
    year = norm.year_hint

    # Check fuzzy similarity against known canonical titles
    for canon_t, g, ct, y in KNOWN_TITLES:
        sim = compute_string_similarity(q_lower, canon_t.lower())
        if sim >= 0.78 or q_lower in canon_t.lower():
            primary_title = canon_t
            did_you_mean = canon_t
            target_titles.append(canon_t)
            if not detected_genre:
                detected_genre = g
            if not content_type:
                content_type = ct
            if not year and y:
                year = y
            break

    # Natural-language descriptions rulebook
    DESC_MAP = [
        (["leonardo", "dicaprio", "dream"], "Inception", "Hollywood", "movie", 2010, "Matched Leonardo DiCaprio dream heist"),
        (["keanu", "reeves", "dog"], "John Wick", "Hollywood", "movie", 2014, "Matched Keanu Reeves hitman revenge story"),
        (["death", "note", "supernatural", "notebook"], "Death Note", "Anime", "series", 2006, "Matched high school supernatural notebook anime"),
        (["bodyguard", "daughter", "protect"], "The K2", "KDRAMA", "series", 2016, "Matched bodyguard drama"),
        (["twin", "sister", "switch", "husband"], "The Starry Love", "CDRAMA", "series", 2023, "Matched twin sisters switched immortal drama"),
        (["hotel", "rich", "girl"], "King the Land", "KDRAMA", "series", 2023, "Matched hotelier romance drama"),
    ]

    explanation = None
    for keywords, title, g, ct, y, expl in DESC_MAP:
        if sum(1 for kw in keywords if kw in q_lower) >= 2:
            primary_title = title
            target_titles.append(title)
            detected_genre = g
            content_type = ct
            year = y
            explanation = expl
            did_you_mean = title
            break

    if not primary_title and norm.expanded:
        target_titles.append(norm.expanded)
        primary_title = norm.expanded

    intent = "typo_correction" if did_you_mean else ("description_search" if len(q_clean.split()) > 3 else "exact_title")

    return SearchEntityAnalysis(
        intent=intent,
        primary_title=primary_title,
        corrected_title=did_you_mean or primary_title,
        target_titles=target_titles,
        genre=detected_genre,
        content_type=content_type,
        year=year,
        year_range=[year, year] if year else None,
        explanation=explanation,
        did_you_mean=did_you_mean,
        confidence=0.85 if did_you_mean else 0.6
    )


class AISearchEngine:
    """Autonomous search engine orchestrating semantic analysis, fuzzy matching, and ranking."""

    def __init__(self) -> None:
        pass

    async def search(
        self,
        query: str,
        genre_id: int = 0,
        limit: int = 24
    ) -> Dict[str, Any]:
        clean_q = query.strip()
        if not clean_q:
            return {
                "query": "",
                "intent": "empty",
                "explanation": None,
                "did_you_mean": None,
                "high_confidence_matches": [],
                "suggestions": [],
                "total_count": 0
            }

        cache_key = f"{clean_q.lower()}:{genre_id}"
        now = time.time()
        if cache_key in AI_SEARCH_CACHE:
            cached_time, cached_res = AI_SEARCH_CACHE[cache_key]
            if now - cached_time < CACHE_TTL:
                return cached_res

        from movie import fetch_catalog
        from movie_agent.server.routes import SITE_GENRE_NAMES, resolve_poster_for_title

        # 1. Query Normalization & Master LLM Semantic Analysis
        norm_q = normalize_query(clean_q)
        genre_name = SITE_GENRE_NAMES.get(genre_id, "All")
        analysis = await analyze_query_with_llm(clean_q, genre_name)

        # 2. Determine target genre and candidate sites (strictly genre-isolated)
        target_genre = None
        if genre_id > 0:
            target_genre = SITE_GENRE_NAMES.get(genre_id)
        elif analysis.genre:
            target_genre = analysis.genre
        elif norm_q.genre_hint:
            target_genre = norm_q.genre_hint

        target_sites: List[int] = []
        if genre_id > 0:
            target_sites = [genre_id]
        elif target_genre:
            tg_lower = target_genre.lower()
            if "cdrama" in tg_lower or "chinese" in tg_lower:
                target_sites = [2]  # Dramakey (CDRAMA)
            elif "kdrama" in tg_lower or "korean" in tg_lower:
                target_sites = [1, 2]  # Thenkiri, Dramakey
            elif "anime" in tg_lower:
                target_sites = [5]  # Anizone
            elif "nollywood" in tg_lower or "nigeria" in tg_lower:
                target_sites = [4]  # Nollywood
            elif "bollywood" in tg_lower or "india" in tg_lower:
                target_sites = [6]  # Bollywood
            elif "cartoon" in tg_lower:
                target_sites = [7]  # Cartoons
            elif any(g in tg_lower for g in ["action", "thriller", "sci-fi", "comedy", "horror", "romance", "hollywood"]):
                target_sites = [3, 8, 9, 12, 13]  # Thenkiri Hollywood, Goojara, etc.
            else:
                target_sites = [3, 1, 2]
        else:
            target_sites = [3, 1, 2, 4, 5, 6]

        # 3. Retrieve catalog candidates from target sites
        raw_items_by_url: Dict[str, Dict[str, Any]] = {}

        # Look in CATALOG_CACHE only for matching target sites (avoid cross-genre pollution)
        try:
            from movie_agent.server.routes import CATALOG_CACHE
            for (s_id, cat_type), (c_time, c_items) in CATALOG_CACHE.items():
                if target_sites and s_id not in target_sites:
                    continue
                for it in c_items or []:
                    u = it.get("url")
                    if u and u not in raw_items_by_url:
                        it_copy = dict(it)
                        it_copy["site"] = s_id
                        it_copy["genre"] = SITE_GENRE_NAMES.get(s_id, it.get("genre", "Movie"))
                        raw_items_by_url[u] = it_copy
        except Exception:
            pass

        # Gather targeted search terms
        search_terms_to_try: List[str] = []
        if analysis.primary_title:
            search_terms_to_try.append(analysis.primary_title)
        if analysis.corrected_title and analysis.corrected_title not in search_terms_to_try:
            search_terms_to_try.append(analysis.corrected_title)
        for t in (analysis.target_titles or []):
            if t and t not in search_terms_to_try:
                search_terms_to_try.append(t)
        if norm_q.expanded and norm_q.expanded not in search_terms_to_try:
            search_terms_to_try.append(norm_q.expanded)
        if clean_q not in search_terms_to_try and len(clean_q.split()) <= 4:
            search_terms_to_try.append(clean_q)

        # Concurrently fetch from candidate target sites
        fetch_sem = asyncio.Semaphore(4)

        async def _fetch_from_site(site_idx: int, q_term: str):
            async with fetch_sem:
                try:
                    g_str = SITE_GENRE_NAMES.get(site_idx, "Movie")
                    items = await asyncio.wait_for(
                        fetch_catalog(str(site_idx), max_items=15, search_query=q_term),
                        timeout=9.0
                    )
                    for it in items or []:
                        u = it.get("url")
                        if u and u not in raw_items_by_url:
                            it_dict = dict(it)
                            it_dict["site"] = site_idx
                            it_dict["genre"] = g_str
                            raw_items_by_url[u] = it_dict
                except Exception:
                    pass

        fetch_tasks = []
        for s in target_sites[:3]:
            # Always search primary identified term first
            primary_term = search_terms_to_try[0] if search_terms_to_try else clean_q
            fetch_tasks.append(_fetch_from_site(s, primary_term))
            # If the user's raw query is short and different, also try it
            if len(search_terms_to_try) > 1 and len(clean_q.split()) <= 3 and clean_q != primary_term:
                fetch_tasks.append(_fetch_from_site(s, clean_q))

        if fetch_tasks:
            await asyncio.gather(*fetch_tasks, return_exceptions=True)

        # 4. Multi-Signal Relevance Scoring & Ranking
        scored_items: List[Dict[str, Any]] = []
        meaningful_q_tokens = set(norm_q.meaningful_tokens)

        for it in raw_items_by_url.values():
            t_raw = it.get("title", "")
            t_clean = normalize_title(t_raw).lower()
            t_tokens = set(re.findall(r'[a-zA-Z0-9]+', t_clean))
            t_meaningful = t_tokens - STOPWORDS

            score = 0.0
            reasons = []

            # 4a. Hard Genre Mismatch Check
            item_genre = str(it.get("genre", "")).upper()
            if target_genre:
                tg_upper = target_genre.upper()
                if tg_upper in ("CDRAMA", "KDRAMA", "NOLLYWOOD", "BOLLYWOOD", "ANIME"):
                    if item_genre and item_genre not in (tg_upper, "ALL", "MOVIE") and tg_upper not in item_genre:
                        score -= 80.0  # Cross-genre contamination penalty

            # 4b. Exact and fuzzy title similarity
            if t_clean == clean_q.lower() or t_clean == norm_q.clean:
                score += 55.0
                reasons.append("Exact Title Match")
            elif compute_string_similarity(clean_q, t_clean) >= 0.85:
                score += 45.0
                reasons.append("High Title Similarity")
            elif compute_string_similarity(clean_q, t_clean) >= 0.70:
                score += 30.0
                reasons.append("Similar Title")

            # 4c. Match with AI Primary Identified Title
            if analysis.primary_title:
                sim_pri = compute_string_similarity(analysis.primary_title, t_clean)
                if sim_pri >= 0.85:
                    score += 50.0
                    reasons.append(f"Identified Title Match ('{analysis.primary_title}')")
                elif sim_pri >= 0.70:
                    score += 35.0
                    reasons.append(f"Close to Identified Title ('{analysis.primary_title}')")

            # 4d. Match with alternate identified titles / corrected title
            for alt_t in (analysis.target_titles or []):
                sim_alt = compute_string_similarity(alt_t, t_clean)
                if sim_alt >= 0.85:
                    score += 40.0
                    reasons.append(f"Matched Alternate Title ('{alt_t}')")
                    break

            # 4e. Meaningful Token Overlap (Stopwords excluded!)
            if meaningful_q_tokens and t_meaningful:
                overlap = len(meaningful_q_tokens & t_meaningful)
                if overlap > 0:
                    score += min(25.0, overlap * 8.0)
                    reasons.append("Keyword Match")

            # 4f. Plot / Entity Keywords Match
            plot_hits = sum(1 for kw in analysis.plot_keywords if kw.lower() in t_clean)
            if plot_hits > 0:
                score += min(15.0, plot_hits * 5.0)
                reasons.append("Plot Keyword Match")

            # 4g. Season Alignment
            if norm_q.season is not None:
                ep_text = str(it.get("episodes", "")) + " " + t_raw
                s_found = re.search(r'\b(?:season|s)\s*0*(\d{1,2})\b', ep_text, re.IGNORECASE)
                if s_found:
                    found_season = int(s_found.group(1))
                    if found_season == norm_q.season:
                        score += 20.0
                        reasons.append(f"Season {norm_q.season} Match")
                    else:
                        score -= 25.0

            # 4h. Content Type Alignment (Movie vs Series)
            is_item_series = (
                "/watch-series" in str(it.get("url", "")).lower() or
                "episodes" in str(it.get("episodes", "")).lower() or
                "season" in str(it.get("episodes", "")).lower() or
                item_genre in ("KDRAMA", "CDRAMA", "ANIME")
            )
            if norm_q.is_series_intent or analysis.content_type == "series":
                if is_item_series:
                    score += 10.0
                else:
                    score -= 10.0
            elif norm_q.is_movie_intent or analysis.content_type == "movie":
                if not is_item_series:
                    score += 10.0
                else:
                    score -= 10.0

            # 4i. Genre Alignment Bonus
            if target_genre and item_genre and target_genre.upper() in item_genre:
                score += 15.0
                reasons.append(f"Genre Alignment ({target_genre})")

            # 4j. Artwork presence bonus
            if it.get("poster") and str(it["poster"]).startswith("http"):
                score += 5.0

            # Confidence Gating: DISCARD anything below 35.0!
            if score < 35.0:
                continue

            confidence = min(0.99, round(score / 90.0, 2))
            item_out = dict(it)
            item_out["match_score"] = round(score, 1)
            item_out["confidence"] = confidence
            item_out["match_reasons"] = reasons
            scored_items.append(item_out)

        # Sort descending by match_score
        scored_items.sort(key=lambda x: x["match_score"], reverse=True)

        # Separate High Confidence vs Suggestions
        high_confidence = [it for it in scored_items if it["confidence"] >= 0.60]
        suggestions = [it for it in scored_items if it["confidence"] < 0.60]

        # 5. Missing artwork enrichment for top results
        async def _enrich(it):
            if not it.get("poster"):
                try:
                    p = await asyncio.wait_for(resolve_poster_for_title(it.get("title", ""), it.get("genre", "")), timeout=1.5)
                    if p:
                        it["poster"] = p
                except Exception:
                    pass

        await asyncio.gather(*[_enrich(it) for it in (high_confidence + suggestions)[:8]], return_exceptions=True)

        # 6. Formulate Honest Response (No hallucinations, no irrelevant leaks)
        explanation = analysis.explanation
        did_you_mean = analysis.did_you_mean
        if not did_you_mean and analysis.primary_title and analysis.primary_title.lower() != clean_q.lower():
            did_you_mean = analysis.primary_title

        if not high_confidence and not suggestions and analysis.primary_title:
            explanation = f"Identified '{analysis.primary_title}' ({analysis.genre or 'Movie/Series'}), but it is not currently available in our catalogue."

        result_payload = {
            "query": clean_q,
            "intent": analysis.intent,
            "did_you_mean": did_you_mean,
            "explanation": explanation,
            "high_confidence_matches": high_confidence[:limit],
            "suggestions": suggestions[:limit],
            "total_count": len(high_confidence) + len(suggestions)
        }

        AI_SEARCH_CACHE[cache_key] = (time.time(), result_payload)
        return result_payload


ai_search_engine = AISearchEngine()
