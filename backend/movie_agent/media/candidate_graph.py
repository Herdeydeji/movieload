"""Phase 6 — Bounded candidate resolution graph.

The graph prevents:
  * cycles (A -> B -> A)
  * duplicate URLs (including harmless tracking params)
  * infinite redirects
  * unbounded candidate expansion

Limits are read from ``movie_agent.config`` so they are tunable, not hardcoded.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from urllib.parse import urlparse, parse_qs, urlencode

from movie_agent.config import (
    MAX_RESOLUTION_DEPTH,
    MAX_CANDIDATES,
    SAFE_STRIP_QUERY_PARAMS,
)
from movie_agent.media.resolution_result import CandidateNode, CandidateNodeType

logger = logging.getLogger(__name__)


def normalize_url(url: str) -> str:
    """Normalize a URL for deduplication: strip safe tracking params; lowercase host.

    Authorization-bearing query params (anything NOT in SAFE_STRIP_QUERY_PARAMS)
    are preserved so we never accidentally drop a required token.
    """
    try:
        p = urlparse(url.strip())
        if not p.scheme or not p.netloc:
            return url.strip()
        q = parse_qs(p.query, keep_blank_values=True)
        cleaned = {k: v for k, v in q.items() if k.lower() not in SAFE_STRIP_QUERY_PARAMS}
        # Rebuild preserving order is not critical; sort keys for determinism.
        new_query = urlencode(cleaned, doseq=True)
        scheme = p.scheme.lower()
        netloc = p.netloc.lower()
        path = p.path.rstrip("/") or p.path
        rebuilt = f"{scheme}://{netloc}{path}"
        if new_query:
            rebuilt += "?" + new_query
        return rebuilt
    except Exception:
        return url.strip()


@dataclass
class CandidateGraph:
    """Bounded graph of resolution candidates."""

    max_depth: int = MAX_RESOLUTION_DEPTH
    max_candidates: int = MAX_CANDIDATES
    nodes: list[CandidateNode] = field(default_factory=list)
    _seen: set[str] = field(default_factory=set)

    def __post_init__(self):
        self._seen = set()

    def seen(self, url: str) -> bool:
        return normalize_url(url) in self._seen

    def add(
        self,
        url: str,
        classification: CandidateNodeType,
        host: str,
        *,
        source: str = "",
        parent_url: str | None = None,
        redirect_chain: list[str] | None = None,
        depth: int = 0,
        confidence: float = 0.5,
        evidence: list[str] | None = None,
        resolved_media=None,
    ) -> CandidateNode | None:
        norm = normalize_url(url)
        if norm in self._seen:
            return None
        if depth > self.max_depth:
            return None
        if len(self.nodes) >= self.max_candidates:
            return None
        node = CandidateNode(
            url=url,
            classification=classification,
            host=host,
            source=source,
            parent_url=parent_url,
            redirect_chain=redirect_chain or [],
            depth=depth,
            confidence=confidence,
            evidence=evidence or [],
            resolved_media=resolved_media,
        )
        self._seen.add(norm)
        self.nodes.append(node)
        return node

    def would_cycle(self, url: str, parent_url: str | None) -> bool:
        """True if adding url as child of parent_url would recreate an existing edge."""
        # A simple, robust guard: if the normalized URL already exists anywhere
        # in the graph, it is a duplicate (cycle or repeat) and must be skipped.
        return self.seen(url)

    def has_capacity(self, depth: int) -> bool:
        return depth <= self.max_depth and len(self.nodes) < self.max_candidates
