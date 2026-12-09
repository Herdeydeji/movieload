"""Phase 6 — Candidate graph tests (bounds, cycles, dedup, ranking)."""

import pytest

from movie_agent.media.candidate_graph import CandidateGraph, normalize_url
from movie_agent.media.candidate_ranker import rank_candidates, downloadable_nodes
from movie_agent.media.resolution_result import CandidateNode, CandidateNodeType


def test_acyclic_add():
    g = CandidateGraph()
    n1 = g.add("https://a.com/x", CandidateNodeType.DETAIL, "a.com", depth=0)
    n2 = g.add("https://a.com/y", CandidateNodeType.INTERMEDIATE, "a.com", parent_url="https://a.com/x", depth=1)
    assert n1 is not None and n2 is not None
    assert len(g.nodes) == 2


def test_cycle_terminates():
    """A -> B -> A must not be added twice."""
    g = CandidateGraph()
    g.add("https://a.com/x", CandidateNodeType.DETAIL, "a.com", depth=0)
    g.add("https://a.com/y", CandidateNodeType.INTERMEDIATE, "a.com", parent_url="https://a.com/x", depth=1)
    # Re-adding the first URL (a cycle) is a duplicate and skipped.
    again = g.add("https://a.com/x", CandidateNodeType.DETAIL, "a.com", depth=2)
    assert again is None
    assert len(g.nodes) == 2


def test_depth_limit():
    g = CandidateGraph(max_depth=3)
    # depth 0..3 allowed; depth 4 rejected
    assert g.add("https://a.com/0", CandidateNodeType.DETAIL, "a.com", depth=0) is not None
    assert g.add("https://a.com/3", CandidateNodeType.DETAIL, "a.com", depth=3) is not None
    assert g.add("https://a.com/4", CandidateNodeType.DETAIL, "a.com", depth=4) is None


def test_candidate_limit():
    g = CandidateGraph(max_candidates=2)
    assert g.add("https://a.com/1", CandidateNodeType.DETAIL, "a.com") is not None
    assert g.add("https://a.com/2", CandidateNodeType.DETAIL, "a.com") is not None
    assert g.add("https://a.com/3", CandidateNodeType.DETAIL, "a.com") is None


def test_duplicate_tracking_params_normalized():
    u1 = "https://host.com/file.mp4?utm_source=tw&token=abc"
    u2 = "https://host.com/file.mp4?token=abc&ref=news"
    assert normalize_url(u1) == normalize_url(u2)
    g = CandidateGraph()
    g.add(u1, CandidateNodeType.DIRECT_MEDIA, "host.com")
    dup = g.add(u2, CandidateNodeType.DIRECT_MEDIA, "host.com")
    assert dup is None  # duplicate after normalization


def test_authorization_param_preserved():
    # 'token' is NOT in SAFE_STRIP_QUERY_PARAMS -> must be preserved.
    assert "token=abc" in normalize_url("https://h.com/f.mp4?token=abc")


def test_ranking_order():
    nodes = [
        CandidateNode(url="https://ad.com/x", classification=CandidateNodeType.ADVERTISEMENT, host="ad.com", confidence=0.9),
        CandidateNode(url="https://m.com/v.mp4", classification=CandidateNodeType.DIRECT_MEDIA, host="m.com", confidence=0.9),
        CandidateNode(url="https://p.com/f", classification=CandidateNodeType.FILE_HOST, host="p.com", confidence=0.6),
        CandidateNode(url="https://u.com/unknown", classification=CandidateNodeType.UNKNOWN, host="u.com", confidence=0.3),
    ]
    ranked = rank_candidates(nodes)
    order = [r.node.classification for r in ranked]
    assert order[0] == CandidateNodeType.DIRECT_MEDIA
    assert order[-1] == CandidateNodeType.ADVERTISEMENT
    # Direct media before file host before unknown.
    assert order.index(CandidateNodeType.FILE_HOST) < order.index(CandidateNodeType.UNKNOWN)


def test_downloadable_excludes_ad_and_hv():
    nodes = [
        CandidateNode(url="https://ad.com/x", classification=CandidateNodeType.ADVERTISEMENT, host="ad.com"),
        CandidateNode(url="https://v.com/v.mp4", classification=CandidateNodeType.DIRECT_MEDIA, host="v.com"),
        CandidateNode(url="https://h.com/v", classification=CandidateNodeType.HUMAN_VERIFICATION, host="h.com"),
    ]
    dl = downloadable_nodes(nodes)
    assert all(n.classification not in (CandidateNodeType.ADVERTISEMENT, CandidateNodeType.HUMAN_VERIFICATION) for n in dl)
    assert len(dl) == 1
