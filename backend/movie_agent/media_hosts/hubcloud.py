"""Phase 6 — HubCloud / HubCloud-style host resolver (conservative).

HubCloud landing pages are HTML with a download button that may lead to a direct
resource OR to human verification. We never assume the button href is media. We
probe the page for human-verification signals and, where a direct resource is
discoverable via HTTP and passes validation, resolve it; otherwise we report
INTERMEDIATE (caller may try another candidate) or HUMAN_VERIFICATION_REQUIRED.
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host

logger = logging.getLogger(__name__)


class HubCloudResolver(HostResolver):
    hosts = ("hubcloud", "hubdrive", "hubcdn")

    async def resolve(self, url: str, ctx: ResolutionContext):
        return await resolve_direct_or_file_host(url, "hubcloud", resolver_name="hubcloud")
