"""Phase 6 — Google Drive resolver (conservative, no auth bypass)."""

from __future__ import annotations

import logging
import re

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus
from movie_agent.media_hosts._http import resolve_direct_or_file_host, _unsupported

logger = logging.getLogger(__name__)

_FILE_RE = re.compile(r"drive\.google\.com/(?:file/d/|uc\?id=)([A-Za-z0-9_\-]+)")


class GoogleDriveResolver(HostResolver):
    hosts = ("drive.google.com",)

    async def resolve(self, url: str, ctx: ResolutionContext):
        m = _FILE_RE.search(url)
        if not m:
            return _unsupported("gdrive", "no_file_id")
        file_id = m.group(1)
        # Publicly accessible download flow only. We do NOT use the interactive
        # confirmation endpoint that requires cookies/captcha; we validate the
        # direct export URL and let the central validator decide. If Drive serves
        # an HTML interstitial (auth/quota/robot check) the validator will reject
        # it as non-media and we report INTERMEDIATE / HUMAN_VERIFICATION.
        direct = f"https://drive.google.com/uc?export=download&id={file_id}"
        res = await resolve_direct_or_file_host(direct, "gdrive", resolver_name="gdrive")
        # Drive frequently returns an HTML confirmation page for large files;
        # that is NOT a media failure of our code — it is an external limitation.
        if res.status == ResolutionStatus.INTERMEDIATE:
            res.blocked_reason = "gdrive_html_interstitial"
            res.evidence.append("gdrive_html_interstitial_not_media")
        return res
