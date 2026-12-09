"""Phase 6 — Candidate ranking.

Ranking determines ORDER only. Validation (the existing media validator) always
determines truth. Scores never override validation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from movie_agent.media.resolution_result import CandidateNode, CandidateNodeType

logger = logging.getLogger(__name__)

# Ranking tiers (lower rank value = higher priority).
RANK_TIER = {
    CandidateNodeType.DIRECT_MEDIA: 1,
    CandidateNodeType.FILE_HOST: 2,
    CandidateNodeType.INTERMEDIATE: 3,
    CandidateNodeType.UNKNOWN: 4,
    CandidateNodeType.EPISODE: 4,
    CandidateNodeType.DETAIL: 5,
    CandidateNodeType.UNSUPPORTED: 6,
    CandidateNodeType.ADVERTISEMENT: 7,
    CandidateNodeType.HUMAN_VERIFICATION: 8,
}


@dataclass
class RankedCandidate:
    node: CandidateNode
    rank: int
    score: float

    def to_compact(self) -> dict[str, Any]:
        return {
            "url": self.node.url,
            "classification": self.node.classification.value,
            "rank": self.rank,
            "score": round(self.score, 3),
        }


def rank_candidates(nodes: list[CandidateNode]) -> list[RankedCandidate]:
    """Order candidates: verified direct media first, advert/HV last.

    Candidates that must never be sent to aria2c (advertisement, human
    verification) are ranked last and excluded from download by the caller.
    """
    ranked: list[RankedCandidate] = []
    for n in nodes:
        tier = RANK_TIER.get(n.classification, 4)
        # Within a tier, prefer higher confidence.
        score = n.confidence - (tier * 0.01)
        ranked.append(RankedCandidate(node=n, rank=tier, score=score))
    ranked.sort(key=lambda r: (r.rank, -r.score))
    return ranked


def downloadable_nodes(nodes: list[CandidateNode]) -> list[CandidateNode]:
    """Return only nodes safe to attempt downloading (excludes ad/HV/unsupported)."""
    return [
        n for n in nodes
        if n.classification not in (
            CandidateNodeType.ADVERTISEMENT,
            CandidateNodeType.HUMAN_VERIFICATION,
            CandidateNodeType.UNSUPPORTED,
        )
    ]
