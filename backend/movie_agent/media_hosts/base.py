"""Phase 6 — Media host resolver base abstraction.

Each host resolver answers four questions deterministically:
  1. Can I resolve this host?        (``supports``)
  2. Can I obtain a legitimate downloadable resource?
  3. Does the result require human verification?
  4. Is the resulting URL actually media?   (deferred to central validator)

Resolvers must NEVER bypass CAPTCHA / Turnstile / authentication. When a host
requires human verification they return HUMAN_VERIFICATION_REQUIRED with
``retryable=False``. When a host cannot be legitimately resolved they return
UNSUPPORTED rather than risking a false success.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from movie_agent.media.resolution_result import ResolutionResult, ResolutionStatus
from movie_agent.media.resolution_result import CandidateNode, CandidateNodeType

logger = logging.getLogger(__name__)


@dataclass
class ResolutionContext:
    """Shared context for a single resolve_media invocation."""

    title: str | None = None
    episode: int | None = None
    source: str | None = None
    use_browser: bool = False  # only enable when HTTP parsing is insufficient


class HostResolver(ABC):
    """Base class for host-specific media resolvers."""

    #: host substrings this resolver handles
    hosts: tuple[str, ...] = ()

    def supports(self, url: str) -> bool:
        low = (url or "").lower()
        return any(h in low for h in self.hosts)

    @abstractmethod
    async def resolve(self, url: str, ctx: ResolutionContext) -> ResolutionResult:
        """Resolve ``url`` to a ``ResolutionResult``.

        Must use the central media validator (range_probe / validate_bytes)
        rather than re-implementing media detection.
        """
        ...

    @staticmethod
    def _host_of(url: str) -> str:
        from urllib.parse import urlparse
        return (urlparse(url).hostname or "").lower()
