# MovieLoad Android API Guide

This guide describes how the Audity Android app should talk to the **existing** MovieLoad
FastAPI backend. The machine-readable source of truth is
[`MOVIELOAD_OPENAPI.json`](MOVIELOAD_OPENAPI.json), exported directly from the live app's
`/openapi.json` endpoint. Nothing in that file was hand-written.

## 1. Connection basics

| Item | Value |
|---|---|
| OpenAPI version | 3.1.0 |
| App / version | MovieLoad Web App 2.0.0 |
| Exported operations | 32 paths / 32 registered HTTP operations |
| Exported schemas | 7 (`DownloadRequest`, `DownloadCheckRequest`, `DevicePrepareRequest`, `DeviceReleaseRequest`, `VerificationClickRequest`, `ValidationError`, `HTTPValidationError`) |
| Authentication | **None yet.** Do not expose the server publicly. |
| Default bind | `0.0.0.0:8000` over plain HTTP |

Local addresses:

- Android emulator → host machine: `http://10.0.2.2:8000`
- Physical device on same Wi‑Fi: `http://<LAN-IP>:8000`
- Production: use HTTPS behind a reverse proxy. Android 9+ blocks cleartext HTTP by default;
  for LAN-only development add a `network_security_config` that permits the specific LAN IP,
  never a blanket production exemption.

Verify connectivity first:

```http
GET /health
```
```json
{"status":"ok","service":"MovieLoad"}
```

Re-fetch the contract after backend upgrades:

```http
GET /openapi.json
```

## 2. Recommended Android flow

```
Audity
  → GET /api/search/ai            (or /api/catalog, /api/trending, /api/recommendations)
  → GET /api/details?url=...      (returns episodes)
  → POST /api/device/prepare      (one ticket per episode, on demand)
  → GET /api/device/stream/{id}   (Range-based download straight to device storage)
  → POST /api/device/release      (when done or cancelled)
```

### 2.1 Discovery

```http
GET /api/search/ai?query=Where%20the%20Mask%20Ends&genre=2&limit=5
```

```http
GET /api/catalog?site=0&page=1&limit=24
GET /api/trending?limit=10
GET /api/recommendations?limit=10
GET /api/newly-added?site=0&limit=8
GET /api/poster?title=Steps%20(2026)&genre=Hollywood
GET /api/image-proxy?url=<poster-url>
```

`GET /api/details?url=<source-url>` returns title, poster, synopsis, `is_series`,
`content_type`, and the episode list. Errors are returned inside the JSON body as an
`error` field with HTTP 200 — check that field before using the data.

### 2.2 Prepare one episode

```http
POST /api/device/prepare
Content-Type: application/json

{
  "title": "Where the Mask Ends S01 (Complete)",
  "year": "2026",
  "genre": "CDRAMA",
  "is_series": true,
  "episode": {
    "href": "https://dramakey.com/…/episode-10",
    "text": "Episode 10",
    "stream_url": ""
  },
  "episode_num": 10,
  "episode_title": "Episode 10",
  "variant": ""
}
```

Successful response:

```json
{
  "success": true,
  "ticket_id": "d1b6574cb0404136b1601984e549340b578e0fd6",
  "stream_url": "/api/device/stream/d1b6574cb0404136b1601984e549340b578e0fd6",
  "filename": "Where the Mask Ends S01 - S01E10.mkv",
  "content_type": "video/x-matroska",
  "size": 120517267,
  "kind": "media",
  "episode_num": 10,
  "expires_in": 900
}
```

The ticket is an in-memory, short-lived (900 s idle) relay handle. The server writes **no**
media to disk. Prepare episodes on demand instead of resolving a whole series at once.

### 2.3 Stream to device storage

```http
GET /api/device/stream/{ticket_id} HTTP/1.1
Range: bytes=0-1023
```

A successful response is `200` (full) or `206 Partial Content` with `Content-Range` and
`Accept-Ranges`. Stream the body to an app-scoped file or an `ACTION_CREATE_DOCUMENT` URI.

Android responsibilities:

- Use `HttpURLConnection`/OkHttp with `Range` for resumable writes and backoff.
- Verify the first bytes are real media (`ftyp`, EBML `1A 45 DF A3`, `RIFF…AVI `, MPEG‑TS
  `0x47`). Never rename an HTML/error page as `.mp4`/`.mkv`.
- Limit concurrent streams (server allows 6 active streams; excess returns `429`).
- Call `POST /api/device/release` with `{ "ticket_ids": ["…"] }` when finished/cancelled.

Minimal OkHttp sketch:

```kotlin
val request = Request.Builder()
    .url("$baseUrl${ticket.stream_url}")
    .header("Range", "bytes=$offset-")
    .build()

OkHttpClient().newCall(request).execute().use { response ->
    check(response.code == 200 || response.code == 206)
    response.body?.byteStream()?.use { input ->
        resolver.openOutputStream(fileUri, "wa")?.use { output ->
            if (offset > 0) output.write(ByteArray(0)) // seek not available on all URIs;
            // For resumable random access use app-private files or FileDescriptor.
            input.copyTo(output)
        }
    }
}
```

### 2.4 Series ZIP

For a mobile-friendly single-file download:

```http
GET /api/device/zip?tickets=id1,id2,id3&name=Where%20the%20Mask%20Ends
```

Maximum 60 tickets. HLS entries cannot be zipped and return `HLS_ZIP_UNSUPPORTED`.

### 2.5 Human verification (important)

If the source requires CAPTCHA/Turnstile, `prepare` returns:

```http
HTTP/1.1 409 Conflict
```
```json
{"detail":{"code":"HUMAN_VERIFICATION_REQUIRED",
           "message":"This host requires interactive human verification before it will release the file."}}
```

Do **not** try to solve it programmatically. Open `/ws` with the returned session context:

```json
{"type":"click","session_id":"<id>","x_pct":0.42,"y_pct":0.73}
```

The server sends `verification_required`, `verification_frame`, and `verification_completed`
messages. Show the frame in a WebView and forward only the user's taps.

## 3. Error codes you should handle

| HTTP | `detail.code` | Meaning |
|---|---|---|
| 400 | `NO_SOURCE_URL`, `BAD_SCHEME`, `BAD_URL`, `PRIVATE_HOST`, `AD_URL`, `NO_TICKETS` | Bad or unsafe source |
| 409 | `HUMAN_VERIFICATION_REQUIRED` | User must complete a challenge |
| 410 | `TICKET_EXPIRED`, `DEVICE_DOWNLOADS_ONLY` | Re-prepare; or legacy server downloads disabled |
| 422 | `validation_error` | FastAPI request validation failed |
| 429 | `TOO_MANY_STREAMS` | Too many concurrent downloads |
| 501 | `FFMPEG_MISSING` | HLS source needs server ffmpeg |
| 502 | `NOT_MEDIA`, `SOURCE_BLOCKED`, `SOURCE_UNAVAILABLE`, `SOURCE_UNREACHABLE`, `RESOLUTION_FAILED`, `UPSTREAM_ERROR`, `ZIP_SOURCE_FAILED` | Source/relay failure |

Legacy routes `/api/download`, `/api/tasks/{id}/retry`, and `/api/tasks/{id}/resume`
return `410 DEVICE_DOWNLOADS_ONLY` by default. The `/api/library*`, `/api/stream/*`,
`/api/subtitles/*`, and `/api/download-file/*` routes still exist for the website but are
not needed for device-owned downloads.

## 4. Documentation gaps in the exported spec

These are **not** fabricated in `MOVIELOAD_OPENAPI.json`:

1. `POST /api/search/conversation` reads its JSON body from `Request` manually, so the
   generated spec has no `requestBody` schema and only a `200` response. Body:
   `{session_id, message, genre_id, history[]}`.
2. Error responses raised with `HTTPException` (400/404/409/410/429/501/502) are not
   declared on route decorators, so the spec only shows `200` and FastAPI's `422`.
3. Binary/stream endpoints (`/api/device/stream`, `/api/device/zip`, `/api/stream/*`,
   `/api/download-file/*`, `/api/subtitles/*`, `/api/image-proxy`, `/health`, `/`) have no
   JSON response schema because they return bytes/HTML/streams.
4. Most JSON endpoints return `Dict[str, Any]` and have no declared response model; treat
   their 200 schema as untyped until response models are added server-side.

None of these gaps modify existing behavior; they are candidates for a later additive
documentation pass.

## 5. Website compatibility

The React website continues to use the same backend and routes. Do not change route paths,
request bodies, or response shapes in the Android client without checking the generated spec
again.
