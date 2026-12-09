"""Phase 6 — Mega resolver.

Mega uses encrypted, non-HTTP-direct transfers. Per the Phase 6 spec, claiming
direct media merely because ``mega.nz/file/...`` exists would be a false success.
We do not implement cryptographic/access-control bypasses, so Mega is
UNSUPPORTED. This is preferable to a fabricated successful download.
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver, ResolutionContext
from movie_agent.media.resolution_result import ResolutionStatus

logger = logging.getLogger(__name__)


class MegaResolver(HostResolver):
    hosts = ("mega.nz", "mega.io")

    async def resolve(self, url: str, ctx: ResolutionContext):
        from movie_agent.media.resolution_result import ResolutionResult
        return ResolutionResult(
            status=ResolutionStatus.UNSUPPORTED,
            blocked_reason="mega_encrypted_transfer_unsupported",
            retryable=False,
            evidence=["mega_requires_encrypted_client_transfer"],
        )
