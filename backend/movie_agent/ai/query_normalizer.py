"""Query Normalization & Intent Preprocessing for MovieLoad Search Engine.

Handles:
- Capitalization, whitespace, and punctuation normalization.
- Common movie abbreviations (e.g. 'nwh' -> 'no way home', 'eg' -> 'endgame').
- Compound word splitting/joining (e.g. 'spiderman' <-> 'spider-man' <-> 'spider man').
- Season/episode extraction (e.g. 'season 2', 's02', 'ep 5').
- Content type intent (movie vs series).
- Genre and regional hints extraction.
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import List, Optional, Set

# Common title abbreviations mapped to full canonical phrases
TITLE_ABBREVIATIONS = {
    "nwh": "no way home",
    "ffh": "far from home",
    "iw": "infinity war",
    "eg": "endgame",
    "bvs": "batman v superman",
    "lotr": "the lord of the rings",
    "got": "game of thrones",
    "hotd": "house of the dragon",
    "ds9": "deep space nine",
    "tng": "the next generation",
    "hp": "harry potter",
    "sw": "star wars",
    "mcu": "marvel",
    "dceu": "dc",
}

# Common word variants that should match each other
WORD_VARIANTS = {
    "spiderman": "spider-man",
    "spider man": "spider-man",
    "ironman": "iron man",
    "iron-man": "iron man",
    "batman": "batman",
    "bat-man": "batman",
    "bat man": "batman",
    "xmen": "x-men",
    "x men": "x-men",
    "scifi": "sci-fi",
    "sci fi": "sci-fi",
    "kdrama": "korean drama",
    "k-drama": "korean drama",
    "cdrama": "chinese drama",
    "c-drama": "chinese drama",
}

# Standard English stopwords that must not be used for false-positive word matching
STOPWORDS: Set[str] = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "with",
    "by", "about", "against", "between", "into", "through", "during", "before",
    "after", "above", "below", "from", "up", "down", "of", "off", "over", "under",
    "again", "further", "then", "once", "here", "there", "when", "where", "why",
    "how", "all", "any", "both", "each", "few", "more", "most", "other", "some",
    "such", "no", "nor", "not", "only", "own", "same", "so", "than", "too", "very",
    "can", "will", "just", "don", "should", "now", "movie", "movies", "film",
    "films", "show", "shows", "series", "watch", "download", "stream", "season",
    "episode", "episodes", "good", "evil", "that", "this", "what", "which", "who",
    "whom", "whose", "it", "its", "they", "them", "their", "theirs", "he", "him",
    "his", "she", "her", "hers", "i", "me", "my", "we", "us", "our", "you", "your",
}


@dataclass
class NormalizedQuery:
    raw: str
    clean: str
    expanded: str
    tokens: List[str]
    meaningful_tokens: List[str]
    season: Optional[int] = None
    episode: Optional[int] = None
    is_series_intent: bool = False
    is_movie_intent: bool = False
    genre_hint: Optional[str] = None
    year_hint: Optional[int] = None
    search_terms: List[str] = field(default_factory=list)


def normalize_query(query: str) -> NormalizedQuery:
    """Normalize user search query into rich structured signals."""
    raw = (query or "").strip()
    if not raw:
        return NormalizedQuery(
            raw="", clean="", expanded="", tokens=[], meaningful_tokens=[]
        )

    # 1. Clean spacing and non-alphanumeric noise
    clean = re.sub(r'[^\w\s\-\':]', ' ', raw)
    clean = re.sub(r'\s+', ' ', clean).strip().lower()

    # 2. Detect season and episode intent
    season = None
    episode = None
    s_match = re.search(r'\b(?:season|s)\s*0*(\d{1,2})\b', clean, re.IGNORECASE)
    if s_match:
        season = int(s_match.group(1))

    ep_match = re.search(r'\b(?:episode|ep|e)\s*0*(\d{1,3})\b', clean, re.IGNORECASE)
    if ep_match:
        episode = int(ep_match.group(1))

    is_series_intent = bool(
        season is not None or episode is not None or
        any(k in clean for k in ["series", "drama", "kdrama", "k-drama", "cdrama", "c-drama", "anime", "season", "complete episode"])
    )
    is_movie_intent = bool(
        any(k in clean for k in ["movie", "film", "cinema", "feature"]) and not is_series_intent
    )

    # 3. Detect year hint
    year_hint = None
    y_match = re.search(r'\b(19\d\d|20\d\d)\b', clean)
    if y_match:
        year_hint = int(y_match.group(1))

    # 4. Detect genre hints
    genre_hint = None
    if any(k in clean for k in ["kdrama", "k-drama", "korean drama", "korean"]):
        genre_hint = "KDRAMA"
    elif any(k in clean for k in ["cdrama", "c-drama", "chinese drama", "chinese"]):
        genre_hint = "CDRAMA"
    elif any(k in clean for k in ["anime", "manga", "japanese animation"]):
        genre_hint = "Anime"
    elif any(k in clean for k in ["nollywood", "nigerian", "african"]):
        genre_hint = "Nollywood"
    elif any(k in clean for k in ["bollywood", "indian", "hindi"]):
        genre_hint = "Bollywood"
    elif any(k in clean for k in ["cartoon", "classic cartoon", "animated"]):
        genre_hint = "Cartoon"
    elif any(k in clean for k in ["action", "thriller"]):
        genre_hint = "Action"
    elif any(k in clean for k in ["sci-fi", "scifi", "sci fi", "space"]):
        genre_hint = "Sci-Fi"
    elif any(k in clean for k in ["horror"]):
        genre_hint = "Horror"
    elif any(k in clean for k in ["comedy"]):
        genre_hint = "Comedy"
    elif any(k in clean for k in ["romance"]):
        genre_hint = "Romance"

    # 5. Expand abbreviations
    words = clean.split()
    expanded_words = []
    for w in words:
        if w in TITLE_ABBREVIATIONS:
            expanded_words.append(TITLE_ABBREVIATIONS[w])
        elif w in WORD_VARIANTS:
            expanded_words.append(WORD_VARIANTS[w])
        else:
            expanded_words.append(w)
    expanded = " ".join(expanded_words)

    # 6. Extract meaningful non-stopword tokens (min length 2)
    all_tokens = re.findall(r'[a-zA-Z0-9]+', expanded.lower())
    meaningful = [t for t in all_tokens if t not in STOPWORDS and len(t) >= 2]

    # 7. Candidate search terms
    search_terms: List[str] = []
    if expanded and expanded != clean:
        search_terms.append(expanded)
    search_terms.append(clean)
    if raw.lower() not in search_terms:
        search_terms.append(raw.lower())

    return NormalizedQuery(
        raw=raw,
        clean=clean,
        expanded=expanded,
        tokens=all_tokens,
        meaningful_tokens=meaningful,
        season=season,
        episode=episode,
        is_series_intent=is_series_intent,
        is_movie_intent=is_movie_intent,
        genre_hint=genre_hint,
        year_hint=year_hint,
        search_terms=search_terms,
    )
