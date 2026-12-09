"""Network client with health checking and redirect handling."""

from __future__ import annotations

import time
import logging
from urllib.parse import urlparse

import httpx

from movie_agent.types import SourceHealth

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)
DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
MIN_REAL_HTML_LENGTH = 2000


async def check_source_health(base_url: str, timeout: httpx.Timeout | None = None) -> SourceHealth:
    parsed = urlparse(base_url)
    if not parsed.hostname:
        return SourceHealth(status="UNKNOWN")
    start = time.time()
    try:
        async with httpx.AsyncClient(timeout=timeout or DEFAULT_TIMEOUT, follow_redirects=False, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.get(base_url, follow_redirects=False)
            elapsed = round(time.time() - start, 3)
            ct = resp.headers.get("content-type", "")
            clen = resp.headers.get("content-length")
            try: clen_i = int(clen) if clen else None
            except: clen_i = None
            html_len = len(resp.text) if resp.text else 0
            # determine status
            if 200 <= resp.status_code < 300:
                if "text/html" in ct.lower() and html_len > MIN_REAL_HTML_LENGTH:
                    status = "AVAILABLE"
                elif "text/html" in ct.lower():
                    status = "PARTIAL"
                else:
                    status = "AVAILABLE_WITH_REDIRECT"
            elif 300 <= resp.status_code < 400:
                status = "AVAILABLE_WITH_REDIRECT"
            elif resp.status_code in (403, 429):
                status = "BLOCKED"
            elif 400 <= resp.status_code < 500:
                status = "PARTIAL"
            elif 500 <= resp.status_code < 600:
                status = "SERVER_ERROR"
            else:
                status = "UNKNOWN"
            markers = {"has_movie_structure": any(x in (resp.text or "").lower() for x in ['class="movie"', '<h1', '<title>'])} if resp.text else {}
            return SourceHealth(status=status, redirect_chain=[str(resp.url)], response_time=elapsed, content_type=ct or None, content_length=clen_i, html_length=html_len, site_markers=markers)
    except httpx.TimeoutException:
        return SourceHealth(status="TIMEOUT", response_time=round(time.time()-start,3))
    except httpx.ConnectError:
        return SourceHealth(status="DNS_FAILURE", response_time=round(time.time()-start,3))
    except Exception as e:
        logger.warning(f"health check error {base_url}: {e}")
        return SourceHealth(status="UNKNOWN", response_time=round(time.time()-start,3))
