"""Main FastAPI application for MovieLoad."""

from __future__ import annotations
import os
import sys
import asyncio
from pathlib import Path

if sys.platform == "win32":
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    except Exception:
        pass

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from movie_agent.server.routes import router
from movie_agent.server.ws import ws_manager

app = FastAPI(
    title="MovieLoad Web App",
    description="Autonomous Multi-Genre Movie & Drama Downloader Backend",
    version="2.0.0"
)

# Enable GZip compression (shrinks JS/CSS/HTML/JSON by ~70-85%)
app.add_middleware(GZipMiddleware, minimum_size=500)

# Enable CORS for local network and mobile devices
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def on_startup():
    from movie_agent.server.task_runner import task_runner
    from movie_agent.catalogue_intelligence import (
        load_intelligence_store,
        warm_intelligence_caches,
    )
    from movie_agent.server.intelligence_pipeline import background_pipeline_loop
    task_runner.restore_persisted_tasks()
    load_intelligence_store()
    warm_intelligence_caches()
    asyncio.create_task(background_pipeline_loop())

app.include_router(router)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Real-time updates channel for download progress and remote HITL verification."""
    await ws_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            if msg_type == "click":
                # User tapped on verification frame
                sess_id = data.get("session_id")
                x = data.get("x_pct", 0.5)
                y = data.get("y_pct", 0.5)
                await ws_manager.forward_user_click(sess_id, x, y)
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok", "service": "MovieLoad"}


# Static assets serving with immutable HTTP caching
# backend/movie_agent/server/app.py -> repository root is parents[3]
frontend_dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
index_html_path = frontend_dist / "index.html"
assets_dir = frontend_dist / "assets"

_CACHED_INDEX_TEMPLATE: str | None = None
_CACHED_INDEX_MTIME: float = 0.0


def _load_index_template() -> str | None:
    """Read index.html, caching it until the file on disk changes.

    Vite emits content-hashed asset filenames, so a stale cached index.html
    points at bundles that no longer exist (404s). Re-reading whenever the
    file mtime changes keeps the served document in sync with the latest
    frontend build without requiring a backend restart.
    """
    global _CACHED_INDEX_TEMPLATE, _CACHED_INDEX_MTIME

    if not index_html_path.exists():
        return None

    try:
        mtime = index_html_path.stat().st_mtime
    except OSError:
        return None

    if _CACHED_INDEX_TEMPLATE is None or mtime != _CACHED_INDEX_MTIME:
        try:
            template = index_html_path.read_text(encoding="utf-8")
        except OSError:
            return _CACHED_INDEX_TEMPLATE
        _CACHED_INDEX_TEMPLATE = template
        _CACHED_INDEX_MTIME = mtime

    return _CACHED_INDEX_TEMPLATE


class ImmutableStaticFiles(StaticFiles):
    """StaticFiles with long-term immutable caching for hashed Vite build assets."""
    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


if assets_dir.exists():
    app.mount("/assets", ImmutableStaticFiles(directory=str(assets_dir)), name="assets")


# --- Progressive Web App files ------------------------------------------------
manifest_path = frontend_dist / "manifest.webmanifest"
service_worker_path = frontend_dist / "sw.js"
icons_dir = frontend_dist / "icons"
PWA_ICONS = {
    "icon-192.png",
    "icon-512.png",
    "icon-maskable-192.png",
    "icon-maskable-512.png",
}


@app.get("/manifest.webmanifest", include_in_schema=False)
async def pwa_manifest():
    if not manifest_path.is_file():
        return JSONResponse(status_code=404, content={"detail": "Manifest not found"})
    return FileResponse(
        manifest_path,
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=0, must-revalidate"},
    )


@app.get("/sw.js", include_in_schema=False)
async def pwa_service_worker():
    if not service_worker_path.is_file():
        return JSONResponse(status_code=404, content={"detail": "Service worker not found"})
    # Always revalidate the SW so a new build can update the cached shell.
    return FileResponse(
        service_worker_path,
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Service-Worker-Allowed": "/",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/icons/{filename}", include_in_schema=False)
async def pwa_icon(filename: str):
    if filename not in PWA_ICONS or not (icons_dir / filename).is_file():
        return JSONResponse(status_code=404, content={"detail": "Icon not found"})
    return FileResponse(
        icons_dir / filename,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def index_fallback_html() -> str:
    """Fallback UI rendered when frontend dist is not built."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MovieLoad Server</title>
    <style>
        body { background: #0B0F19; color: #E2E8F0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
        .card { background: rgba(30, 41, 59, 0.7); backdrop-filter: blur(12px); border: 1px solid rgba(56, 189, 248, 0.2); border-radius: 16px; padding: 32px; max-width: 500px; text-align: center; box-shadow: 0 20px 40px rgba(0,0,0,0.5); }
        h1 { color: #38BDF8; margin-top: 0; }
        a { color: #38BDF8; text-decoration: none; font-weight: bold; }
        .badge { display: inline-block; background: rgba(56, 189, 248, 0.15); color: #38BDF8; padding: 4px 12px; border-radius: 9999px; font-size: 13px; margin-bottom: 16px; }
    </style>
</head>
<body>
    <div class="card">
        <div class="badge">Backend Active</div>
        <h1>MovieLoad Server</h1>
        <p>FastAPI backend is running. Explore API documentation at <a href="/docs">/docs</a> or connect the React frontend.</p>
    </div>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def serve_root_index():
    """Optimized root document endpoint with mtime-aware caching and dynamic LCP preload injection."""
    html = _load_index_template()

    if html:
        # Dynamic LCP Preload Injection:
        # Preload the #1 trending poster to bypass script-based discovery delays
        from movie_agent.catalogue_intelligence import TRENDING_CACHE
        top_poster = ""
        items = TRENDING_CACHE.get("items") or []
        for it in items:
            p = it.get("poster")
            if p and str(p).startswith("http"):
                top_poster = str(p)
                break

        if top_poster:
            preload_tag = f'<link rel="preload" as="image" href="{top_poster}" fetchpriority="high">\n'
            if "<!-- LCP_PRELOAD_SLOT -->" in html:
                html = html.replace("<!-- LCP_PRELOAD_SLOT -->", preload_tag)
            elif "</head>" in html:
                html = html.replace("</head>", f"    {preload_tag}  </head>")

        return HTMLResponse(
            content=html,
            headers={
                "Cache-Control": "no-cache, must-revalidate",
                "X-Content-Type-Options": "nosniff",
            }
        )

    return HTMLResponse(content=index_fallback_html())


@app.get("/{full_path:path}", response_class=HTMLResponse)
async def spa_fallback(full_path: str):
    """SPA catch-all routing fallback for client-side navigation."""
    if full_path.startswith(
        ("api/", "ws", "docs", "openapi.json", "health", "assets/", "icons/")
    ) or full_path in ("manifest.webmanifest", "sw.js"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    return await serve_root_index()

