"""Phase 6 — Pixeldrain resolver.

Pixeldrain exposes a public, non-authenticated file page and a documented direct
download endpoint. We resolve the file page to its direct resource and validate
it through the central media validator — never trusting the URL name alone.
"""

from __future__ import annotations

import logging
import re

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host, _unsupported

logger = logging.getLogger(__name__)

_FILE_ID_RE = re.compile(r"pixeldrain\.com/(?:u/|api/file/)?([A-Za-z0-9_\-]+)")


class PixeldrainResolver(HostResolver):
    hosts = ("pixeldrain.com",)

    async def resolve(self, url: str, ctx: ResolutionContext):
        m = _FILE_ID_RE.search(url)
        if not m:
            return _unsupported("pixeldrain", "no_file_id")
        file_id = m.group(1)
        # Documented public download endpoint. Validate before trusting it.
        direct = f"https://pixeldrain.com/api/file/{file_id}?download"
        return await resolve_direct_or_file_host(
            direct, "pixeldrain", resolver_name="pixeldrain"
        )
