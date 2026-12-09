"""Phase 4: Content Identity & Genre Integrity tests."""

import pytest
from movie_agent.content_identity import (
    normalize_title, infer_content_type, genre_confidence,
    build_content_identity, get_catalog_scope, rank_sources
)
from movie_agent.types import ContentIdentity

# Genre matching

def test_bollywood_hindi_india_match():
    identity = ContentIdentity(title="Jawan", normalized_title="jawan", year="2023", genres=["Bollywood"], language=["Hindi"], country=["India"], source="mkvmoviespoint", source_url="https://mkvmoviespoint.art/jawan", confidence=0.9)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "MATCH"
    assert result.confidence >= 0.85
    assert any("language=Hindi" in e or "detail_page_language" in e for e in result.evidence)

def test_hollywood_mismatch_for_bollywood():
    identity = ContentIdentity(title="Toy Story 5", normalized_title="toy story 5", year="2026", genres=["Hollywood"], language=["English"], country=["USA"], source="newtoxic", source_url="https://newtoxic.com/movies/toy-story-5", confidence=0.9)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "MISMATCH"
    assert result.confidence >= 0.85

def test_unknown_metadata():
    identity = ContentIdentity(title="Unknown Movie", normalized_title="unknown movie", year="2026", genres=[], language=[], country=[], source="newtoxic", source_url="https://newtoxic.com/movies/unknown", confidence=0.3)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "UNKNOWN"
    assert result.confidence < 0.5

def test_weak_evidence_not_match():
    # Only title/year, no language/country/genre -> should be UNKNOWN, not MATCH
    identity = ContentIdentity(title="Jawan 2023", normalized_title="jawan", year="2023", genres=[], language=[], country=[], source="newtoxic", source_url="https://newtoxic.com/movies/jawan", confidence=0.5)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "UNKNOWN"
    assert "insufficient_metadata" in result.evidence or result.confidence < 0.6

# Content type

def test_movie_type():
    result = infer_content_type({"title": "Jawan 2023", "url": "https://example.com/movie/jawan", "is_movie": True})
    assert result.content_type == "MOVIE"

def test_series_type():
    result = infer_content_type({"title": "Reacher", "episodes": [1,2,3], "episode_count": 3})
    assert result.content_type == "SERIES"

def test_episode_type():
    result = infer_content_type({"title": "Episode 1", "url": "https://anizone.to/anime/naruto/episode/1"})
    assert result.content_type == "EPISODE"

def test_unknown_type():
    result = infer_content_type({"title": "Untitled", "url": "https://example.com/unknown"})
    # defaults to MOVIE with low confidence
    assert result.content_type in ("MOVIE", "UNKNOWN")

# Mixed catalog

def test_mixed_catalog_not_all_bollywood():
    # Simulate mixed catalog with Toy Story, Jawan, Reacher
    identities = [
        ContentIdentity(title="Toy Story 5", normalized_title="toy story 5", genres=["Hollywood"], language=["English"], country=["USA"], source="newtoxic", source_url="https://newtoxic.com/movies/toy", confidence=0.9),
        ContentIdentity(title="Jawan", normalized_title="jawan", genres=["Bollywood"], language=["Hindi"], country=["India"], source="newtoxic", source_url="https://newtoxic.com/movies/jawan", confidence=0.9),
        ContentIdentity(title="Reacher", normalized_title="reacher", genres=[], language=[], country=[], source="newtoxic", source_url="https://newtoxic.com/movies/reacher", confidence=0.6),
    ]
    results = [genre_confidence(i, "bollywood") for i in identities]
    # Only Jawan should be MATCH
    assert results[0].match == "MISMATCH"  # Toy Story is Hollywood mismatch
    assert results[1].match == "MATCH"
    assert results[2].match == "UNKNOWN"  # Reacher is series, insufficient
    # Ensure not all become Bollywood
    matches = [r for r in results if r.match == "MATCH"]
    assert len(matches) == 1

# Title normalization

def test_title_normalization():
    variants = ["Jawan (2023)", "JAWAN 2023", "Jawan.2023.1080p", "JAWAN-2023-HINDI", "Jawan 2023 1080p WEB-DL"]
    norms = [normalize_title(v) for v in variants]
    # All should normalize to same
    assert len(set(norms)) == 1
    assert norms[0] == "jawan"

def test_title_normalization_preserves_identity():
    # Jawan vs Jawan 2 should not collapse
    assert normalize_title("Jawan") != normalize_title("Jawan 2")
    # Apostrophes
    assert normalize_title("Don't Look Up") == "dont look up"

# Fallback routing

def test_fallback_routing_primary_unavailable():
    sources = [
        {"primary": "https://mkvmoviespoint.art", "health": "DNS_FAILURE", "source_url": "https://mkvmoviespoint.art"},
        {"primary": "https://newtoxic.com", "health": "AVAILABLE", "source_url": "https://newtoxic.com"},
    ]
    # Rank for Bollywood: even though newtoxic is mixed, it is AVAILABLE, so it will be first
    ranked = rank_sources(sources, "bollywood")
    assert ranked[0]["primary"] == "https://newtoxic.com"
    # But if newtoxic returns MISMATCH for Bollywood, agent should try next source
    # Simulate: primary unavailable -> fallback available but genre mismatch -> next source
    # This tests that MIXED catalog alone doesn't make it outrank GENRE_SPECIFIC if health differs
    # Here we verify that genre validation would discard newtoxic's Toy Story for Bollywood
    identity = ContentIdentity(title="Toy Story 5", normalized_title="toy story 5", genres=["Hollywood"], language=["English"], country=["USA"], source="newtoxic", source_url="https://newtoxic.com/movies/toy", confidence=0.9)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "MISMATCH"
    # Should continue searching another source, not download

# Unknown genre

def test_catalog_exists_insufficient_metadata_unknown():
    identity = ContentIdentity(title="Unknown Movie", normalized_title="unknown movie", year="2026", genres=[], language=[], country=[], source="newtoxic", source_url="https://newtoxic.com/movies/unknown", confidence=0.5)
    result = genre_confidence(identity, "bollywood")
    assert result.match == "UNKNOWN"
    assert "insufficient_metadata" in result.evidence or result.confidence < 0.5

# Agent propagation

def test_genre_filter_unreliable_no_download():
    from movie_agent.types import PipelineResult
    from movie_agent.ai.agent import decide_next_action
    # When genre is UNKNOWN, pipeline should be PARTIAL with GENRE_FILTER_UNRELIABLE, not download
    r = PipelineResult(status="PARTIAL", blocked_stage="GENRE_CHECK", reason="GENRE_FILTER_UNRELIABLE", retryable=False, fallback_available=True, completed_stages=["SEARCH","CATALOG"], candidate_count=3)
    d = decide_next_action(r)
    assert d["action"] == "FALLBACK_SOURCE"
    # If no fallback, report partial
    r2 = PipelineResult(status="PARTIAL", blocked_stage="GENRE_CHECK", reason="GENRE_FILTER_UNRELIABLE", retryable=False, fallback_available=False, completed_stages=["SEARCH","CATALOG"])
    d2 = decide_next_action(r2)
    assert d2["action"] == "REPORT_PARTIAL"

# Build identity

def test_build_content_identity():
    catalog_item = {"title": "Jawan 2023", "year": "2023", "url": "https://mkvmoviespoint.art/jawan"}
    detail_meta = {"language": ["Hindi"], "country": ["India"], "genres": ["Action"], "year": "2023"}
    identity = build_content_identity(catalog_item, detail_meta, source="mkvmoviespoint", source_url="https://mkvmoviespoint.art/jawan")
    assert identity.normalized_title == "jawan"
    assert identity.content_type in ("MOVIE","UNKNOWN")
    assert "Hindi" in identity.language
    assert "India" in identity.country

# Catalog scope

def test_catalog_scope():
    assert get_catalog_scope("https://thenkiri.com/drama")[0] == "GENRE_SPECIFIC"
    assert get_catalog_scope("https://newtoxic.com/movies/toy")[0] == "MIXED"
    assert get_catalog_scope("https://mkvmoviespoint.art/jawan")[0] == "GENRE_SPECIFIC"

# Validate via tool

def test_validate_content_identity_tool():
    import asyncio
    from movie_agent.ai.tools import validate_content_identity
    async def t():
        r = await validate_content_identity(title="Jawan", source_url="https://mkvmoviespoint.art/jawan", requested_genre="bollywood", year="2023", detail_meta={"language":["Hindi"],"country":["India"]})
        assert r["match"] == "MATCH"
        assert r["content_type"] in ("MOVIE","UNKNOWN")
        assert r["confidence"] > 0.8
        # Mismatch
        r2 = await validate_content_identity(title="Toy Story 5", source_url="https://newtoxic.com/movies/toy", requested_genre="bollywood", year="2026", detail_meta={"language":["English"],"country":["USA"]})
        assert r2["match"] == "MISMATCH"
        # Unknown
        r3 = await validate_content_identity(title="Unknown", source_url="https://newtoxic.com/movies/unknown", requested_genre="bollywood")
        assert r3["match"] == "UNKNOWN"
    asyncio.run(t())
