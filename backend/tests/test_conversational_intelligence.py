"""Regression coverage for IntelliSearch conversational intent and plot matching."""

from unittest.mock import AsyncMock, patch

import pytest

from movie_agent.ai.conversational_agent import (
    ConversationalSearchRequest,
    _fallback_conversational_analysis,
    conversational_agent,
)
from movie_agent.ai.external_research import ResearchReport


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["hi", "Hello MovieLoad", "thanks"])
async def test_greetings_do_not_query_or_return_catalogue_cards(message):
    response = await conversational_agent.process_turn(
        ConversationalSearchRequest(session_id="greeting", message=message)
    )

    assert response.intent == "greeting"
    assert response.results == []
    assert response.diagnostic["retrieval_strategy"] == "conversation_no_retrieval"


@pytest.mark.parametrize(
    ("message", "expected_title"),
    [
        ("movie where a hitman gets revenge after his dog is killed", "John Wick"),
        ("korean drama woman with face blindness uses AI hologram glasses", "My Holo Love"),
        ("astronaut travels through a wormhole and time passes differently for his daughter", "Interstellar"),
    ],
)
def test_dumb_to_detailed_plot_descriptions_identify_the_right_title(message, expected_title):
    intent = _fallback_conversational_analysis(message, [], "All")

    assert intent.intent == "plot_search"
    assert intent.primary_title == expected_title
    assert intent.confidence >= 0.9


@pytest.mark.asyncio
async def test_known_plot_returns_only_the_verified_catalogue_title():
    catalogue_item = {
        "title": "John Wick (2014)",
        "url": "https://example.test/john-wick",
        "site": 3,
        "genre": "Hollywood",
        "year": 2014,
    }
    unrelated_item = {
        "title": "Random Romance Movie",
        "url": "https://example.test/random",
        "site": 3,
        "genre": "Hollywood",
        "year": 2024,
    }

    async def fake_catalog(*_args, **_kwargs):
        return [catalogue_item, unrelated_item]

    async def fake_overview(**kwargs):
        if "John Wick" in kwargs["raw_title"]:
            return "A retired hitman seeks revenge after criminals kill the puppy left by his wife."
        return "A couple falls in love during a holiday."

    with (
        patch("movie.fetch_catalog", new=fake_catalog),
        patch("movie_agent.ai.conversational_agent.perform_grounded_research", new=AsyncMock(return_value=ResearchReport(query="test"))),
        patch("movie_agent.ai.conversational_agent.resolve_verified_overview", new=fake_overview),
    ):
        response = await conversational_agent.process_turn(
            ConversationalSearchRequest(
                session_id="john-wick",
                message="movie where a hitman gets revenge after his dog is killed",
            )
        )

    assert [item["title"] for item in response.results] == ["John Wick (2014)"]
    assert response.diagnostic["identified_title"] == "John Wick"


@pytest.mark.asyncio
async def test_unverified_vague_plot_never_returns_a_random_catalogue_card():
    async def fake_catalog(*_args, **_kwargs):
        return [{
            "title": "Unrelated Title",
            "url": "https://example.test/unrelated",
            "site": 3,
            "genre": "Hollywood",
        }]

    async def fake_overview(**_kwargs):
        return "A man and a woman try to find love in a big city."

    with (
        patch("movie.fetch_catalog", new=fake_catalog),
        patch("movie_agent.ai.conversational_agent.perform_grounded_research", new=AsyncMock(return_value=ResearchReport(query="test"))),
        patch("movie_agent.ai.conversational_agent.resolve_verified_overview", new=fake_overview),
    ):
        response = await conversational_agent.process_turn(
            ConversationalSearchRequest(
                session_id="vague-plot",
                message="a movie about a man who has a difficult life",
            )
        )

    assert response.results == []
    assert response.diagnostic["scored_candidates_count"] == 0
