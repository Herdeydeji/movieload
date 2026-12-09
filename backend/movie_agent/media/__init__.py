"""Phase 6 — Media Resolution Engine package."""

from __future__ import annotations

from movie_agent.media.resolver import MediaResolver
from movie_agent.media.candidate_graph import CandidateGraph, normalize_url
from movie_agent.media.candidate_ranker import rank_candidates, downloadable_nodes
from movie_agent.media.detectors import (
    detect_human_verification,
    detect_intermediate_page,
    is_html_bytes,
    HumanVerificationDetection,
)
from movie_agent.media.resolution_result import (
    ResolutionResult,
    ResolutionStatus,
    CandidateNode,
    CandidateNodeType,
)

__all__ = [
    "MediaResolver",
    "CandidateGraph",
    "normalize_url",
    "rank_candidates",
    "downloadable_nodes",
    "detect_human_verification",
    "detect_intermediate_page",
    "is_html_bytes",
    "HumanVerificationDetection",
    "ResolutionResult",
    "ResolutionStatus",
    "CandidateNode",
    "CandidateNodeType",
]
