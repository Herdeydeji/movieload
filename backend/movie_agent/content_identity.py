"""Content Identity & Genre Integrity Layer — deterministic, evidence-based."""

from __future__ import annotations
import re
from typing import Any
from movie_agent.types import ContentIdentity, GenreValidationResult, ContentTypeValidationResult

# Genre expectations: requested_genre (lower) -> expected signals
GENRE_EXPECTATIONS: dict[str, dict[str, list[str]]] = {
    "bollywood": {"languages": ["hindi"], "countries": ["india"], "genres": ["bollywood"]},
    "hollywood": {"languages": ["english"], "countries": ["usa", "united states"], "genres": ["hollywood"]},
    "nollywood": {"languages": ["english"], "countries": ["nigeria"], "genres": ["nollywood"]},
    "kdrama": {"languages": ["korean"], "countries": ["korea", "south korea"], "genres": ["korean drama", "kdrama"]},
    "cdrama": {"languages": ["chinese", "mandarin"], "countries": ["china"], "genres": ["chinese drama", "cdrama"]},
    "anime": {"languages": ["japanese"], "countries": ["japan"], "genres": ["anime"]},
}

# Catalog scope per source (deterministic)
CATALOG_SCOPE: dict[str, tuple[str, str]] = {
    "thenkiri.com": ("GENRE_SPECIFIC", "STRONG"),
    "dramakey.com": ("GENRE_SPECIFIC", "STRONG"),
    "anizone.to": ("GENRE_SPECIFIC", "STRONG"),
    "animepahe.ru": ("GENRE_SPECIFIC", "STRONG"),
    "gogoanime.tel": ("GENRE_SPECIFIC", "STRONG"),
    "newtoxic.com": ("MIXED", "INSUFFICIENT"),
    "fzmovies.net": ("MIXED", "INSUFFICIENT"),
    "netnaija.com": ("MIXED", "INSUFFICIENT"),
    "nkiri.com": ("MIXED", "INSUFFICIENT"),
    "mkvmoviespoint": ("GENRE_SPECIFIC", "STRONG"),  # Bollywood-specific when available
}

def normalize_title(title: str) -> str:
    """Normalize for comparison: lower, strip, remove year/quality/language suffixes, normalize punctuation."""
    t = title.lower().strip()
    # remove year suffixes like (2023), 2023, [2023]
    t = re.sub(r"[\(\[]\s*\d{4}\s*[\)\]]", "", t)
    t = re.sub(r"\b\d{4}\b", "", t)
    # remove quality suffixes 1080p, 720p, 2160p, WEB-DL, WEBRip, BluRay, Hindi etc.
    t = re.sub(r"\b(1080p|720p|480p|2160p|4k|web-?dl|webrip|bluray|brrip|hdrip|dvdrip|hindi|english|dual audio)\b", "", t, flags=re.IGNORECASE)
    # remove punctuation except spaces
    t = re.sub(r"['\"`]", "", t)
    t = re.sub(r"[-_\.]+", " ", t)
    # collapse spaces
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize_movie_title(raw_title: str) -> tuple[str, str | None]:
    """
    Produce canonical movie title and extracted release year.
    Strips promotional catalogue suffixes, video/audio quality tags, and website brands.
    """
    t = (raw_title or "").strip()
    # Replace ampersands with 'and'
    t = t.replace("&", " and ")
    # Normalize separators
    t = re.sub(r"[\._]+", " ", t)
    # Strip site brand domains and markers
    t = re.sub(r"\b(thenkiri(?:\s*com)?|dramakey(?:\s*com)?|anizone(?:\s*to)?|9jarocks(?:\s*net)?|fzmovies(?:\s*net)?|netnaija(?:\s*com)?|newtoxic(?:\s*com)?|mkvmoviespoint|ratedwap(?:\s*com)?)\b", "", t, flags=re.IGNORECASE)
    # Strip catalogue descriptors and download phrases
    t = re.sub(r"(?:\||\-|\—|\/)?\s*(?:download\s+(?:hollywood|nollywood|bollywood|korean|chinese)?\s*(?:movie|drama|series)?|korean\s+drama|chinese\s+drama|hollywood\s+movie|nollywood\s+movie|bollywood\s+movie|full\s+movie|complete\s+series|complete|added)\b.*$", "", t, flags=re.IGNORECASE)
    # Strip episode / season spans e.g. Episode 1-16, Season 1
    t = re.sub(r"\b(?:episode|ep|season|s)\s*\d+.*$", "", t, flags=re.IGNORECASE)
    # Strip quality and audio tags
    t = re.sub(r"\b(1080p|720p|480p|2160p|4k|uhd|fhd|hd|sd|web-?dl|webrip|bluray|brrip|hdrip|dvdrip|camrip|hdtv|dual\s+audio|hindi\s+dubbed|english\s+dubbed|x264|x265|hevc|hindi|english|dubbed|subbed)\b", "", t, flags=re.IGNORECASE)
    # Extract 4-digit release year
    year_match = re.search(r"[\(\[]?\s*\b(19\d\d|20\d\d)\b\s*[\)\]]?", t)
    year = year_match.group(1) if year_match else None

    # Strip bracketed content entirely (e.g. (2015 film), (2024), [1080p], (TV series))
    t = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", t)

    # Strip standalone release year if not inside brackets
    if year:
        t = re.sub(rf"\b{year}\b", " ", t)
    # Strip punctuation
    t = re.sub(r"[^\w\s]", "", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    # Strip leading article 'the '
    if t.startswith("the ") and len(t) > 4:
        t = t[4:].strip()
    return t, year


def is_same_movie(t1: str, t2: str) -> bool:
    """
    Deterministic check whether two titles refer to the exact same movie,
    handling title formatting discrepancies, catalogue prefixes/suffixes, and years.
    """
    c1, y1 = normalize_movie_title(t1)
    c2, y2 = normalize_movie_title(t2)
    if not c1 or not c2:
        return False
    # If years are both present and differ, different movies
    if y1 and y2 and y1 != y2:
        return False
    # Exact cleaned match
    if c1 == c2:
        return True
    # Substring match if long enough (e.g. 5+ chars and one contains another)
    if len(c1) >= 5 and len(c2) >= 5:
        if c1 in c2 or c2 in c1:
            return True
    return False


def get_canonical_content_id(title: str, year: str | None = None) -> str:
    """Generate a stable, deterministic content ID slug."""
    clean, yr = normalize_movie_title(title)
    final_year = year or yr
    slug = re.sub(r"\s+", "_", clean)
    if final_year:
        return f"movie_{slug}_{final_year}"
    return f"movie_{slug}"


def clean_episode_title(raw_text: str | None, ep_num: int = 1, is_series: bool = True) -> str:
    """Format noisy scraper text, raw filenames, or generic labels into clean episode titles.

    Guarantees that 'Download Episode', raw torrent filenames, or generic boilerplate
    never appear as card or progress titles.
    """
    raw = (raw_text or "").strip()

    # Strip brand markers like (DRAMAKEY.COM), [Nkiri.com], | Thenkiri, etc.
    cleaned = re.sub(
        r'[\(\[]?\s*(?:dramakey(?:\.com)?|thenkiri(?:\.com)?|nkiri(?:\.com)?|toxicwap(?:\.com)?|netnaija(?:\.com)?|anizone(?:\.to)?|ratedwap(?:\.com)?)\s*[\)\]]?',
        '',
        raw,
        flags=re.IGNORECASE,
    ).strip()

    # If raw is a video file name (e.g. Spring.of.The.Blade.S01E06.mkv or contains S01E06)
    if re.search(r'\.(?:mkv|mp4|webm|avi|html)$', cleaned, re.IGNORECASE) or re.search(r's\d+e\d+', cleaned, re.IGNORECASE):
        return f"Episode {ep_num}" if is_series else "Full Movie"

    # Extract quality if present
    qm = re.search(r'\b(2160p|4k|1080p|720p|480p|360p|hd)\b', cleaned, re.IGNORECASE)
    quality_str = qm.group(1).upper() if qm else ""

    # Check for multi-part feature e.g. "Part 1", "CD 1", "Disc 1"
    part_match = re.search(r'\b(part\s*\d+|cd\s*\d+|disc\s*\d+)\b', cleaned, re.IGNORECASE)
    if not is_series and part_match:
        part_name = part_match.group(1).title()
        return f"{part_name} • {quality_str}" if quality_str else part_name

    # Strip leading download / watch / stream words
    stripped = re.sub(r'^(?:download\s+|watch\s+|stream\s+)+', '', cleaned, flags=re.IGNORECASE).strip()

    # Strip leading episode / ep / part prefixes like "Episode 1 - ", "Ep 01: ", "Part 1 "
    stripped = re.sub(r'^(?:episode|ep|part)\s*\d*[\s:\-_.]*', '', stripped, flags=re.IGNORECASE).strip()

    # Strip trailing resolution tags from stripped text if we already extracted quality
    stripped = re.sub(r'\s*[\(\[]?\s*(?:2160p|4k|1080p|720p|480p|360p|hd)\s*[\)\]]?', '', stripped, flags=re.IGNORECASE).strip()

    # If empty or matches generic words
    if not stripped or re.match(r'^(?:episode|movie|media|video|file|full\s*movie|option|link)$', stripped, re.IGNORECASE):
        if is_series:
            return f"Episode {ep_num} ({quality_str})" if quality_str else f"Episode {ep_num}"
        return f"Full Movie • {quality_str}" if quality_str else "Full Movie"

    # If it's a series and there is a legitimate title remaining
    if is_series:
        return f"Episode {ep_num}: {stripped}"

    return f"{stripped} • {quality_str}" if (quality_str and quality_str not in stripped.upper()) else stripped



def infer_content_type(detail_meta: dict[str, Any]) -> ContentTypeValidationResult:
    """Distinguish MOVIE vs SERIES vs ANIME vs EPISODE."""
    title = (detail_meta.get("title") or "").lower()
    url = detail_meta.get("url","").lower()
    # Episode is authoritative if URL contains /episode/ or title has episode marker
    if "/episode/" in url or "/watch/" in url or re.search(r"episode\s*\d+|ep\s*\d+", title, re.I):
        # Check if anime episode vs series episode
        if "anime" in title or detail_meta.get("is_anime") or "anime" in url:
            return ContentTypeValidationResult(content_type="EPISODE", confidence=0.9, evidence=["episode_marker"])
        return ContentTypeValidationResult(content_type="EPISODE", confidence=0.85, evidence=["episode_url"])
    if "anime" in title or detail_meta.get("is_anime") or "anizone" in url or "animepahe" in url:
        return ContentTypeValidationResult(content_type="ANIME", confidence=0.85, evidence=["anime_marker"])
    if detail_meta.get("episodes") and len(detail_meta["episodes"]) > 0:
        if detail_meta.get("episode_count", 0) > 1 or "episode" in title:
            return ContentTypeValidationResult(content_type="SERIES", confidence=0.85, evidence=["has_episodes"])
        return ContentTypeValidationResult(content_type="SERIES", confidence=0.7, evidence=["has_episodes"])
    if re.search(r"\bs\d+e\d+\b", title, re.I) or "series" in title:
        return ContentTypeValidationResult(content_type="SERIES", confidence=0.8, evidence=["series_pattern"])
    if "movie" in url or detail_meta.get("is_movie"):
        return ContentTypeValidationResult(content_type="MOVIE", confidence=0.8, evidence=["movie_url"])
    return ContentTypeValidationResult(content_type="MOVIE", confidence=0.6, evidence=["default_movie"])

def get_catalog_scope(source_url: str) -> tuple[str, str]:
    """Return (catalog_scope, genre_metadata_quality) for source."""
    low = source_url.lower()
    for host, (scope, quality) in CATALOG_SCOPE.items():
        if host in low:
            return scope, quality
    return "UNKNOWN", "UNKNOWN"

def genre_confidence(identity: ContentIdentity, requested_genre: str) -> GenreValidationResult:
    """Evidence-based genre validation."""
    req = requested_genre.lower().strip()
    expectations = GENRE_EXPECTATIONS.get(req, {"languages": [], "countries": [], "genres": []})
    evidence: list[str] = []
    strong_hits = 0
    medium_hits = 0
    # Strong: language, country, detail genre metadata
    for lang in identity.language:
        if lang.lower() in expectations["languages"]:
            evidence.append(f"language={lang}")
            strong_hits += 1
        elif lang:
            evidence.append(f"language_mismatch={lang}")
    for country in identity.country:
        if country.lower() in expectations["countries"]:
            evidence.append(f"country={country}")
            strong_hits += 1
        elif country:
            evidence.append(f"country_mismatch={country}")
    for g in identity.genres:
        if g.lower() in expectations["genres"]:
            evidence.append(f"detail_genre={g}")
            strong_hits += 1
        elif g:
            evidence.append(f"detail_genre_other={g}")
    # Check source catalog scope as medium evidence
    scope, quality = get_catalog_scope(identity.source_url or identity.source or "")
    if scope == "GENRE_SPECIFIC" and quality == "STRONG":
        # If source is genre-specific for requested genre, e.g., thenkiri for kdrama
        # Check if source matches requested genre
        if req in (identity.source or "").lower() or req in identity.source_url.lower() if identity.source_url else False:
            evidence.append(f"source_genre_specific={identity.source}")
            strong_hits += 1
        else:
            # Check mapping via host
            if req == "bollywood" and "mkvmoviespoint" in (identity.source_url or ""):
                evidence.append("source_bollywood_specific")
                strong_hits += 1
            elif req == "hollywood" and "newtoxic" in (identity.source_url or ""):
                # newtoxic is mixed, not strong
                evidence.append("source_mixed")
            else:
                evidence.append(f"source_scope={scope}")
                medium_hits += 1
    elif scope == "MIXED":
        evidence.append(f"catalog_mixed={identity.source_url}")
        # Mixed catalog alone is not evidence for MATCH
    # Weak evidence: title pattern (not sufficient alone)
    if identity.title:
        # weak check: if title contains language hint? skip, already covered
        evidence.append(f"title={identity.title[:30]}")
    # Determine MATCH/MISMATCH/UNKNOWN
    # If any strong mismatch (language/country mismatch for requested genre), then MISMATCH if strong_hits ==0 and mismatch evidence exists
    has_mismatch = any("mismatch" in e for e in evidence)
    if strong_hits >= 1 and not has_mismatch:
        # At least one strong match and no mismatch -> MATCH
        conf = 0.85 + min(0.1, strong_hits * 0.05)
        # Add explicit evidence from identity
        if identity.language:
            evidence.append(f"detail_page_language={identity.language[0]}")
        if identity.country:
            evidence.append(f"detail_page_country={identity.country[0]}")
        return GenreValidationResult(match="MATCH", confidence=min(0.95, conf), requested_genre=req, evidence=evidence, details={"scope": scope, "quality": quality})
    if has_mismatch and strong_hits == 0:
        # Strong mismatch without any strong hit -> MISMATCH
        # e.g., Bollywood requested but English/USA found
        return GenreValidationResult(match="MISMATCH", confidence=0.9, requested_genre=req, evidence=evidence, details={"scope": scope, "quality": quality})
    # Otherwise UNKNOWN (insufficient evidence)
    # This includes mixed catalog with only title/year
    if scope == "MIXED" and quality == "INSUFFICIENT" and strong_hits == 0:
        evidence.append("insufficient_metadata")
    return GenreValidationResult(match="UNKNOWN", confidence=0.32 if not evidence else 0.4, requested_genre=req, evidence=evidence, details={"scope": scope, "quality": quality})

def build_content_identity(catalog_item: dict[str, Any], detail_meta: dict[str, Any] | None, source: str, source_url: str) -> ContentIdentity:
    """Build ContentIdentity from catalog + detail metadata deterministically."""
    title = catalog_item.get("title") or detail_meta.get("title") if detail_meta else catalog_item.get("title")
    title = title or "Unknown"
    norm = normalize_title(title)
    detail_meta = detail_meta or {}
    # Extract language/country/genres from detail_meta if available
    languages = detail_meta.get("language", []) or detail_meta.get("languages", [])
    if isinstance(languages, str):
        languages = [languages]
    countries = detail_meta.get("country", []) or detail_meta.get("countries", [])
    if isinstance(countries, str):
        countries = [countries]
    genres = detail_meta.get("genres", []) or detail_meta.get("genre", [])
    if isinstance(genres, str):
        genres = [genres]
    # Fallback: try to infer from detail HTML snippets if present
    # For now, keep as extracted
    # Infer content type
    ct_result = infer_content_type({**catalog_item, **detail_meta, "url": source_url})
    # Confidence based on evidence strength
    evidence = []
    if languages:
        evidence.append(f"detail_page_language={languages[0]}")
    if countries:
        evidence.append(f"detail_page_country={countries[0]}")
    if genres:
        evidence.append(f"detail_genre={genres[0]}")
    if catalog_item.get("year"):
        evidence.append("year_match")
    if normalize_title(catalog_item.get("title","")) == norm:
        evidence.append("title_match")
    # Also add source evidence
    scope, quality = get_catalog_scope(source_url)
    evidence.append(f"source_scope={scope}")
    conf = 0.5
    if languages or countries:
        conf = 0.9
    elif genres:
        conf = 0.75
    elif catalog_item.get("year"):
        conf = 0.5
    return ContentIdentity(
        title=title,
        normalized_title=norm,
        year=catalog_item.get("year") or detail_meta.get("year"),
        content_type=ct_result.content_type,
        genres=genres,
        language=languages,
        country=countries,
        source=source,
        source_url=source_url,
        confidence=conf,
        evidence=evidence,
    )

def rank_sources(sources: list[dict[str, Any]], requested_genre: str) -> list[dict[str, Any]]:
    """Rank sources by health + catalog_scope + genre_metadata_quality + requested genre."""
    # Health weight: AVAILABLE > PARTIAL > others
    health_order = {"AVAILABLE": 3, "AVAILABLE_WITH_REDIRECT": 2.5, "PARTIAL": 2, "BLOCKED": 0, "TIMEOUT": 0, "DNS_FAILURE": 0, "SERVER_ERROR": 0, "UNKNOWN": 0}
    req = requested_genre.lower()
    scored = []
    for s in sources:
        health = s.get("health", "UNKNOWN")
        url = s.get("primary", "") or s.get("source_url", "")
        scope, quality = get_catalog_scope(url)
        # Determine if source is genre-specific for requested genre
        is_genre_specific = False
        # Check mapping: thenkiri for kdrama, dramakey for cdrama, anizone for anime, mkvmoviespoint for bollywood
        if req == "kdrama" and "thenkiri" in url:
            is_genre_specific = True
        elif req == "cdrama" and "dramakey" in url:
            is_genre_specific = True
        elif req == "anime" and ("anizone" in url or "animepahe" in url):
            is_genre_specific = True
        elif req == "bollywood" and "mkvmoviespoint" in url:
            is_genre_specific = True
        elif req == "hollywood" and "newtoxic" in url:
            # newtoxic is mixed, not specific
            is_genre_specific = False
        elif req == "nollywood" and "fzmovies" in url:
            is_genre_specific = True
        score = health_order.get(health, 0) * 10
        if scope == "GENRE_SPECIFIC" and quality == "STRONG" and is_genre_specific:
            score += 5
        elif scope == "GENRE_SPECIFIC":
            score += 3
        elif scope == "MIXED":
            score -= 2
        # Prefer available over partial
        scored.append((score, s))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [s for _, s in scored]


def is_item_valid_for_genre(item: dict[str, Any], target_genre: str | int) -> bool:
    """Deterministic validation ensuring an item belongs strictly to the requested genre catalogue."""
    if not item or not isinstance(item, dict):
        return False
    title = str(item.get("title") or "").strip().lower()
    url = str(item.get("url") or "").strip().lower()

    if isinstance(target_genre, int):
        from movie_agent.config import SITE_REGISTRY
        cfg = SITE_REGISTRY.get(str(target_genre))
        genre_name = (cfg.get("genre") or cfg.get("name") or "").lower() if cfg else ""
    else:
        genre_name = str(target_genre).lower()

    if not genre_name or genre_name in ("all", "0", "multi-source"):
        return True

    # 1. KDRAMA
    if "kdrama" in genre_name or "korean" in genre_name:
        if any(bad in title or bad in url for bad in (
            "chinese drama", "c-drama", "cdrama", "bollywood", "hindi", "telugu",
            "tamil", "nollywood", "nigerian", "hollywood movie", "download hollywood"
        )):
            return False
        if "korean-drama" in url or "korean" in url or "k-drama" in title or "korean" in title:
            return True
        if "dramakey" in url:
            return False
        return True

    # 2. CDRAMA
    if "cdrama" in genre_name or "chinese" in genre_name:
        if any(bad in title or bad in url for bad in (
            "korean drama", "k-drama", "kdrama", "bollywood", "hindi",
            "nollywood", "nigerian", "hollywood movie"
        )):
            return False
        if "thenkiri" in url and "korean" in url:
            return False
        return True

    # 3. HOLLYWOOD
    if "hollywood" in genre_name:
        if any(bad in title or bad in url for bad in (
            "korean drama", "k-drama", "chinese drama", "c-drama", "bollywood",
            "nollywood", "nigerian", "anime", "hindi", "telugu", "tamil", "malayalam",
            "kannada", "punjabi", "marathi", "bengali", "indian",
            "download foreign movie", "foreign movie"
        )):
            return False
        return True

    # 4. NOLLYWOOD
    if "nollywood" in genre_name or "nigeria" in genre_name:
        if any(bad in title or bad in url for bad in (
            "hollywood", "korean drama", "chinese drama", "bollywood", "anime",
            "hindi dubbed", "dual audio", "french", "spanish", "foreign movie"
        )):
            return False
        if "9jarocks" in url or "fzmovies" in url or "nollywood" in title or "nollywood" in url:
            return True
        return True

    # 5. BOLLYWOOD
    if "bollywood" in genre_name or "india" in genre_name:
        if any(bad in title or bad in url for bad in (
            "hollywood movie", "download hollywood", "korean drama", "chinese drama", "nollywood", "anime"
        )):
            return False
        if "bollywood" in url or "bollywood" in title or "hindi" in title or "indian" in title:
            return True
        return True

    # 6. ANIME
    if "anime" in genre_name:
        if any(bad in title or bad in url for bad in (
            "korean drama", "chinese drama", "nollywood", "bollywood", "live action"
        )):
            return False
        if "anizone" in url or "animepahe" in url or "gogoanime" in url or "anime" in url or "anime" in title:
            return True
        return True

    # 7. CARTOON
    if "cartoon" in genre_name or "animation" in genre_name:
        if any(bad in title or bad in url for bad in (
            "korean drama", "chinese drama", "nollywood", "bollywood"
        )):
            return False
        return True

    return True


def deduplicate_catalog_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Deduplicate catalog items so no movie or drama is replicated multiple times.
    Prefers items with complete season info, cleaner titles, and valid posters.
    """
    seen_keys: dict[str, dict[str, Any]] = {}
    seen_urls: set[str] = set()

    for item in items:
        if not item or not isinstance(item, dict):
            continue
        raw_title = item.get("title") or ""
        url = (item.get("url") or "").strip()
        if not raw_title or not url:
            continue

        # Strip URL tracking/anchor parameters
        clean_url = re.sub(r'[\?#].*$', '', url).rstrip('/')
        if clean_url in seen_urls:
            continue

        c_title, yr = normalize_movie_title(raw_title)
        if not c_title or len(c_title) < 2:
            continue

        dedup_key = f"{c_title.lower()}_{yr or ''}"

        if dedup_key in seen_keys:
            existing = seen_keys[dedup_key]
            existing_ep = str(existing.get("episodes") or "").lower()
            current_ep = str(item.get("episodes") or "").lower()
            existing_poster = bool(existing.get("poster"))
            current_poster = bool(item.get("poster"))

            replace = False
            if not existing_poster and current_poster:
                replace = True
            elif "complete" in current_ep and "complete" not in existing_ep:
                replace = True
            elif len(raw_title) < len(existing.get("title") or "") and current_poster == existing_poster:
                replace = True

            if replace:
                seen_keys[dedup_key] = item
                seen_urls.discard(re.sub(r'[\?#].*$', '', existing.get("url") or "").rstrip('/'))
                seen_urls.add(clean_url)
        else:
            seen_keys[dedup_key] = item
            seen_urls.add(clean_url)

    return list(seen_keys.values())

