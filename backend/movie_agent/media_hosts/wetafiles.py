"""Phase 6 — WetaFiles host resolver.

WetaFiles URLs discovered in catalog detail pages are HTML landing pages that
contain download forms. We resolve them using fast HTTP form submission
and probe for direct media.
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host

logger = logging.getLogger(__name__)


class WetaFilesResolver(HostResolver):
    hosts = ("wetafiles.com", "wetafiles")

    async def resolve(self, url: str, ctx: ResolutionContext):
        if ".html" in url.lower():
            try:
                import asyncio
                from movie_agent.server.task_runner import _resolve_single_landing_sync
                direct = await asyncio.to_thread(_resolve_single_landing_sync, url, "")
                if direct and direct != url:
                    return await resolve_direct_or_file_host(direct, "wetafiles", resolver_name="wetafiles")
            except Exception as e:
                logger.debug(f"WetaFiles fast form resolve exception: {e}")
        res = await resolve_direct_or_file_host(url, "wetafiles", resolver_name="wetafiles")
        if res.status == ResolutionStatus.INTERMEDIATE:
            res.evidence.append("wetafiles_html_landing_not_media")
        return res
