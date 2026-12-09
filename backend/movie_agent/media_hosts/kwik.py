"""Phase 6 — Kwik host resolver (conservative).

Kwik landing pages are HTML with embedded player/redirect logic and frequently
require human verification. We do not automate verification. We validate any
direct resource via HTTP; otherwise report INTERMEDIATE or HUMAN_VERIFICATION.
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host

logger = logging.getLogger(__name__)


class KwikResolver(HostResolver):
    hosts = ("kwik", "kwik.si", "kwik.cx")

    async def resolve(self, url: str, ctx: ResolutionContext):
        return await resolve_direct_or_file_host(url, "kwik", resolver_name="kwik")
