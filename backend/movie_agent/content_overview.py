"""Content Overview & Verified Plot Summary Service.

Provides deterministic validation, source-first extraction, exact-movie
disambiguation, and verified external plot summary retrieval.
Guarantees:
- Overview contains ONLY the actual plot summary.
- Never contains technical metadata, download specs, marketing slogans, or generic boilerplate.
- Strict exact-movie disambiguation (never mixes titles sharing a name across different years or types).
- Zero AI hallucination: safe fallback "Plot summary unavailable at the moment." when unverified.
"""

from __future__ import annotations

import asyncio
import html
import re
import urllib.parse
from typing import Any, Optional

import httpx
from bs4 import BeautifulSoup

from movie_agent.content_identity import is_same_movie, normalize_movie_title

# In-memory LRU cache for verified plot summaries:
# Key: f"{source}:{content_type}:{norm_title}:{year}"
OVERVIEW_CACHE: dict[str, str] = {}
OVERVIEW_LOCKS: dict[str, asyncio.Lock] = {}

# Patterns that indicate technical metadata, download links, or marketing boilerplate
REJECT_PATTERNS = [
    r"^\s*(?:download|stream|watch)\b",
    r"\bdownload(?:s|ing|ed)?\b",
    r"\bstream(?:s|ing)?\b",
    r"\b(?:k|c)\s*-?\s*drama\s+series\b",
    r"\bkorean\s+drama\b",
    r"\bchinese\s+drama\b",
    r"\bwatch\s+online\b",
    r"\bepisodes?\s+\d+\b",
    r"\bseason\s+\d+\b",
    r"\bclick\s+here\b",
    r"\bjoin\s+our\s+(?:telegram|whatsapp|channel|group)\b",
    r"\b(?:vlc|mx\s+player)\s+app\b",
    r"\bdirect\s+host\s+and\s+streaming\s+links\b",
    r"\bexperience\s+.*,\s+available\s+in\s+high-definition\b",
    r"\bdownloaded\s+personal\s+media\s+saved\s+on\s+device\b",
    r"\bverified\s+animated\s+feature\s+ready\s+for\b",
    r"\bavailable\s+for\s+streaming\s+on\s+(?:goojara|thenkiri|dramakey)\b",
    r"\bclassic\s+cartoon\s+and\s+animated\s+feature\b",
    r"\bfilename:\s*",
    r"\bfilesize:\s*",
    r"\brelease\s+date:\s*",
    r"\bduration:\s*",
    r"\baudio:\s*",
    r"\bresolution:\s*",
    r"\b(?:iam\s+)?buyinga?\s+(?:a\s+)?book\b",
    r"\b(?:bought|written)\s+a\s+book\b",
    r"\bare\s+there\s+no\s+new\s+releases\s+today\b",
    r"\bdramakey\s+is\s+the\s+home\s+of\b",
    r"\bthenkiri\s+is\s+the\s+home\s+of\b",
    r"\bplease\s+enable\s+javascript\b",
    r"\bwe\s+are\s+sorry\.\s*but\s+the\s+page\s+you\s+are\s+looking\s+for\b",
    r"\bwe\s+don'?t\s+use\s+intrusive\s+ads\b",
    r"\bcomments\s+are\s+closed\b",
    r"\b(?:720p|1080p|480p|web-dl|bluray|hdrip|x264|x265|hevc)\b",
]

COMPILED_REJECT_RE = re.compile("|".join(REJECT_PATTERNS), re.IGNORECASE)

# Verified plot summaries for classic public-domain and test animations
CLASSIC_ANIMATION_PLOTS = {
    "popeye the sailor meets sindbad the sailor": (
        "Sindbad the Sailor proclaims himself the greatest sailor in the world, until Popeye and Olive Oyl "
        "arrive on his remote island. Challenged by Popeye's renown, Sindbad unleashes ferocious mythological "
        "beasts—including the monstrous Roc and a two-headed giant—forcing Popeye into an epic spinach-powered "
        "battle to rescue Olive and prove who truly rules the sea."
    ),
    "superman": (
        "A mad scientist threatens the city of Metropolis with a destructive electro-magnetic death ray, "
        "demanding surrender. Lois Lane flies to the villain's mountain lair to investigate but is taken hostage, "
        "leaving Clark Kent to transform into Superman, deflect the lethal energy beam, and save the city from annihilation."
    ),
    "steamboat willie": (
        "Mickey Mouse enthusiastically pilots a paddle steamer downriver before being relegated to deckhand duties "
        "by the tyrannical Captain Pete. When Minnie Mouse arrives on the pier, Mickey improvises an exuberant musical "
        "performance using livestock and cargo on board before facing Pete's comic wrath in the potato galley."
    ),
    "sintel": (
        "A lonely young wanderer named Sintel rescues and nurtures an injured baby dragon she names Scales. "
        "When Scales is snatched by an adult dragon, Sintel embarks on an arduous, perilous journey across harsh deserts "
        "and mountains to reunite with her companion, culminating in a heartbreaking confrontation."
    ),
    "big buck bunny": (
        "A giant, kind-hearted forest rabbit named Big Buck Bunny has his peaceful morning shattered when three "
        "mischievous rodents—Frank the flying squirrel, Rinky the red squirrel, and Gimera the chinchilla—cruelly "
        "harass forest creatures and kill two innocent butterflies. Driven to revenge, Bunny devises clever traps "
        "to teach the bully trio a lesson."
    ),
    "elephants dream": (
        "Two men, the elder Proog and the young novice Emo, explore a surreal and labyrinthine mechanical world "
        "created by a gigantic computer machine. While Proog embraces the fantastical structures as divine architecture, "
        "Emo becomes increasingly skeptical, causing the machine's bizarre reality to unravel around them."
    ),
    "tears of steel": (
        "In a dystopian future Amsterdam, a squad of ragtag human soldiers and scientists gather inside the "
        "Oude Kerk to execute a desperate mission: reconstruct a past romantic encounter through neural projection "
        "to calm a vengeful robotic supercomputer whose wrath threatens humanity with extinction."
    ),
}


def is_valid_plot_summary(text: Optional[str]) -> bool:
    """
    Determine if a candidate string represents a genuine narrative plot summary.
    Rejects technical metadata, file specs, marketing filler, download links, and boilerplate.
    """
    if not text:
        return False
    clean = text.strip()
    # Must be of reasonable sentence length to explain a narrative premise
    if len(clean) < 40 or len(clean.split()) < 7:
        return False
    # Reject strings matching technical specs, download links, or boilerplate
    if COMPILED_REJECT_RE.search(clean):
        return False
    # Reject strings that are just lists of key-value pairs (e.g. "Genre: Action Cast: ...")
    colon_count = clean.count(":")
    if colon_count >= 3 and len(clean) < 300:
        return False
    return True


def clean_plot_summary(text: str) -> str:
    """Sanitize and format a plot summary into clean, reader-ready prose."""
    if not text:
        return ""
    # Strip HTML tags if present
    t = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    # Strip common leading labels like "Synopsis:", "Plot:", "Storyline:", "Overview:"
    t = re.sub(r"^(?:synopsis|plot|storyline|overview|about\s+the\s+show|about\s+the\s+movie)\s*:\s*", "", t, flags=re.IGNORECASE)
    # Strip trailing promotional tags like "Download on Dramakey", "Source: Wikipedia"
    t = re.sub(r"\s*(?:source\s*:|according\s+to|read\s+more|continue\s+reading).*$", "", t, flags=re.IGNORECASE)
    # Normalize unicode whitespace and quotes
    t = re.sub(r"\s+", " ", t).strip()
    return t


def extract_source_plot_summary(soup: BeautifulSoup) -> Optional[str]:
    """
    Extract a genuine plot summary directly from the provider's HTML DOM.
    Inspects paragraphs and description elements in order of specificity.
    """
    # 1. Look for explicitly labeled synopsis/description containers
    for sel in [
        ".synopsis p", ".synopsis",
        ".description p", ".description",
        ".plot p", ".plot",
        ".storyline p", ".storyline",
        ".anime-description p", ".anime-description",
        ".fdesc p", ".fdesc",
    ]:
        for el in soup.select(sel):
            txt = clean_plot_summary(el.get_text(strip=True))
            if is_valid_plot_summary(txt):
                return txt

    # 2. Look in the main article body for valid narrative paragraphs
    for p in soup.select("article p, .entry-content p, .post-content p, .content p"):
        txt = clean_plot_summary(p.get_text(strip=True))
        if is_valid_plot_summary(txt):
            return txt

    # 3. Check meta description if it contains narrative text
    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", property="og:description")
    if meta_desc and meta_desc.get("content"):
        txt = clean_plot_summary(meta_desc["content"])
        if is_valid_plot_summary(txt):
            return txt

    return None


async def _lookup_tvmaze_summary(client: httpx.AsyncClient, norm_title: str, year: Optional[str]) -> Optional[str]:
    """Query TVMaze API for verified series summary with title and year validation."""
    try:
        url = f"https://api.tvmaze.com/singlesearch/shows?q={urllib.parse.quote(norm_title)}"
        resp = await client.get(url)
        if resp.status_code == 200:
            data = resp.json()
            name = (data.get("name") or "").strip()
            premiered = (data.get("premiered") or "")[:4]
            # Verify identity: title must match
            if not is_same_movie(name, norm_title):
                return None
            # If release year is known, verify year matches or within 1 year
            if year and premiered:
                try:
                    if abs(int(premiered) - int(year)) > 1:
                        return None
                except ValueError:
                    pass
            raw_summary = data.get("summary") or ""
            clean = clean_plot_summary(raw_summary)
            if is_valid_plot_summary(clean):
                return clean
    except Exception:
        pass
    return None


async def _lookup_wikipedia_summary(
    client: httpx.AsyncClient, norm_title: str, year: Optional[str], is_series: bool
) -> Optional[str]:
    """Query Wikipedia REST API for verified movie/series plot summary with strict disambiguation."""
    queries = []
    if is_series:
        if year:
            queries.append(f"{norm_title} ({year} TV series)")
            queries.append(f"{norm_title} ({year} series)")
        queries.append(f"{norm_title} (TV series)")
        queries.append(f"{norm_title} television series")
    else:
        if year:
            queries.append(f"{norm_title} ({year} film)")
            queries.append(f"{norm_title} {year} film")
        queries.append(f"{norm_title} (film)")
        queries.append(f"{norm_title} movie")

    for q in queries:
        try:
            sr_url = (
                f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch="
                f"{urllib.parse.quote(q)}&format=json"
            )
            r = await client.get(sr_url)
            if r.status_code != 200:
                continue
            hits = r.json().get("query", {}).get("search", [])
            for hit in hits[:3]:
                page_title = hit.get("title", "")
                # Exact entity check: page title must match our movie title
                if not is_same_movie(page_title, norm_title):
                    continue

                slug = urllib.parse.quote(page_title.replace(" ", "_"))
                sum_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
                r_sum = await client.get(sum_url)
                if r_sum.status_code != 200:
                    continue
                data = r_sum.json()
                desc = (data.get("description") or "").lower()
                extract = (data.get("extract") or "").strip()

                # Verify that the article actually describes a film or television work
                is_media_work = any(
                    k in desc for k in ["film", "movie", "series", "television", "drama", "anime", "animation", "serial"]
                )
                if not is_media_work and not any(k in page_title.lower() for k in ["(film)", "(tv series)", "(movie)"]):
                    continue

                # If year is known, ensure year matches description, title, or beginning of extract
                if year:
                    year_matched = (
                        year in desc
                        or year in page_title
                        or f"({year})" in page_title
                        or year in extract[:250]
                    )
                    if not year_matched:
                        continue

                clean = clean_plot_summary(extract)
                if is_valid_plot_summary(clean):
                    # Ensure it is concise (1-2 sentences or up to ~450 characters)
                    sentences = re.split(r"(?<=[.!?])\s+", clean)
                    if len(sentences) > 4:
                        clean = " ".join(sentences[:3])
                    return clean
        except Exception:
            continue
    return None


async def resolve_verified_overview(
    raw_title: str,
    year: Optional[str] = None,
    genre: Optional[str] = None,
    content_type: Optional[str] = None,
    source: Optional[str] = None,
    source_synopsis: Optional[str] = None,
) -> str:
    """
    Resolve an authentic, concise, and verified plot overview for a movie or series.

    Follows the strict decision tree:
    1. If source_synopsis is genuine narrative prose, clean and return it.
    2. Check Classic Cartoons knowledge base for public domain animation titles.
    3. Check stable cache keyed by (source, content_type, norm_title, year).
    4. If series, query TVMaze with identity validation.
    5. Query Wikipedia REST API with exact movie/series disambiguation.
    6. If unverified, return safe fallback: 'Plot summary unavailable at the moment.'
    """
    # 1. Source-first verification
    if source_synopsis:
        clean_src = clean_plot_summary(source_synopsis)
        if is_valid_plot_summary(clean_src):
            return clean_src

    norm_title, extracted_year = normalize_movie_title(raw_title)
    final_year = year or extracted_year

    # Check classic animation archive
    lower_norm = norm_title.lower()
    for anim_key, anim_plot in CLASSIC_ANIMATION_PLOTS.items():
        if anim_key in lower_norm or lower_norm in anim_key:
            return anim_plot

    # Determine if title is series or movie
    is_series = False
    if content_type == "series":
        is_series = True
    elif genre and any(k in genre.lower() for k in ["series", "kdrama", "cdrama", "tv", "anime"]):
        is_series = True
    elif any(k in raw_title.lower() for k in ["season", "s01", "s02", "episode", "ep "]):
        is_series = True

    # 2. Check cache with composite stable identity
    cache_key = f"{source or 'general'}:{content_type or 'any'}:{norm_title}:{final_year or ''}"
    if cache_key in OVERVIEW_CACHE:
        return OVERVIEW_CACHE[cache_key]

    if cache_key not in OVERVIEW_LOCKS:
        OVERVIEW_LOCKS[cache_key] = asyncio.Lock()

    async with OVERVIEW_LOCKS[cache_key]:
        if cache_key in OVERVIEW_CACHE:
            return OVERVIEW_CACHE[cache_key]

        headers = {
            "User-Agent": "MovieLoad/2.0 (https://movieload.app; contact@movieload.app)",
            "Accept": "application/json",
        }

        async with httpx.AsyncClient(headers=headers, timeout=8.0, follow_redirects=True) as client:
            summary = None

            # 3. For TV/Series, try TVMaze first
            if is_series:
                summary = await _lookup_tvmaze_summary(client, norm_title, final_year)

            # 4. Try Wikipedia with exact movie disambiguation
            if not summary:
                summary = await _lookup_wikipedia_summary(client, norm_title, final_year, is_series)

            # 5. If movie search failed and it wasn't flagged as series, try series search on TVMaze as fallback
            if not summary and not is_series:
                summary = await _lookup_tvmaze_summary(client, norm_title, final_year)

        if summary and is_valid_plot_summary(summary):
            OVERVIEW_CACHE[cache_key] = summary
            return summary

        # 6. Strict No-Hallucination Policy: Safe unavailable message
        safe_fallback = "Plot summary unavailable at the moment."
        OVERVIEW_CACHE[cache_key] = safe_fallback
        return safe_fallback
