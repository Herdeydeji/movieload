# Movie Agent — AI Downloader (Production)

## 1. Purpose
AI-powered drama/movie downloader supporting 6 genres (KDRAMA, CDRAMA, Hollywood, Nollywood, Anime, Bollywood). Scrapes catalogs, resolves download pages to validated media URLs, and downloads via `aria2c` with pre/post media validation. Agnostic to source domain rotation via primary+fallback chains.

## 2. Architecture
Pipeline: `USER → AI Orchestrator → Content Intent → Source Health → Catalog/Search → Content Identity / Genre Validation → Detail → Episodes → Candidates → URL Classification → Media Validation (HEAD/Range) → Downloader (aria2c) → File Validation → SUCCESS`
Deterministic Python owns network/validation/genre; LLM only orchestrates typed tools via evidence.

## 3. Directory Structure
Two independent deployment units at the repository root:
```
Movie_Agent/
  frontend/          # React + Vite SPA, PWA manifest/service worker, .stitch/ design system
  backend/           # FastAPI service + scrapers + tests — run from this directory
    movie_agent/
      adapters/      # SourceAdapter implementations + base
      scrapers/      # Site-specific parsers (_parse_page_html) + base fallback fetch
      network/       # NetworkClient (health), URL classifier/redirect
      downloaders/   # MediaValidator, Downloader (aria2c)
      server/        # FastAPI app, routes, device ticket relay
      ai/            # Typed tools, Agent state machine
      content_identity.py # Genre/content-type validation, title normalization, source ranking
      config.py      # SITE_REGISTRY, VALID_SITES, AD_DOMAINS, timeouts
      types.py       # Dataclass contracts (including ContentIdentity)
    tests/           # unit/fixture/contract/regression
    scripts/         # integration_check, repro harness, icon generation
    downloads/       # output (legacy media; web app writes to the device, not here)
    movie.py         # CLI/TUI + AI loop + download pipeline
    .env             # backend-only secrets
```
Start commands: `cd backend && python movie.py web`; build with `cd frontend && npm run build`.
The backend reads `../frontend/dist` for the built SPA, so both folders must ship together.

## 4. Data Flow
Catalog `dict{title,url,year,episodes}` → Detail URL → Episode `Episode` → Candidate `DownloadCandidate` (url+host+confidence) → `ResolvedMedia` (HEAD content-type/length) → Range probe 0-1023 → `ValidationResult` → `DownloadJob` → `DownloadResult` (file_valid). Fallback preserves metadata, not restart.

## 5. SourceAdapter Contract
`SourceAdapter(ABC)`: `source_key`, `capabilities:SourceCapability`, `primary_url`, `fallback_urls`, `health_check()->SourceHealth`, `search(query)->list[CatalogItem]`, `get_catalog`, `get_details(url)->Series|None`, `get_episodes(url)->list[Episode]`, `get_download_candidates(episode)->list[DownloadCandidate]`, `resolve_download(candidate)->ResolvedMedia|None`. Adapters delegate catalog to scrapers; anime uses `_parse_episodes_from_html` with normalization/dedup/ordering.

## 6. NetworkClient
`movie_agent/network/client.py:check_source_health(url)` — async `httpx` with `follow_redirects=False`, timeout `connect 10s/read 30s`. Returns `SourceHealth(status, redirect_chain, response_time, content_type, content_length, html_length, site_markers)`. Status: `AVAILABLE/PARTIAL/AVAILABLE_WITH_REDIRECT/BLOCKED/TIMEOUT/DNS_FAILURE/SERVER_ERROR/INVALID_CONTENT/UNKNOWN`. Distinguishes HTML size (`>2000` = real page) from 200 error page.

## 7. BrowserClient
`adapters/base.py:SourceAdapter._fetch_page` — Playwright `chromium` headless, `AD_DOMAINS` route abort, `domcontentloaded` + 2.5s wait. HTTP-first preferred: `fetch_html_with_fallback` tries primary→fallbacks via Playwright until `len(html)>1000`; scrapers keep HTTP lightweight where possible.

## 8. SourceRouter
Health-ranked fallback: try primary, on `DNS_FAILURE/TIMEOUT/SERVER_ERROR` iterate `fallbacks` (e.g. Hollywood `netnaija→nkiri→newtoxic`). `SourceCapability` declares `search/catalog/detail/episodes/requires_browser` plus `catalog_scope` (`GENRE_SPECIFIC` vs `MIXED`) and `genre_metadata_quality` (`STRONG`/`INSUFFICIENT`). Router considers `health + catalog_scope + genre + metadata quality` via `content_identity.rank_sources()` — `thenkiri/dramakey/anizone/mkvmoviespoint` are `GENRE_SPECIFIC/STRONG`, `newtoxic/fzmovies/netnaija` are `MIXED/INSUFFICIENT`.

## 8a. Content Identity & Genre Integrity
`content_identity.py`: `ContentIdentity(title,normalized_title,year,content_type,genres,language,country,source,confidence,evidence)` + `GenreValidationResult(match∈{MATCH,MISMATCH,UNKNOWN},confidence,evidence)`. `normalize_title()` strips year `(2023)`, quality `1080p/WEB-DL`, `hindi`, punctuation. `genre_confidence(identity, requested_genre)` — strong evidence `language=Hindi/country=India` for Bollywood, `genre_metadata`, `source_scope`; weak `title` alone → `UNKNOWN` (never `MATCH`). Mixed catalog `newtoxic` `MIXED/INSUFFICIENT` without detail language/country → `UNKNOWN`/`GENRE_FILTER_UNRELIABLE`, never silently `MATCH` (`Jawan` Hindi India → `MATCH 0.94`, `Toy Story 5` English USA for Bollywood → `MISMATCH 0.9`, `Unknown` title only → `UNKNOWN 0.32`).

## 9. URL Classification
`network/url_classifier.py:classify_url(url)->URLClassification(url_type,confidence,reason)` with `URLTypeValue ∈ {UNKNOWN,CATALOG,DETAIL,EPISODE,DOWNLOAD_PAGE,FILE_HOST,DIRECT_MEDIA,ADVERTISEMENT,TRACKER}`. Detects `downloadwella/pixeldrain/mega.nz`, `ad.doubleclick`, `.mp4/.mkv` direct media. Used to filter candidates before validation.

## 10. Media Candidate Pipeline
`resolve_redirects(url)→(final_url, chain, headers)` — scheme allowlist `http/https`, rejects `javascript/data/file`, max 10, loop detection. `score_candidate(c)` — +`video/mp4`, `ext .mp4/.mkv`, `size 1M-500M`, `known_host`, −`html_ct`, `tiny`, `many_redirects`; threshold `0.6`. Only `score>=0.6` reaches validator.

## 11. MediaValidator
`downloaders/media_validator.py`: `validate_bytes(head, content_type, content_length)->ValidationResult(is_media,confidence,extension,reasons,rejection_reason)` — checks `ct video/audio/octet-stream` vs `text/html/json`, `HTML_MARKERS` (`<!doctype html`, `<html`), magic `ftyp` (MP4), `EBML 1A45DFA3` (MKV), `RIFF AVI `, min 10KB, `_coerce_cl` for string lengths. `validate_file(path)`, `range_probe(url)` (`Range: bytes=0-1023`), `validate_content_type`. Content validation > extension.

## 12. Downloader / aria2c
`downloaders/downloader.py:download_sync(media,destination,folder)->DownloadResult` — validates scheme (`http/https`), builds arg-array `["aria2c","-i",listFile,"-d",out,"-j2","-x8","-s8","--auto-file-renaming=true"]` (no shell), writes `episodes.txt`, `subprocess.run(timeout=300)`, post-validates each file via `validate_file`, deletes `html_signature/file_tiny`, returns `success` only if `file_valid` and `size>1KB`. Async wrapper `download_media`.

## 13. AI Typed Tools
`ai/tools.py:TOOLS` — 10 functions with JSON schemas: `list_sources, check_source, search_catalog, get_catalog, get_details, list_episodes, resolve_download_candidates, validate_media, download_media, validate_content_identity` (validates `title/year/source_url + detail_meta` vs `requested_genre` → `MATCH/MISMATCH/UNKNOWN 0.94`). Compact outputs (counts/titles, not HTML). Dispatch via `TOOL_DISPATCH`.

## 14. Agent State Machine
`ai/agent.py:AgentState ∈ {IDLE,SELECT_GENRE,DISCOVER_SOURCES,SEARCH,SELECT_CONTENT,IDENTITY_CHECK,GENRE_CHECK,RESOLVE_EPISODES,RESOLVE_DOWNLOADS,VALIDATE_MEDIA,DOWNLOAD,VERIFY_FILE,HUMAN_IN_THE_LOOP,COMPLETE,FAILED,RETRY}` + `AgentContext(query,genre,site,selected_url,failed_sources,tool_calls≤12,max_runtime 300s,should_continue())`. `deterministic_workflow(site,query,folder)` fallback without LLM. `decide_next_action(PipelineResult)` maps status to `COMPLETE/FALLBACK_SOURCE/RETRY/REPORT_PARTIAL/HUMAN_IN_THE_LOOP`. When `HUMAN_VERIFICATION_REQUIRED` is encountered, the agent transitions to `HUMAN_IN_THE_LOOP`: it opens a headed browser session for the user to complete verification interactively, captures the post-verification target URL, and resumes the automated media validation and download pipeline.

## 15. ResultStatus / PipelineResult / StageResult
`types.py`: `ResultStatus = Literal["PASS","PARTIAL","NOT_TESTABLE","FAIL"]`, `ResultStatusEnum`, `StageResult(stage,status,reason,retryable,fallback_available,details)`, `PipelineResult(status,source,reason,retryable,completed_stages,blocked_stage,fallback_available,candidate_count,successful_stage_count,stage_results)`. `to_compact_dict()` for LLM.

## 16. PASS/PARTIAL/NOT_TESTABLE/FAIL Semantics
- **PASS**: stage verified (search found, detail/episode/media validated, download file_valid)
- **PARTIAL**: some stages succeeded but blocked (e.g., catalog ✓ detail ✓ HUMAN_VERIFICATION_REQUIRED ✗)
- **NOT_TESTABLE**: external limitation (ffprobe missing, Turnstile, DNS block, test media unavailable)
- **FAIL**: reproducible defect in our code (parser exception, valid media rejected, wrong episode number)

## 17. Retry Policy
Exponential backoff with jitter in `movie.py:run_ai_agent` (rate-limit 429→10s, 502/503→5s, network→5+2*attempt, 9 attempts). Retry only `retryable=true` (TIMEOUT, SERVER_ERROR, DNS_FAILURE). Never retry `html_signature`, `HUMAN_VERIFICATION`, `file_tiny`.

## 18. Fallback Policy
Fallback at correct level: `SOURCE_HEALTH` → next fallback base; `CATALOG` success but `MEDIA_RESOLUTION` fail → keep metadata, try next candidate/source. Not random source cycling. Preserves `failed_sources`.

## 19. HTML-as-Media Protection
Pre-download: `HEAD ct=text/html` → REJECT; `Range` 1KB `validate_bytes` checks `html_signature`. Post-download: `validate_file` deletes HTML masquerading as `.mp4/.mkv`. Tested with `<!DOCTYPE html>` ×500 served as `sample.mp4` → deleted, `success=False`.

## 20. Post-Download Validation
Checks: `size>=10KB`, `magic ftyp/EBML/RIFF`, `ct video/audio`, `validate_file` confidence. Invalid deletes, `remaining *.mp4` 0 → `Download completed but ALL files failed validation`. Only `file_valid=True` increments `valid_count`.

## 21. Security
- Scheme allowlist `http/https` only; `javascript/data/file/about` rejected.
- `aria2c` via arg-array, no shell interpolation; `sanitize` folder via `isalnum else "_"`.
- No path traversal (`DOWNLOADS_BASE + folder` joined, not user `../`).
- Ad/tracker `AD_DOMAINS` abort + `classify_url` ADVERTISEMENT filter.

## 22. Concurrency
`asyncio` with semaphores: HTTP default `httpx` pool, browser `max 3` pages, download `max 2` concurrent (`-j2`). No `50 pages/jobs` burst. Per-request timeouts `HTTP 30s`, `BROWSER 45s`, `DOWNLOAD 300s`.

## 23. Configuration
`config.py`: `AD_DOMAINS[50+]`, `MAX_RETRIES=3`, `AI_MODEL=openai/gpt-oss-20b`, `ARIA2C_PATH`, `DOWNLOADS_BASE=./downloads`, `AI_TIMEOUT 30`, `HEADLESS_BROWSER True`, `HTTP_TIMEOUT 30`, `BROWSER_TIMEOUT 45000`, `DOWNLOAD_TIMEOUT 300`, `MAX_REDIRECTS 10`, `MIN_MEDIA_SIZE 10KB`, `MAX_CONCURRENT_DOWNLOADS 2`, `MAX_CONCURRENT_BROWSER_PAGES 3`, `CANDIDATE_CONFIDENCE_THRESHOLD 0.6`, `SOURCE_HEALTH_TTL 300`, `CACHE_TTL 300`, `DEBUG_MODE False`, `FFPROBE_PATH=ffprobe`, `SITE_REGISTRY[1..6]` (with `catalog_scope`/`genre_metadata`), `VALID_SITES`.

## 24. CLI Commands
`python movie.py` → TUI (genre → search → select → AI pipeline with direct fallback).
`agent` via `movie.py <cmd>`:
- `scrape --site 1..6 --query "q"` → catalog JSON
- `fetch --url <page_url>` → host links JSON
- `download --urls <file> --folder <name>` → validated download
- `ai --prompt "<text>"` → Groq tool loop
- `doctor`, `test-source --site 1 [--query q]`, `inspect-url --url <url>` (see §25)

## 25. Diagnostic Commands
- `doctor`: Python/aria2c/ffprobe/Playwright/HTTP + per-source `check_source_health` with fallback chain, download dir writable.
- `inspect-url --url`: `classify_url` + `HEAD` (status/ct/final) + `Range` `validate_bytes` (is_media/confidence/extension/rejection) + hex head.
- `test-source --site 1`: health + `fetch_catalog(max 5)` preview.

## 26. Testing Strategy
Levels: unit (validator), fixture/parser (`_parse_page_html` offline), contract (URL/type), regression (HTML bug), integration (local http server ftyp vs HTML), live where authorized.
`tests/` currently 96 passed (79 + 17 Phase 4: genre/content-type/normalization/fallback/UNKNOWN handling).

## 27. Offline Fixtures
Each scraper exposes `_parse_page_html(html,max_items)->list[dict]`. Fixtures: `thenkiri HTML` (article), `newtoxic movie-grid`, `anime HTM` with `/anime/slug`, tag cloud, ad links. Tests `test_parsers`, `test_anime_adapter` (7) use no network.

## 28. Live Integration Policy
Use only authorized sources/media (`thenkiri.com`, `dramakey.com`, `anizone.to`, `w3schools mov_bbb.mp4` sample, local server `127.0.0.1/sample.mp4`). For each source test up to `CANDIDATE_EXTRACTION`; if Turnstile/DNS block, mark `NOT_TESTABLE` not `PASS`. Never invent success. Stages: `SOURCE_HEALTH/CATALOG/DETAIL/EPISODE/CANDIDATE/URL_RESOLUTION/MEDIA_VALIDATION/DOWNLOAD/FILE_VALIDATION`. Integration report `SOURCE | HEALTH | ... | STATUS`.

## 29. Add New Source Adapter
```
1. config SITE_REGISTRY add {primary,fallbacks,catalog_path,search_path,scraper}
2. create scraper with _parse_page_html + fetch_catalog via fetch_html_with_fallback
3. create adapter `adapters/<name>.py` implements SourceAdapter (health,search,catalog,details,episodes,candidates,resolve)
4. register in adapters/__init__.py:ADAPTER_REGISTRY
5. scrapers/__init__.py:get_scraper
6. extend VALID_SITES
7. add fixtures + parser/contract/regression tests
8. authorized integration test: health→search→detail→episodes→candidate→HEAD/Range→local download→file validation
```
Not production-ready until catalog+media+file validation pass.

## 30. Debug Failing Source
1. `python movie.py doctor` — check health + fallback
2. `python movie.py test-source --site N --query "a"` — catalog
3. `python movie.py inspect-url --url <detail|candidate>` — HEAD/Range, classification, magic
4. If `html_signature` → check selector; save `debug/source/response.html` + screenshot (DEBUG_MODE)
5. Compare live HTML to fixture; fix selector, add blacklist if ad/tag.

## 31. Known Source Limitations (2026-08-28 live)
- **Thenkiri (1) / Dramakey (2)**: **PASS** — health `AVAILABLE`, catalog `3 items`, detail→4× `downloadwella` hosts, media validation rejects HTML, accepts mp4, local download validated; no regression.
- **Anime (5) `anizone.to`**: **PASS** health `AVAILABLE 1.6s`, catalog `3 items`, detail `http://anizone.to/anime/sxrv011e` → **12 episodes** normalized/deduped/ordered, candidate via anizone, media validation PASS.
- **Hollywood (3) / Nollywood (4) `netnaija/nkiri/fzmovies`**: primary `DNS_FAILURE` → fallback `newtoxic.com AVAILABLE` catalog `Toy Story 5`; detail `ratedwap.com` → **PARTIAL** — multi-hop to `.mp4.html` requires `MANUAL_VERIFICATION_REQUIRED` (Turnstile `areyouhuman`), intermediate not media, correctly **not** bypassed; download **NOT_TESTABLE**.
- **Bollywood (6) `mkvmoviespoint`**: primary DNS block → `newtoxic MIXED/INSUFFICIENT` catalog `Toy Story 5` (Hollywood) mixed — `validate_content_identity(Toy Story 5, Bollywood)` → `MISMATCH` correctly rejected, `Jawan` Hindi India → `MATCH 0.94`, `Unknown` title only → `UNKNOWN 0.32`/`GENRE_FILTER_UNRELIABLE`; same ratedwap `PARTIAL`.
- `ffprobe` **MISSING** → `NOT_TESTABLE` for ffprobe stage, fallback magic bytes used.

## 32. Dependencies
- Python 3.11+, `httpx`, `playwright` (`playwright install chromium`), `beautifulsoup4`, `groq`, `python-dotenv`, `pytest`/`pytest-asyncio`.
- Required: `aria2c` in PATH (`aria2c --version`).
- Optional: `ffprobe` (`ffmpeg`) for container validation; if absent, `validate_file` via magic bytes.

---

## Engineering Invariants (Non-Negotiable)

- HTTP 200 ≠ valid source/media.
- Discovered URL ≠ downloadable resource.
- Extension ≠ authoritative; **content validation > extension**.
- `text/html` never video; HTML as `.mp4/.mkv` must be **REJECTED**.
- JSON/error/captcha/verification pages must be **REJECTED**.
- `aria2c` exit 0 ≠ success; success only after `file_valid`.
- Temporary files never exposed as completed; invalid downloads **deleted**.
- LLM never raw scraping/binary validation; deterministic Python owns network/parsing/validation.
- LLM only orchestrates **typed tools** with compact schemas.
- **Never bypass** CAPTCHA/Turnstile/human verification via automated scripts → report `HUMAN_VERIFICATION_REQUIRED` or invoke `HUMAN_IN_THE_LOOP` (headed browser handoff) for the user to complete interactively.
- Distinguish retryable vs non-retryable; never retry human verification without interactive handoff.
- Never silently convert `PARTIAL/NOT_TESTABLE` to `PASS`.
- Never break working adapters (Thenkiri/Dramakey) when adding sources.

## Source Development Standard
`config → health → search/catalog → detail → episodes → candidate extraction → URL classification → media validation → authorized integration test → regression tests` — catalog-only ≠ production-ready.

## Testing Standard
Tests at `unit, fixture/parser, contract, regression, integration, live where authorized` must distinguish `PASS/PARTIAL/NOT_TESTABLE/FAIL`. Regression `test_media_validator` ensures `Content-Type:text/html + <!DOCTYPE html> → REJECT`, `video/mp4 + ftyp → ACCEPT`, `html_file` + `tiny` → REJECT, `aria2c HTML` → `success=False` deleted.
