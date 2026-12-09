"""Phase 6 — DownloadWella host resolver (conservative).

DownloadWella URLs discovered in catalog detail pages are HTML landing pages that
typically require browser-resolved human verification before exposing a direct
resource. We never bypass that. We classify the page and probe for direct media;
if only HTML/intermediate content is found we report INTERMEDIATE, and if explicit
verification is detected we report HUMAN_VERIFICATION_REQUIRED (non-retryable).
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host

logger = logging.getLogger(__name__)


class DownloadWellaResolver(HostResolver):
    hosts = ("downloadwella.com", "downloadwella")

    async def resolve(self, url: str, ctx: ResolutionContext):
        if ".html" in url.lower():
            try:
                import asyncio
                from movie_agent.server.task_runner import _resolve_single_landing_sync
                direct = await asyncio.to_thread(_resolve_single_landing_sync, url, "")
                if direct and direct != url:
                    return await resolve_direct_or_file_host(direct, "downloadwella", resolver_name="downloadwella")
            except Exception as e:
                logger.debug(f"DownloadWella fast form resolve exception: {e}")
        res = await resolve_direct_or_file_host(url, "downloadwella", resolver_name="downloadwella")
        # DownloadWella landing pages are almost always verification-gated; if we
        # only found an HTML landing page, mark it clearly as not downloadable.
        if res.status == ResolutionStatus.INTERMEDIATE:
            res.evidence.append("downloadwella_html_landing_not_media")
        return res
