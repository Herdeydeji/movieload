"""Configuration for Movie Agent — production reliability settings."""

import os

AD_DOMAINS = [
    "popads","adsterra","doubleclick","exoclick","juicyads","monetag","clksite","media.net","propellerads","yieldmanager","outbrain","taboola","googlesyndication","googleadservices","googletagmanager","googletagservices","adsystem","adservice","criteo","pubmatic","rubiconproject","scorecardresearch","hotjar","mixpanel","segment","vcloud","gdtot","filepress","gdflix","sharer","hubcloud","kwik","propeller","hilltopads","clickadu","trafficstars","realsrv","highperformanceformat","cleverwebserver","quge5","ad-maven","a-ads","yandex","zedo",
    # PalmStore ad network (including its tracking/redirect variants).
    "palmstore", "palm-store", "palmstoreads", "palmstoread",
]

PALMSTORE_MARKERS = ("palmstore", "palm-store")


def is_ad_url(url: str) -> bool:
    """Case-insensitive check against the blocked ad/tracker domain list."""
    lowered = (url or "").lower()
    return any(marker in lowered for marker in AD_DOMAINS)


def is_palmstore_ad_url(url: str) -> bool:
    """Narrow check for PalmStore ad requests (safe for media-resolution pages)."""
    lowered = (url or "").lower()
    return any(marker in lowered for marker in PALMSTORE_MARKERS)

MAX_RETRIES = 3
AI_MODEL = "qwen/qwen3.8-27b"
ARIA2C_PATH = "aria2c"
DOWNLOADS_BASE = "./downloads"
AI_TIMEOUT = 30
HEADLESS_BROWSER = True

# --- Device downloads: the browser owns the file, the server keeps no copy ---
DEVICE_DOWNLOADS = True
DEVICE_TICKET_TTL = 900  # seconds of idle time before a prepared link expires
DEVICE_MAX_ACTIVE_STREAMS = 6
DEVICE_ALLOW_PRIVATE_HOSTS = os.getenv("MOVIELOAD_ALLOW_PRIVATE_MEDIA", "0") == "1"
# Legacy server-side downloads (aria2c writing into DOWNLOADS_BASE) are disabled
# for the web app. Kept configurable so the old route remains testable.
ALLOW_LEGACY_SERVER_DOWNLOADS = os.getenv("MOVIELOAD_LEGACY_SERVER_DOWNLOADS", "0") == "1"

# New reliability settings
HTTP_TIMEOUT = 30
BROWSER_TIMEOUT = 45000
DOWNLOAD_TIMEOUT = 300
MAX_REDIRECTS = 10
MIN_MEDIA_SIZE = 10 * 1024  # 10KB
MAX_CONCURRENT_DOWNLOADS = 2
MAX_CONCURRENT_BROWSER_PAGES = 3
CANDIDATE_CONFIDENCE_THRESHOLD = 0.6
SOURCE_HEALTH_TTL = 300
CACHE_TTL = 300

# --- All-sites catalogue budget -------------------------------------------
# Render's proxy cuts requests at roughly 30s. The fan-out and its poster
# enrichment must fit inside a smaller explicit budget so the endpoint can
# return partial (honest) results instead of the proxy killing the worker.
CATALOG_SOURCE_CONCURRENCY = 4
CATALOG_PER_SOURCE_TIMEOUT = 12.0
CATALOG_REQUEST_TIMEOUT = 20.0
CATALOG_POSTER_CONCURRENCY = 6
CATALOG_POSTER_TIMEOUT = 4.0
CATALOG_POSTER_MAX_ITEMS = 35
CATALOG_SINGLE_SITE_TIMEOUT = 22.0
CATALOG_TOTAL_BUDGET = 24.0
DEBUG_MODE = False
FFPROBE_PATH = "ffprobe"

# --- Phase 6: Media Resolution Engine limits (bounded to prevent runaway resolution) ---
MAX_RESOLUTION_DEPTH = 8
MAX_CANDIDATES = 30
MAX_BROWSER_NAVIGATIONS = 10
MAX_RESOLUTION_RUNTIME = 60.0  # seconds (total per resolve_media call)
SINGLE_RESOLVER_TIMEOUT = 20.0  # seconds (per host resolver)
# Query parameters that are safe to strip when deduplicating URLs (tracking only).
SAFE_STRIP_QUERY_PARAMS = [
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "ref", "click_id", "clickid", "fbclid", "gclid", "mc_cid", "mc_eid",
]
# Hosts that have dedicated resolvers (ordered by conservative preference).
SUPPORTED_MEDIA_HOSTS = [
    "pixeldrain.com", "drive.google.com", "mega.nz",
    "hubcloud", "kwik", "downloadwella.com", "wetafiles.com", "buzzheavier.com", "gofile.io",
]

SITE_REGISTRY: dict[str, dict] = {
    "1": {"name": "KDRAMA","genre": "kdrama","primary": "https://thenkiri.com","fallbacks": ["https://thenkiri.com/category/asian-movies/download-korean-movies/"],"catalog_path": "/korean-drama-menu/","search_path": "/?s={q}","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "2": {"name": "CDRAMA","genre": "cdrama","primary": "https://dramakey.com","fallbacks": [],"catalog_path": "/category/chinese-dramas/","search_path": "/?s={q}","scraper": "dramakey", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "3": {"name": "Hollywood","genre": "hollywood","primary": "https://www.netnaija.com","fallbacks": ["https://thenkiri.com","https://newtoxic.com","https://www.goojara.to"],"catalog_path": "/movies-menu/","search_path": "/?s={q}","scraper": "hollywood", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "4": {"name": "Nollywood","genre": "nollywood","primary": "https://9jarocks.net","fallbacks": ["https://fzmovies.net","https://newtoxic.com"],"catalog_path": "/category/videodownload/nollywood-movie","search_path": "/search?q={q}","scraper": "nollywood", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "5": {"name": "Anime","genre": "anime","primary": "https://anizone.to","fallbacks": ["https://newtoxic.com","https://animepahe.ru","https://gogoanime.tel"],"catalog_path": "/anime","search_path": "/anime?search={q}","scraper": "anime", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "6": {"name": "Bollywood","genre": "bollywood","primary": "https://mkvmoviespoint.art","fallbacks": ["https://thenkiri.com/category/asian-movies/download-bollywood-movies/","https://newtoxic.com"],"catalog_path": "/category/asian-movies/download-bollywood-movies/","search_path": "/?s={q}","scraper": "bollywood", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "7": {"name": "Cartoon","genre": "cartoon","primary": "https://thenkiri.com","fallbacks": ["https://archive.org"],"catalog_path": "/tag/animation/","search_path": "/?s={q}+animation","scraper": "cartoon", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "8": {"name": "Action","genre": "action","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/action/","search_path": "/?s={q}+action","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "9": {"name": "Comedy","genre": "comedy","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/comedy/","search_path": "/?s={q}+comedy","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "10": {"name": "Romance","genre": "romance","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/romance/","search_path": "/?s={q}+romance","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "11": {"name": "Thriller","genre": "thriller","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/thriller/","search_path": "/?s={q}+thriller","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "12": {"name": "Horror","genre": "horror","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/horror/","search_path": "/?s={q}+horror","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "13": {"name": "Sci-Fi","genre": "scifi","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/sci-fi/","search_path": "/?s={q}+scifi","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "14": {"name": "Fantasy","genre": "fantasy","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/fantasy/","search_path": "/?s={q}+fantasy","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "15": {"name": "Crime","genre": "crime","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/crime/","search_path": "/?s={q}+crime","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "16": {"name": "Adventure","genre": "adventure","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/adventure/","search_path": "/?s={q}+adventure","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "17": {"name": "Mystery","genre": "mystery","primary": "https://thenkiri.com","fallbacks": [],"catalog_path": "/tag/mystery/","search_path": "/?s={q}+mystery","scraper": "thenkiri", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "18": {"name": "Nollywood Series","genre": "nollywood_series","primary": "https://9jarocks.net","fallbacks": ["https://fzmovies.net","https://newtoxic.com"],"catalog_path": "/category/videodownload/nollywood-tv-series","search_path": "/search?q={q}","scraper": "nollywood", "catalog_scope": "GENRE_SPECIFIC", "genre_metadata": "STRONG"},
    "19": {"name": "Goojara","genre": "all","primary": "https://www.goojara.to","fallbacks": ["https://ww1.goojara.to","https://goojara.ch"],"catalog_path": "/watch-movies","search_path": "/watch-search?q={q}","scraper": "goojara", "catalog_scope": "MIXED", "genre_metadata": "STRONG"},
}

VALID_SITES = ["thenkiri.com","dramakey.com","netnaija.com","nkiri.com","newtoxic.com","toxicwap.com","ratedwap.com","anizone.to","animepahe.ru","animepahe.com","gogoanime.tel","mkvmoviespoint","fzmovies.net","fzmovies","9jarocks.net","9jarocks","loadedfiles.net","loadedfiles","bollyflix","vegamovies","archive.org","test-videos.co.uk","jsdelivr.net","blender.org","downloadwella.com","downloadwella","wetafiles.com","wetafiles","goojara.to","goojara","ww1.goojara.to"]
