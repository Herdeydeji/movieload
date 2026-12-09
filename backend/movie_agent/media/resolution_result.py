"""Phase 6 — Typed results for the Media Resolution Engine.

These types augment (never replace) the existing ``ResultStatus`` /
``PipelineResult`` / ``StageResult`` taxonomy from ``movie_agent.types``.
The resolution layer reports a structured outcome that downstream consumers
(agent state machine, AI tools) map onto the existing PASS / PARTIAL /
NOT_TESTABLE / FAIL semantics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from movie_agent.types import DownloadCandidate, ResolvedMedia


class ResolutionStatus(str, Enum):
    """Outcome of attempting to resolve media from a candidate."""

    RESOLVED = "RESOLVED"                       # one or more direct media resources found
    INTERMEDIATE = "INTERMEDIATE"              # only intermediate/landing pages discovered
    HUMAN_VERIFICATION_REQUIRED = "HUMAN_VERIFICATION_REQUIRED"
    HUMAN_IN_THE_LOOP = "HUMAN_IN_THE_LOOP"    # interactive verification handoff active/completed
    UNSUPPORTED = "UNSUPPORTED"                # host/transport cannot be legitimately resolved
    INVALID = "INVALID"                        # bad scheme / malformed
    REDIRECT_LOOP = "REDIRECT_LOOP"
    FAILED = "FAILED"                          # transient network/parse error
    LIMIT_REACHED = "LIMIT_REACHED"            # depth/candidate/runtime cap


class CandidateNodeType(str, Enum):
    DETAIL = "DETAIL"
    EPISODE = "EPISODE"
    INTERMEDIATE = "INTERMEDIATE"
    FILE_HOST = "FILE_HOST"
    DIRECT_MEDIA = "DIRECT_MEDIA"
    ADVERTISEMENT = "ADVERTISEMENT"
    HUMAN_VERIFICATION = "HUMAN_VERIFICATION"
    HUMAN_IN_THE_LOOP = "HUMAN_IN_THE_LOOP"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass
class CandidateNode:
    """A single node in the candidate resolution graph."""

    url: str
    classification: CandidateNodeType
    host: str
    source: str = ""
    parent_url: str | None = None
    redirect_chain: list[str] = field(default_factory=list)
    depth: int = 0
    confidence: float = 0.5
    evidence: list[str] = field(default_factory=list)
    resolved_media: ResolvedMedia | None = None

    def to_compact(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "classification": self.classification.value,
            "host": self.host,
            "depth": self.depth,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence[:5],
        }


@dataclass
class ResolutionResult:
    """Structured outcome of media resolution for one input candidate."""

    status: ResolutionStatus
    candidates: list[DownloadCandidate] = field(default_factory=list)
    nodes: list[CandidateNode] = field(default_factory=list)
    resolved_media: ResolvedMedia | None = None
    blocked_reason: str | None = None
    retryable: bool = False
    evidence: list[str] = field(default_factory=list)
    # Observability snapshot
    source: str | None = None
    title: str | None = None
    elapsed_ms: int = 0
    direct_media_count: int = 0
    file_host_count: int = 0
    human_verification: bool = False
    best_confidence: float = 0.0

    def to_compact(self) -> dict[str, Any]:
        """Compact JSON-safe summary — never includes raw HTML."""
        return {
            "status": self.status.value,
            "candidates": len(self.candidates),
            "direct_media": self.direct_media_count,
            "file_hosts": self.file_host_count,
            "human_verification": self.human_verification,
            "best_confidence": round(self.best_confidence, 2),
            "retryable": self.retryable,
            "blocked_reason": self.blocked_reason,
            "evidence": self.evidence[:5],
        }
