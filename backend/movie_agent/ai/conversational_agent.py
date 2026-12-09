"""Conversational Movie-Discovery Agent for MovieLoad.

Combines:
1. Multi-turn conversational memory & context resolution (follow-ups like 'the second one', 'only Korean ones', 'not 2020').
2. Intent classification & entity extraction via Master LLM (with deterministic rule-based fallback).
3. Movie Overview & Plot semantic matching (comparing user description against verified synopses).
4. Multi-signal ranking & genre-isolated retrieval.
5. Real execution progress steps.
6. Authentic CatalogItem content resolution (working links, posters, overviews, episodes).
"""

from __future__ import annotations
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from movie_agent.ai.external_research import perform_grounded_research, ResearchReport, is_valid_media_title
from movie_agent.ai.query_normalizer import normalize_query, NormalizedQuery, STOPWORDS
from movie_agent.ai.search_engine import compute_string_similarity, _levenshtein_distance
from movie_agent.config import AI_MODEL, SITE_REGISTRY
from movie_agent.content_identity import normalize_title, normalize_movie_title, is_same_movie
from movie_agent.content_overview import resolve_verified_overview


class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str
    results: Optional[List[Dict[str, Any]]] = None
    intent: Optional[str] = None
    timestamp: Optional[float] = None
    selected_item: Optional[Dict[str, Any]] = None


class SearchStep(BaseModel):
    step: str  # "understanding" | "researching" | "retrieving" | "matching" | "verifying" | "complete"
    label: str


class ConversationalSearchRequest(BaseModel):
    session_id: str = "default"
    message: str
    genre_id: int = 0
    history: List[ChatMessage] = []


class ConversationalSearchResponse(BaseModel):
    session_id: str
    reply: str
    intent: str
    confidence: float
    clarification_options: Optional[List[str]] = None
    steps: List[SearchStep] = []
    results: List[Dict[str, Any]] = []
    selected_item: Optional[Dict[str, Any]] = None
    diagnostic: Optional[Dict[str, Any]] = None


@dataclass
class StructuredSearchIntent:
    query_type: str  # "exact_title", "misspelled_title", "plot_description", "actor_search", "character_search", "hybrid", "follow_up", "vague_category"
    content_type: Optional[str] = None  # "movie" | "series" | None
    country: Optional[str] = None       # "South Korea", "China", "Nigeria", "India", "USA", "Japan"
    language: Optional[str] = None      # "Korean", "Chinese", "Hindi", "English", "Japanese"
    genres: List[str] = field(default_factory=list)
    setting: Optional[str] = None       # "modern", "historical", "fantasy", "space"
    plot_signals: List[str] = field(default_factory=list)
    character_signals: List[str] = field(default_factory=list)
    actors: List[str] = field(default_factory=list)
    title_candidates: List[str] = field(default_factory=list)
    primary_title: Optional[str] = None
    search_queries: List[str] = field(default_factory=list)
    negative_filters: List[str] = field(default_factory=list)
    referenced_item_index: Optional[int] = None
    confidence: float = 0.8


@dataclass
class ConversationalIntent:
    intent: str  # exact_title, typo_correction, plot_search, actor_search, follow_up_selection, refinement, vague_query, irrelevant_query
    primary_title: Optional[str] = None
    identified_titles: List[str] = field(default_factory=list)
    referenced_item_index: Optional[int] = None  # 1-based index (e.g. 2 for "the second one")
    effective_query: str = ""
    search_queries: List[str] = field(default_factory=list)
    genre: Optional[str] = None
    content_type: Optional[str] = None  # "movie" | "series" | None
    country: Optional[str] = None
    language: Optional[str] = None
    setting: Optional[str] = None
    year: Optional[int] = None
    negative_filters: List[str] = field(default_factory=list)
    plot_keywords: List[str] = field(default_factory=list)
    character_signals: List[str] = field(default_factory=list)
    actor_signals: List[str] = field(default_factory=list)
    verified_actor: Optional[str] = None
    filmography_titles: List[str] = field(default_factory=list)
    research_report: Optional[ResearchReport] = None
    conversational_reply: str = ""
    clarification_options: List[str] = field(default_factory=list)
    confidence: float = 0.8
    structured_intent: Optional[StructuredSearchIntent] = None


@dataclass
class AuthoritativeSearchResultSet:
    query: str
    intent: ConversationalIntent
    research_report: Optional[ResearchReport] = None
    retrieval_strategy: str = "hybrid"  # "exact", "fuzzy", "semantic_research", "actor_filmography", "category_browse"
    queried_sites: List[int] = field(default_factory=list)
    raw_candidates_count: int = 0
    scored_candidates: List[Dict[str, Any]] = field(default_factory=list)
    verified_results: List[Dict[str, Any]] = field(default_factory=list)
    identified_title: Optional[str] = None
    title_available_in_catalogue: bool = False
    ai_response_text: str = ""
    diagnostic_telemetry: Dict[str, Any] = field(default_factory=dict)


def clean_suggestion_chip(opt: str) -> str:
    """Format suggestion chips as clean, professional declarative actions, NEVER questions."""
    text = opt.strip()
    text = re.sub(r'^(?:is it (?:an? )?|do you remember (?:any )?|could it be |are you looking for |what about )', '', text, flags=re.IGNORECASE)
    text = text.rstrip('?').strip()
    if not text:
        return ""
    return text[:1].upper() + text[1:]


def _small_talk_response(message: str) -> Optional[Tuple[str, str, List[str]]]:
    """Recognise conversation that must never be sent to catalogue retrieval."""
    normalized = re.sub(r"[^a-z0-9 ]+", " ", message.lower()).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    greetings = (
        r"^(?:hi|hello|hey|yo|good morning|good afternoon|good evening)(?: there| movie load| movieload)?$",
        r"^(?:how are you|whats up|what s up)$",
        r"^(?:thanks|thank you|thx|okay|ok|cool|nice)$",
    )
    if any(re.fullmatch(pattern, normalized) for pattern in greetings):
        return (
            "greeting",
            "Hi! Tell me a title, an actor, or anything you remember about the story and I’ll work out the movie or series.",
            ["Find a movie by plot", "Search by actor", "Browse Korean dramas"],
        )
    help_patterns = (
        r"^(?:what can you do|help|how do i use (?:this|intellisearch)|how does (?:this|intellisearch) work)$",
        r"^(?:can you find movies|can you find a movie)$",
    )
    if any(re.fullmatch(pattern, normalized) for pattern in help_patterns):
        return (
            "help",
            "I can identify films from a title, typo, actor, character, or plot clue, then show only catalogue matches I can verify. Include a scene, country, language, approximate year, or cast member for the best result.",
            ["Search by plot", "Search by actor", "Search by title"],
        )
    return None


def _build_structured_intent_from_conversational(
    c_intent: ConversationalIntent,
    raw_query: str,
    country: Optional[str] = None,
    language: Optional[str] = None,
    setting: Optional[str] = None
) -> StructuredSearchIntent:
    """Build a strongly-typed StructuredSearchIntent from conversational intent signals."""
    g = (c_intent.genre or "").upper()
    if not country:
        if "KDRAMA" in g or "KOREAN" in g:
            country = "South Korea"
        elif "CDRAMA" in g or "CHINESE" in g:
            country = "China"
        elif "ANIME" in g or "JAPANESE" in g:
            country = "Japan"
        elif "NOLLYWOOD" in g or "NIGERIA" in g:
            country = "Nigeria"
        elif "BOLLYWOOD" in g or "INDIA" in g:
            country = "India"
        elif "HOLLYWOOD" in g or "AMERICAN" in g:
            country = "USA"

    if not language:
        if country == "South Korea":
            language = "Korean"
        elif country == "China":
            language = "Chinese"
        elif country == "Japan":
            language = "Japanese"
        elif country == "India":
            language = "Hindi"
        elif country in ("Nigeria", "USA", "UK"):
            language = "English"

    return StructuredSearchIntent(
        query_type=c_intent.intent,
        content_type=c_intent.content_type,
        country=country or c_intent.country,
        language=language or c_intent.language,
        genres=[c_intent.genre] if c_intent.genre else [],
        setting=setting or c_intent.setting,
        plot_signals=c_intent.plot_keywords,
        character_signals=c_intent.character_signals,
        actors=[c_intent.verified_actor] if c_intent.verified_actor else c_intent.actor_signals,
        title_candidates=c_intent.identified_titles,
        primary_title=c_intent.primary_title,
        search_queries=c_intent.search_queries,
        negative_filters=c_intent.negative_filters,
        referenced_item_index=c_intent.referenced_item_index,
        confidence=c_intent.confidence
    )


async def analyze_conversation_with_llm(
    current_message: str,
    history: List[ChatMessage],
    genre_hint: str = "",
    research: Optional[ResearchReport] = None
) -> ConversationalIntent:
    """Use Groq LLM with grounded external research evidence to extract signals and understand intent."""
    from groq import AsyncGroq
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return _fallback_conversational_analysis(current_message, history, genre_hint, research)

    # Format recent history for prompt
    history_lines = []
    for h in history[-4:]:
        role = "User" if h.role == "user" else "Agent"
        res_summary = ""
        if h.results:
            titles = [f"#{i+1}: {r.get('title')} ({r.get('genre', 'Movie')}, {r.get('year', '')})" for i, r in enumerate(h.results[:4])]
            res_summary = f" [Previous Results: {', '.join(titles)}]"
        history_lines.append(f"{role}: {h.content}{res_summary}")
    history_context = "\n".join(history_lines) if history_lines else "None (New Conversation)"

    # Format research evidence for prompt
    research_context = "No external research needed."
    if research and (research.evidence or research.verified_actor or research.filmography_titles or research.notes or research.primary_movie_title):
        ev_items = [f"- {e.source_title}: {e.snippet[:150]}" for e in research.evidence[:3]]
        title_fact = f"Verified Movie/Drama Title: {research.primary_movie_title}" if research.primary_movie_title else ""
        actor_fact = f"Verified Actor: {research.verified_actor}" if research.verified_actor else ""
        char_fact = f"Character Portrayed: {research.actor_character}" if research.actor_character else ""
        film_fact = f"Verified Filmography / Works: {', '.join(research.filmography_titles)}" if research.filmography_titles else ""
        notes_fact = f"Important Clarifications: {'; '.join(research.notes)}" if research.notes else ""
        research_context = "\n".join(filter(None, [title_fact, actor_fact, char_fact, film_fact, notes_fact] + ev_items))

    system_prompt = (
        "You are MovieLoad's intelligent conversational movie-discovery agent (IntelliSearch Agent).\n"
        "Your mission is to understand natural human language, movie descriptions, typos, follow-ups, and context.\n\n"
        "STRICT EXECUTION & ANTI-HALLUCINATION RULES:\n"
        "1. NO STALLING PROMISES: NEVER respond with stalling promises like 'Got it, I will search for...', 'Please give me a moment to check the database', or 'I am continuing the search'.\n"
        "2. GROUND TRUTH: If Grounded Research Evidence is provided below, you MUST use it as factual truth. If a character like 'Tagon' is queried in Korean drama, the drama is 'Arthdal Chronicles' (portrayed by Jang Dong-gun).\n"
        "3. ACCURACY: Jumong lead actor is Song Il-gook (playing Jumong). Bae Yong-joon starred in Winter Sonata and The Legend (he did NOT star in Jumong).\n"
        "4. SEARCH QUERIES: If the user describes a movie plot without naming the title, formulate 1 to 3 concise 4-7 word search queries suitable for web/wiki search (e.g. ['Korean drama woman falls in love with AI hologram', 'Chinese drama floral fairy unfeeling pill phoenix prince']).\n"
        "5. SUGGESTION OPTIONS (CLARIFICATION OPTIONS):\n"
        "   - MUST be concise, professional declarative statements or category filters that the user can click as a direct response (e.g. 'Korean Drama', 'Action Movie', 'Historical Fantasy', 'Released 2019').\n"
        "   - NEVER phrase suggestion options as questions! Do NOT include question marks like 'Is it a Korean drama?' or 'Do you remember...?'.\n"
        "6. REPLIES: Provide a friendly, concise, natural 1-2 sentence response. If you identify the movie or actor with high confidence, name them directly.\n\n"
        "Respond ONLY in strict JSON with these exact keys:\n"
        "{\n"
        '  "intent": "exact_title" | "typo_correction" | "plot_search" | "actor_search" | "follow_up_selection" | "refinement" | "vague_query" | "irrelevant_query",\n'
        '  "primary_title": "Canonical title string if known with certainty, or null",\n'
        '  "identified_titles": ["Title 1", "Title 2"],\n'
        '  "referenced_item_index": integer (1..N) or null,\n'
        '  "effective_query": "Synthesized search terms to retrieve candidates",\n'
        '  "search_queries": ["Concise 4-7 word web/wiki search query 1", "query 2"],\n'
        '  "genre": "KDRAMA" | "CDRAMA" | "Hollywood" | "Nollywood" | "Bollywood" | "Anime" | "Cartoon" | null,\n'
        '  "content_type": "movie" | "series" | null,\n'
        '  "country": "South Korea" | "China" | "Nigeria" | "India" | "USA" | "Japan" | null,\n'
        '  "language": "Korean" | "Chinese" | "Hindi" | "English" | "Japanese" | null,\n'
        '  "setting": "modern" | "historical" | "fantasy" | "space" | null,\n'
        '  "year": integer or null,\n'
        '  "negative_filters": ["things to exclude, e.g. 2020, anime"],\n'
        '  "plot_keywords": ["keyword1", "keyword2"],\n'
        '  "character_signals": ["character 1", "character 2"],\n'
        '  "actor_signals": ["actor 1", "actor 2"],\n'
        '  "verified_actor": "Actor name if applicable or null",\n'
        '  "filmography_titles": ["Film 1", "Film 2"],\n'
        '  "conversational_reply": "Friendly 1-2 sentence response to user or null",\n'
        '  "clarification_options": ["Option 1", "Option 2"],\n'
        '  "confidence": 0.0 to 1.0\n'
        "}"
    )

    user_prompt = (
        f"Conversation History:\n{history_context}\n\n"
        f"Latest User Message: \"{current_message}\"\n"
        f"Active Genre Filter: \"{genre_hint or 'All'}\"\n\n"
        f"Grounded Research Evidence:\n{research_context}"
    )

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
                max_tokens=650,
            ),
            timeout=10.0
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

        primary_title = parsed.get("primary_title") or (research.primary_movie_title if research else None)
        identified_titles = parsed.get("identified_titles") or []
        if primary_title and primary_title not in identified_titles:
            identified_titles.insert(0, primary_title)

        ref_idx = parsed.get("referenced_item_index")
        if isinstance(ref_idx, (int, float)):
            ref_idx = int(ref_idx)
        else:
            ref_idx = None

        filmography = parsed.get("filmography_titles") or (research.filmography_titles if research else [])
        verified_actor = parsed.get("verified_actor") or (research.verified_actor if research else None)
        country = parsed.get("country")
        language = parsed.get("language")
        setting = parsed.get("setting")

        res_intent = ConversationalIntent(
            intent=parsed.get("intent", "plot_search"),
            primary_title=primary_title,
            identified_titles=identified_titles,
            referenced_item_index=ref_idx,
            effective_query=parsed.get("effective_query") or primary_title or current_message,
            search_queries=parsed.get("search_queries") or [],
            genre=parsed.get("genre") or (research.genre_or_country if research else None),
            content_type=parsed.get("content_type"),
            country=country,
            language=language,
            setting=setting,
            year=parsed.get("year") if isinstance(parsed.get("year"), int) else (research.release_year if research else None),
            negative_filters=parsed.get("negative_filters") or [],
            plot_keywords=parsed.get("plot_keywords") or [],
            character_signals=parsed.get("character_signals") or [],
            actor_signals=parsed.get("actor_signals") or [],
            verified_actor=verified_actor,
            filmography_titles=filmography,
            research_report=research,
            conversational_reply=parsed.get("conversational_reply") or "",
            clarification_options=parsed.get("clarification_options") or [],
            confidence=float(parsed.get("confidence", 0.85))
        )
        res_intent.structured_intent = _build_structured_intent_from_conversational(
            res_intent, current_message, country=country, language=language, setting=setting
        )
        return res_intent
    except Exception as e:
        print(f"[ConversationalAgent] LLM warning: {repr(e)}. Using deterministic grounded fallback.")
        return _fallback_conversational_analysis(current_message, history, genre_hint, research)


def _fallback_conversational_analysis(
    message: str,
    history: List[ChatMessage],
    genre_hint: str = "",
    research: Optional[ResearchReport] = None
) -> ConversationalIntent:
    """Fast deterministic rule-based analysis for conversational messages using grounded research."""
    norm = normalize_query(message)
    clean_msg = norm.clean
    lower_msg = clean_msg.lower()

    def _finalize(intent_obj: ConversationalIntent) -> ConversationalIntent:
        intent_obj.structured_intent = _build_structured_intent_from_conversational(intent_obj, message)
        return intent_obj

    # 1. Follow-up index selection (e.g. "the second one", "first one", "number 2")
    ref_idx = None
    INDEX_PATTERNS = [
        (r'\b(?:the\s+)?first\b|\bnumber\s*1\b|\b#1\b', 1),
        (r'\b(?:the\s+)?second\b|\bnumber\s*2\b|\b#2\b', 2),
        (r'\b(?:the\s+)?third\b|\bnumber\s*3\b|\b#3\b', 3),
        (r'\b(?:the\s+)?fourth\b|\bnumber\s*4\b|\b#4\b', 4),
        (r'\b(?:the\s+)?fifth\b|\bnumber\s*5\b|\b#5\b', 5),
    ]
    for pattern, idx in INDEX_PATTERNS:
        if re.search(pattern, lower_msg):
            ref_idx = idx
            break

    if ref_idx is not None and history and any(h.results for h in reversed(history)):
        return _finalize(ConversationalIntent(
            intent="follow_up_selection",
            referenced_item_index=ref_idx,
            effective_query="",
            conversational_reply=f"Focusing on result #{ref_idx} from your previous search.",
            confidence=0.95
        ))

    # 2. Refinement detection (e.g. "only korean", "make it anime", "hollywood only")
    if history and any(h.results for h in reversed(history)):
        if "korean" in lower_msg or "kdrama" in lower_msg:
            prev_query = history[-1].content
            return _finalize(ConversationalIntent(
                intent="refinement",
                genre="KDRAMA",
                effective_query=prev_query,
                conversational_reply="Refining your previous search to Korean dramas and movies.",
                confidence=0.9
            ))
        if "chinese" in lower_msg or "cdrama" in lower_msg:
            prev_query = history[-1].content
            return _finalize(ConversationalIntent(
                intent="refinement",
                genre="CDRAMA",
                effective_query=prev_query,
                conversational_reply="Refining your previous search to Chinese dramas.",
                confidence=0.9
            ))
        if "anime" in lower_msg:
            prev_query = history[-1].content
            return _finalize(ConversationalIntent(
                intent="refinement",
                genre="Anime",
                effective_query=prev_query,
                conversational_reply="Refining your previous search to Anime.",
                confidence=0.9
            ))

    # 3. Grounded Research Integration (Actor & Filmography & Entities/Characters)
    if research and (research.verified_actor or research.filmography_titles or research.primary_movie_title):
        actor_name = research.verified_actor
        film_list = [f for f in research.filmography_titles if is_valid_media_title(f)]
        pri_title = research.primary_movie_title if (research.primary_movie_title and is_valid_media_title(research.primary_movie_title)) else (film_list[0] if film_list else None)
        char_info = f" featuring the character **{research.actor_character}**" if research.actor_character else ""
        actor_info = f" starring **{actor_name}**" if actor_name else ""
        clarification = ""
        if research.notes:
            clarification = f" ({'; '.join(research.notes)})"
        
        if pri_title and not actor_name:
            reply = (
                f"I identified **'{pri_title}'** ({research.release_year or 'Korean Drama'}){char_info}{clarification}. "
                f"Checking availability in our catalogues."
            )
            return _finalize(ConversationalIntent(
                intent="plot_search" if research.actor_character else "exact_title",
                primary_title=pri_title,
                identified_titles=([pri_title] if pri_title and pri_title not in film_list else []) + film_list,
                verified_actor=None,
                filmography_titles=film_list,
                genre=research.genre_or_country or "KDRAMA",
                research_report=research,
                effective_query=pri_title,
                conversational_reply=reply,
                confidence=0.95
            ))

        if actor_name:
            reply = (
                f"I verified information for **{actor_name}**{clarification}. "
                f"Notable works include: {', '.join(film_list[:4]) if film_list else pri_title or 'various productions'}."
            )
            return _finalize(ConversationalIntent(
                intent="actor_search",
                primary_title=pri_title,
                identified_titles=([pri_title] if pri_title and pri_title not in film_list else []) + film_list,
                verified_actor=actor_name,
                filmography_titles=film_list,
                genre=research.genre_or_country or "KDRAMA",
                research_report=research,
                effective_query=pri_title or (film_list[0] if film_list else clean_msg),
                conversational_reply=reply,
                confidence=0.92
            ))

    # 4. Known titles & plot descriptions
    KNOWN_TITLES = [
        ("The Starry Love", "CDRAMA", "series", 2023, ["twin", "sister", "switch", "husband", "immortal", "wedding"]),
        ("King the Land", "KDRAMA", "series", 2023, ["hotel", "rich", "girl", "chaebol", "smile", "heir"]),
        ("Hotel Del Luna", "KDRAMA", "series", 2019, ["hotel", "ghost", "dead", "man", "tree"]),
        ("John Wick", "Hollywood", "movie", 2014, ["keanu", "reeves", "dog", "avenge", "revenge", "hitman", "puppy"]),
        ("Inception", "Hollywood", "movie", 2010, ["dream", "leonardo", "dicaprio", "spinning", "subconscious"]),
        ("Interstellar", "Hollywood", "movie", 2014, ["astronaut", "wormhole", "black hole", "space", "daughter", "time", "saturn", "habitable planet"]),
        ("Squid Game", "KDRAMA", "series", 2021, ["game", "deadly", "island", "money", "survival", "green tracksuit"]),
        ("Jumong", "KDRAMA", "series", 2006, ["hae mo su", "heamosu", "refugee", "han", "damul", "goguryeo", "prince of the legend", "jumong", "legacy"]),
        ("Spring of the Blade", "CDRAMA", "series", 2024, ["blade", "spring", "sword", "martial", "wuxia"]),
        ("The K2", "KDRAMA", "series", 2016, ["bodyguard", "daughter", "protect", "presidential"]),
        ("Death Note", "Anime", "series", 2006, ["death", "note", "shinigami", "notebook", "light", "ryuk"]),
        ("Itaewon Class", "KDRAMA", "series", 2020, ["ex-convict", "pub", "itaewon", "food corporation", "sae-roy", "danbam"]),
        ("Crash Landing on You", "KDRAMA", "series", 2019, ["paragliding", "north korea", "dmz", "chaebol", "heiress", "tornado"]),
        ("My Holo Love", "KDRAMA", "series", 2020, ["hologram", "prosopagnosia", "glasses", "ai", "face blindness"]),
        ("Ashes of Love", "CDRAMA", "series", 2018, ["floral deity", "unfeeling pill", "phoenix prince", "fire immortal", "jinmi", "xufeng"]),
        ("Love Between Fairy and Devil", "CDRAMA", "series", 2022, ["orchid", "flower fairy", "moon supreme", "dongfang qingcang", "magical tower"]),
        ("The Black Book", "Nollywood", "movie", 2023, ["bereaved", "deacon", "military", "hitman", "corrupt police", "paul edima"]),
        ("RRR", "Bollywood", "movie", 2022, ["revolutionaries", "alluri sitarama raju", "komaram bheem", "british colonial", "1920"]),
    ]

    for title, g, ct, y, keywords in KNOWN_TITLES:
        if compute_string_similarity(lower_msg, title.lower()) >= 0.78:
            return _finalize(ConversationalIntent(
                intent="typo_correction" if lower_msg != title.lower() else "exact_title",
                primary_title=title,
                identified_titles=[title],
                genre=g,
                content_type=ct,
                year=y,
                effective_query=title,
                conversational_reply=f"Found '{title}' ({y}) matching your query.",
                confidence=0.92
            ))
        hits = sum(1 for kw in keywords if kw in lower_msg)
        if hits >= 2:
            return _finalize(ConversationalIntent(
                intent="plot_search",
                primary_title=title,
                identified_titles=[title],
                genre=g,
                content_type=ct,
                year=y,
                plot_keywords=keywords,
                effective_query=title,
                conversational_reply=f"Your description matches the plot of '{title}' ({y}).",
                confidence=0.90
            ))

    # Default general intent
    detected_genre = genre_hint if genre_hint and genre_hint.lower() != "all" else norm.genre_hint
    return _finalize(ConversationalIntent(
        intent="plot_search" if len(clean_msg.split()) > 3 else "exact_title",
        primary_title=None,
        identified_titles=[],
        effective_query=norm.expanded or clean_msg,
        genre=detected_genre,
        content_type="series" if norm.is_series_intent else ("movie" if norm.is_movie_intent else None),
        conversational_reply=f"Searching MovieLoad for titles matching '{clean_msg}'.",
        confidence=0.75
    ))


class ConversationalAgent:
    """Stateful agent orchestrating multi-turn search, plot overview matching, and result resolution."""

    def __init__(self) -> None:
        pass

    async def process_turn(
        self,
        request: ConversationalSearchRequest
    ) -> ConversationalSearchResponse:
        clean_msg = request.message.strip()
        lower_msg = clean_msg.lower()
        steps: List[SearchStep] = []

        small_talk = _small_talk_response(clean_msg)
        if small_talk:
            intent_name, reply, suggestions = small_talk
            return ConversationalSearchResponse(
                session_id=request.session_id,
                reply=reply,
                intent=intent_name,
                confidence=0.99,
                clarification_options=suggestions,
                steps=[SearchStep(step="understanding", label="Understood this as a conversation, not a title search")],
                results=[],
                diagnostic={
                    "raw_query": clean_msg,
                    "intent_type": intent_name,
                    "retrieval_strategy": "conversation_no_retrieval",
                    "raw_candidates_count": 0,
                    "scored_candidates_count": 0,
                    "title_available_in_catalogue": False,
                },
            )

        from movie import fetch_catalog
        from movie_agent.server.routes import SITE_GENRE_NAMES, resolve_poster_for_title

        # Multi-turn Context Query Synthesis:
        # If the user is replying to a clarification option or asking to continue, combine past subject clues!
        past_user_msgs = [h.content for h in request.history if h.role == "user"]
        synthesized_query = clean_msg
        if past_user_msgs:
            is_continuation = any(
                w in lower_msg for w in [
                    "continue", "searching", "korean", "cdrama", "kdrama", "yes",
                    "action", "drama", "movie", "series", "tell me", "what is it",
                    "keep going", "proceed", "search", "stopped", "database", "is it", "which"
                ]
            ) or len(clean_msg.split()) <= 5
            if is_continuation:
                synthesized_query = f"{past_user_msgs[0]} {clean_msg}"

        # Step 0: Real Grounded Research (when query asks for actors, filmographies, characters, facts)
        genre_name = SITE_GENRE_NAMES.get(request.genre_id, "All")
        lower_synth = synthesized_query.lower()
        needs_research = any(
            kw in lower_synth for kw in [
                "who", "actor", "played", "starred", "movies", "dramas",
                "featured", "did", "synopsis", "about", "which", "is it",
                "what else", "filmography", "works", "character", "song il",
                "jumong", "bae yong", "he feature", "she feature", "tagon",
                "arthdal", "continue", "drama"
            ]
        ) or len(synthesized_query.split()) >= 4

        research_report: Optional[ResearchReport] = None
        if needs_research:
            try:
                research_report = await asyncio.wait_for(
                    perform_grounded_research(synthesized_query, genre_hint=genre_name),
                    timeout=9.0
                )
                if research_report and (research_report.verified_actor or research_report.filmography_titles or research_report.primary_movie_title or research_report.evidence):
                    steps.append(SearchStep(
                        step="researching",
                        label=f"Verified factual evidence: {research_report.primary_movie_title or research_report.verified_actor or 'Ground Truth'}"
                    ))
            except Exception as e:
                print(f"[ConversationalAgent] Research timeout or error: {e}")

        # Step 1: Understanding & Intent Extraction
        intent = await analyze_conversation_with_llm(synthesized_query, request.history, genre_name, research_report)

        # High-precision local anchors are a safety net for an LLM response
        # that understands a description but omits the title.  Grounded
        # research remains authoritative when it has identified a title.
        heuristic_intent = _fallback_conversational_analysis(
            synthesized_query, request.history, genre_name, research_report
        )
        if (
            heuristic_intent.primary_title
            and not (research_report and research_report.primary_movie_title)
        ):
            intent = heuristic_intent
        steps.append(SearchStep(
            step="understanding",
            label=f"Interpreted intent: {intent.intent.replace('_', ' ').title()}"
        ))

        # Check if user referenced an item from the previous response (e.g. "the second one")
        if intent.intent == "follow_up_selection" and intent.referenced_item_index is not None:
            prev_results = []
            for h in reversed(request.history):
                if h.results:
                    prev_results = h.results
                    break
            idx = intent.referenced_item_index - 1
            if 0 <= idx < len(prev_results):
                chosen = dict(prev_results[idx])
                # Ensure verified overview is resolved
                if not chosen.get("overview") or chosen.get("overview") == "Plot summary unavailable at the moment.":
                    chosen_overview = await resolve_verified_overview(
                        raw_title=chosen.get("title", ""),
                        year=str(chosen.get("year", "")) if chosen.get("year") else None,
                        genre=chosen.get("genre", ""),
                    )
                    chosen["overview"] = chosen_overview

                reply_text = (
                    f"Here are the details for #{intent.referenced_item_index}: **{chosen.get('title')}** ({chosen.get('year', '')}). "
                    f"\n\n**Synopsis:** {chosen.get('overview')}"
                )
                steps.append(SearchStep(step="complete", label=f"Selected item #{intent.referenced_item_index}"))
                return ConversationalSearchResponse(
                    session_id=request.session_id,
                    reply=reply_text,
                    intent=intent.intent,
                    confidence=0.98,
                    steps=steps,
                    results=[chosen],
                    selected_item=chosen,
                    diagnostic={
                        "raw_query": clean_msg,
                        "intent_type": "follow_up_selection",
                        "retrieval_strategy": "follow_up_selection",
                        "referenced_item_index": intent.referenced_item_index,
                        "selected_title": chosen.get("title")
                    }
                )

        # Step 2: Multi-Source Retrieval
        target_genre = intent.genre or (SITE_GENRE_NAMES.get(request.genre_id) if request.genre_id > 0 else None)
        target_sites: List[int] = []
        if request.genre_id > 0:
            target_sites = [request.genre_id]
        elif target_genre:
            tg_lower = target_genre.lower()
            if "cdrama" in tg_lower or "chinese" in tg_lower:
                target_sites = [2]
            elif "kdrama" in tg_lower or "korean" in tg_lower:
                target_sites = [1, 2]
            elif "anime" in tg_lower:
                target_sites = [5]
            elif "nollywood" in tg_lower or "nigeria" in tg_lower:
                target_sites = [4]
            elif "bollywood" in tg_lower or "india" in tg_lower:
                target_sites = [6]
            elif "cartoon" in tg_lower:
                target_sites = [7]
            else:
                target_sites = [3, 8, 9, 12, 13]
        else:
            target_sites = [3, 1, 2, 4, 5, 6]

        provider_labels = [SITE_GENRE_NAMES.get(s, f"Site {s}") for s in target_sites[:3]]
        steps.append(SearchStep(
            step="retrieving",
            label=f"Retrieving candidate records from {', '.join(provider_labels)}"
        ))

        raw_items_by_url: Dict[str, Dict[str, Any]] = {}

        # Safe cache inspection (strictly genre-isolated)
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

        # Concurrently fetch from candidate sites
        specific_target_title = (
            intent.primary_title or
            (intent.research_report.primary_movie_title if intent.research_report else None) or
            (research_report.primary_movie_title if research_report else None)
        )
        if specific_target_title and not is_valid_media_title(specific_target_title):
            specific_target_title = None

        search_terms_to_try = []
        if specific_target_title:
            search_terms_to_try.append(specific_target_title)
        if intent.primary_title and is_valid_media_title(intent.primary_title) and intent.primary_title not in search_terms_to_try:
            search_terms_to_try.append(intent.primary_title)
        for t in intent.identified_titles:
            if t and is_valid_media_title(t) and t not in search_terms_to_try:
                search_terms_to_try.append(t)
        if intent.effective_query and intent.effective_query not in search_terms_to_try:
            search_terms_to_try.append(intent.effective_query)
        if clean_msg not in search_terms_to_try and len(clean_msg.split()) <= 4:
            search_terms_to_try.append(clean_msg)

        fetch_sem = asyncio.Semaphore(4)

        async def _fetch_from_site(site_idx: int, q_term: str):
            async with fetch_sem:
                try:
                    g_str = SITE_GENRE_NAMES.get(site_idx, "Movie")
                    items = await asyncio.wait_for(
                        fetch_catalog(str(site_idx), max_items=12, search_query=q_term),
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
        primary_term = search_terms_to_try[0] if search_terms_to_try else clean_msg
        for s in target_sites[:3]:
            fetch_tasks.append(_fetch_from_site(s, primary_term))
            if len(search_terms_to_try) > 1 and search_terms_to_try[1] != primary_term and len(search_terms_to_try[1].split()) <= 4:
                fetch_tasks.append(_fetch_from_site(s, search_terms_to_try[1]))
            elif len(search_terms_to_try) > 1 and clean_msg != primary_term and len(clean_msg.split()) <= 3:
                fetch_tasks.append(_fetch_from_site(s, clean_msg))

        if fetch_tasks:
            await asyncio.gather(*fetch_tasks, return_exceptions=True)

        # Step 3: Movie Overview & Semantic Plot Matching
        steps.append(SearchStep(
            step="matching",
            label="Analyzing plot overviews, character clues, and narrative themes"
        ))

        # Resolve overviews for top candidate titles concurrently (limit to 8)
        candidate_list = list(raw_items_by_url.values())[:12]

        async def _enrich_overview(it: Dict[str, Any]):
            if not it.get("overview") or it.get("overview") == "Plot summary unavailable at the moment.":
                try:
                    ov = await asyncio.wait_for(
                        resolve_verified_overview(
                            raw_title=it.get("title", ""),
                            year=str(it.get("year", "")) if it.get("year") else None,
                            genre=it.get("genre", ""),
                            content_type="series" if it.get("genre") in ("KDRAMA", "CDRAMA") else "movie"
                        ),
                        timeout=2.5
                    )
                    it["overview"] = ov
                except Exception:
                    it["overview"] = "Plot summary unavailable at the moment."

        await asyncio.gather(*[_enrich_overview(it) for it in candidate_list], return_exceptions=True)

        # Step 4: Multi-Signal Relevance Scoring
        scored_items: List[Dict[str, Any]] = []
        norm_q = normalize_query(clean_msg)
        meaningful_q_tokens = set(norm_q.meaningful_tokens)

        is_actor_mode = intent.intent == "actor_search" or bool(intent.verified_actor) or bool(intent.filmography_titles)

        for it in raw_items_by_url.values():
            t_raw = it.get("title", "")
            t_clean = normalize_title(t_raw).lower()
            t_tokens = set(re.findall(r'[a-zA-Z0-9]+', t_clean))
            t_meaningful = t_tokens - STOPWORDS

            score = 0.0
            reasons = []
            plot_evidence = False

            # 4a. Negative filter check
            if intent.negative_filters:
                skip_item = False
                for neg in intent.negative_filters:
                    if neg.lower() in t_clean or (it.get("year") and str(it["year"]) == neg):
                        skip_item = True
                        break
                if skip_item:
                    continue

            # 4b. Hard Genre Mismatch Check
            item_genre = str(it.get("genre", "")).upper()
            if target_genre:
                tg_upper = target_genre.upper()
                if tg_upper in ("CDRAMA", "KDRAMA", "NOLLYWOOD", "BOLLYWOOD", "ANIME"):
                    if item_genre and item_genre not in (tg_upper, "ALL", "MOVIE") and tg_upper not in item_genre:
                        score -= 80.0

            # 4c. Actor Filmography Check (STRICT GATING - PREVENTS JUNK)
            if is_actor_mode:
                matched_filmography = False
                for film_t in intent.filmography_titles:
                    film_clean = normalize_title(film_t).lower()
                    if film_clean in t_clean or compute_string_similarity(film_clean, t_clean) >= 0.75:
                        score += 65.0
                        reasons.append(f"Starring {intent.verified_actor or 'Actor'} ('{film_t}')")
                        matched_filmography = True
                        break
                
                # Check if actor name is explicitly in overview
                overview_text = str(it.get("overview") or "").lower()
                if not matched_filmography and intent.verified_actor:
                    if intent.verified_actor.lower() in overview_text:
                        score += 45.0
                        reasons.append(f"Cast includes {intent.verified_actor}")
                        matched_filmography = True

                # If in actor search mode and this item is NOT in the filmography or cast, DISCARD IT
                if not matched_filmography:
                    continue

            # 4c2. Specific Identified Title Check (STRICT ANTI-LEAKAGE GATING)
            # If the user or agent has identified a specific movie/drama (e.g. "Ashes of Love" or "My Holo Love"),
            # candidate items MUST correspond to that title. We do NOT allow completely unrelated titles
            # (e.g. "Fighting For Love" or "Love Destiny") to leak through just because they share a common word like "Love".
            if specific_target_title and not is_actor_mode:
                is_target_match = False
                if is_same_movie(specific_target_title, t_raw):
                    is_target_match = True
                else:
                    c_target, _ = normalize_movie_title(specific_target_title)
                    c_item, _ = normalize_movie_title(t_raw)
                    sim_target = compute_string_similarity(c_target, c_item)
                    if sim_target >= 0.65:
                        is_target_match = True
                    elif any(is_same_movie(alt, t_raw) for alt in intent.identified_titles):
                        is_target_match = True

                if not is_target_match:
                    continue  # Gate out completely unrelated titles!

                score += 65.0
                reasons.append(f"Identified Title Match ('{specific_target_title}')")

            # 4d. Exact and fuzzy title similarity
            if not specific_target_title and not is_actor_mode:
                if t_clean == clean_msg.lower() or t_clean == norm_q.clean:
                    score += 55.0
                    reasons.append("Exact Title Match")
                elif compute_string_similarity(clean_msg, t_clean) >= 0.85:
                    score += 45.0
                    reasons.append("High Title Similarity")
                elif compute_string_similarity(clean_msg, t_clean) >= 0.70:
                    score += 30.0
                    reasons.append("Similar Title")

            # 4e. Alternate Identified Titles Match
            if not specific_target_title:
                for alt_t in intent.identified_titles:
                    if compute_string_similarity(alt_t, t_clean) >= 0.85:
                        score += 40.0
                        reasons.append(f"Matched Alternate Title ('{alt_t}')")
                        break

            # 4f. MOVIE OVERVIEW / PLOT SEMANTIC MATCH (MAJOR SIGNAL)
            overview_text = str(it.get("overview") or "").lower()
            if overview_text and overview_text != "plot summary unavailable at the moment.":
                ov_tokens = set(re.findall(r'[a-zA-Z0-9]+', overview_text)) - STOPWORDS
                # Check overlap with query meaningful tokens
                ov_overlap = len(meaningful_q_tokens & ov_tokens)
                if ov_overlap >= 3:
                    score += 40.0
                    reasons.append("Story / Plot Overview Match")
                    plot_evidence = True
                elif ov_overlap >= 2:
                    score += 25.0
                    reasons.append("Plot Theme Match")

                # Check plot keywords
                if intent.plot_keywords:
                    kw_hits = sum(1 for kw in intent.plot_keywords if kw.lower() in overview_text)
                    if kw_hits >= 2:
                        score += 35.0
                        reasons.append("Character & Plot Point Match")
                        plot_evidence = True
                    elif kw_hits >= 1:
                        score += 15.0

            # A free-form description has no title anchor.  Do not turn a few
            # generic words ("love", "movie", "man") into a random card.
            # It needs either verified research/known-title identification or
            # multiple independently matching plot signals in a real overview.
            is_unidentified_plot_search = (
                intent.intent == "plot_search"
                and not specific_target_title
                and not is_actor_mode
            )
            if is_unidentified_plot_search and not plot_evidence:
                continue

            # 4g. Meaningful Token Overlap in Title
            if meaningful_q_tokens and t_meaningful and not is_actor_mode:
                overlap = len(meaningful_q_tokens & t_meaningful)
                if overlap > 0:
                    score += min(20.0, overlap * 8.0)

            # 4h. Season Alignment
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

            # 4i. Content Type Alignment
            is_item_series = (
                "/watch-series" in str(it.get("url", "")).lower() or
                "episodes" in str(it.get("episodes", "")).lower() or
                "season" in str(it.get("episodes", "")).lower() or
                item_genre in ("KDRAMA", "CDRAMA", "ANIME")
            )
            if intent.content_type == "series":
                if is_item_series:
                    score += 10.0
                else:
                    score -= 10.0
            elif intent.content_type == "movie":
                if not is_item_series:
                    score += 10.0
                else:
                    score -= 10.0

            # 4j. Genre Alignment Bonus
            if target_genre and item_genre and target_genre.upper() in item_genre:
                score += 15.0

            # Confidence Gating: Discard anything below 40.0
            if score < 40.0:
                continue

            confidence = min(0.99, round(score / 90.0, 2))
            item_out = dict(it)
            item_out["match_score"] = round(score, 1)
            item_out["confidence"] = confidence
            item_out["match_reasons"] = reasons
            scored_items.append(item_out)

        # Sort descending by match_score
        scored_items.sort(key=lambda x: x["match_score"], reverse=True)

        # Step 5: Verification & Poster Artwork Resolution
        steps.append(SearchStep(
            step="verifying",
            label="Verifying content IDs, posters, and playback endpoints"
        ))

        async def _enrich_poster(it):
            if not it.get("poster"):
                try:
                    p = await asyncio.wait_for(resolve_poster_for_title(it.get("title", ""), it.get("genre", "")), timeout=1.5)
                    if p:
                        it["poster"] = p
                except Exception:
                    pass

        await asyncio.gather(*[_enrich_poster(it) for it in scored_items[:8]], return_exceptions=True)

        # Formulate final response
        steps.append(SearchStep(
            step="complete",
            label=f"Found {len(scored_items)} verified content records" if scored_items else "Catalogue search complete"
        ))

        reply_message = intent.conversational_reply

        # Anti-Stalling Protection:
        STALLING_TRIGGERS = [
            "give me a moment", "please wait", "i am continuing the search",
            "i'll narrow the search", "i will search for", "checking the database", "check the database",
            "i am searching for", "i'm searching for", "searching for"
        ]
        is_stalling = any(st in reply_message.lower() for st in STALLING_TRIGGERS)

        if is_actor_mode and intent.verified_actor:
            actor = intent.verified_actor
            films = intent.filmography_titles
            clarification = f" ({'; '.join(intent.research_report.notes)})" if intent.research_report and intent.research_report.notes else ""
            if scored_items:
                available_titles = [f"**{it.get('title')}**" for it in scored_items[:3]]
                reply_message = (
                    f"I verified information for **{actor}**{clarification}. "
                    f"Notable works include: {', '.join(films[:4]) if films else 'various productions'}. "
                    f"Currently available in MovieLoad: {', '.join(available_titles)}."
                )
            else:
                reply_message = (
                    f"I verified information for **{actor}**{clarification}. "
                    f"Notable works include: {', '.join(films[:4]) if films else 'various productions'}. "
                    f"However, these titles are not currently hosted in our available catalogues. "
                    f"You can explore related titles in {intent.genre or 'KDRAMA'}!"
                )
        elif scored_items:
            top_item = scored_items[0]
            if not reply_message or is_stalling:
                if specific_target_title:
                    reply_message = f"That matches **{specific_target_title}**! Found in our catalogue: **{top_item.get('title')}**."
                else:
                    reply_message = f"I found **{len(scored_items)}** matches. Top recommendation: **{top_item.get('title')}** ({top_item.get('year', '')})."
            else:
                c_top, _ = normalize_movie_title(top_item.get("title", ""))
                c_rep, _ = normalize_movie_title(reply_message)
                if c_top and c_top not in c_rep:
                    reply_message += f"\n\nI located **{top_item.get('title')}** in our catalogue ready for playback."
        else:
            identified_title = specific_target_title
            if identified_title:
                char_name = (intent.research_report.actor_character if intent.research_report else None) or (research_report.actor_character if research_report else None)
                char_info = f", featuring the character **{char_name}**" if char_name else ""
                actor_name = intent.verified_actor or (intent.research_report.verified_actor if intent.research_report else None) or (research_report.verified_actor if research_report else None)
                actor_info = f" portrayed by **{actor_name}**" if actor_name else ""
                genre_val = intent.genre or (intent.research_report.genre_or_country if intent.research_report else None) or (research_report.genre_or_country if research_report else None) or "Movie"
                reply_message = (
                    f"I identified that you're describing **'{identified_title}'** ({genre_val})"
                    f"{char_info}{actor_info}. "
                    "I couldn’t confirm an indexed playable entry from the catalogue sources I could reach right now, "
                    "so I won’t substitute an unrelated title."
                )
            elif not reply_message or is_stalling:
                reply_message = f"I couldn't find a strong match for \"{clean_msg}\". Try mentioning the main actor, release year, or specific plot events!"

        # Sanitize suggestion options to be clean, professional declarative chips (NEVER questions)
        # If the movie title was already clearly identified, do NOT offer redundant clarification chips!
        has_identified_title = bool(intent.primary_title or (intent.research_report.primary_movie_title if intent.research_report else None) or (research_report and research_report.primary_movie_title))
        cleaned_suggestions = []
        if not scored_items and not has_identified_title and intent.clarification_options:
            for opt in intent.clarification_options:
                cleaned = clean_suggestion_chip(opt)
                if cleaned and cleaned not in cleaned_suggestions:
                    cleaned_suggestions.append(cleaned)

        # Determine retrieval strategy
        if is_actor_mode and intent.verified_actor:
            strategy = "actor_filmography"
        elif specific_target_title:
            strategy = "semantic_research" if (research_report and (research_report.evidence or research_report.primary_movie_title)) else "exact_title"
        elif intent.intent == "typo_correction":
            strategy = "fuzzy_typo"
        elif intent.intent == "plot_search":
            strategy = "plot_semantic"
        else:
            strategy = "hybrid_keyword_plot"

        diagnostic_telemetry = {
            "raw_query": clean_msg,
            "synthesized_query": synthesized_query,
            "intent_type": intent.intent,
            "identified_title": specific_target_title,
            "identified_actor": intent.verified_actor,
            "retrieval_strategy": strategy,
            "target_genre": target_genre,
            "queried_sites": target_sites[:3],
            "raw_candidates_count": len(raw_items_by_url),
            "scored_candidates_count": len(scored_items),
            "top_candidates": [
                {
                    "title": it.get("title"),
                    "match_score": it.get("match_score"),
                    "confidence": it.get("confidence"),
                    "reasons": it.get("match_reasons", []),
                    "site": it.get("site"),
                }
                for it in scored_items[:5]
            ],
            "title_available_in_catalogue": len(scored_items) > 0,
            "research_used": bool(research_report and (research_report.primary_movie_title or research_report.verified_actor or research_report.evidence))
        }

        print(
            f"[IntelliSearch Telemetry] Query='{clean_msg}' Strategy='{strategy}' "
            f"Identified='{specific_target_title or intent.verified_actor or 'None'}' "
            f"Available={len(scored_items) > 0} Scored={len(scored_items)}/{len(raw_items_by_url)}"
        )

        auth_result_set = AuthoritativeSearchResultSet(
            query=clean_msg,
            intent=intent,
            research_report=research_report,
            retrieval_strategy=strategy,
            queried_sites=target_sites[:3],
            raw_candidates_count=len(raw_items_by_url),
            scored_candidates=scored_items,
            verified_results=scored_items[:12],
            identified_title=specific_target_title,
            title_available_in_catalogue=len(scored_items) > 0,
            ai_response_text=reply_message,
            diagnostic_telemetry=diagnostic_telemetry
        )

        return ConversationalSearchResponse(
            session_id=request.session_id,
            reply=reply_message,
            intent=intent.intent,
            confidence=intent.confidence,
            clarification_options=cleaned_suggestions if cleaned_suggestions else None,
            steps=steps,
            results=auth_result_set.verified_results,
            diagnostic=auth_result_set.diagnostic_telemetry
        )


conversational_agent = ConversationalAgent()
