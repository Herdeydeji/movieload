"""Unit and regression tests for Content Overview and Plot Summary Accuracy."""

import pytest
from unittest.mock import patch, AsyncMock

from movie_agent.content_overview import (
    is_valid_plot_summary,
    clean_plot_summary,
    extract_source_plot_summary,
    resolve_verified_overview,
    CLASSIC_ANIMATION_PLOTS,
)
from bs4 import BeautifulSoup


def test_is_valid_plot_summary():
    """Verify that only genuine narrative prose is accepted as a plot summary."""
    # Genuine plot summary should pass
    valid_plot = (
        "A dedicated detective investigates a mysterious disappearance in a remote coastal town, "
        "only to uncover a clandestine syndicate operating within the local authorities."
    )
    assert is_valid_plot_summary(valid_plot) is True

    # Short strings must fail
    assert is_valid_plot_summary("Short summary") is False
    assert is_valid_plot_summary("") is False
    assert is_valid_plot_summary(None) is False

    # Download instructions and links must fail
    assert is_valid_plot_summary("Download full movie in 1080p HD quality with English subtitles. Click here.") is False
    assert is_valid_plot_summary("Join our Telegram channel for the latest releases and updates.") is False
    assert is_valid_plot_summary("Highly recommended! Use VLC or MX Player app to watch this video without audio issues.") is False

    # Generic developer/agent boilerplate must fail
    assert is_valid_plot_summary("Direct host and streaming links extracted by Movie Agent.") is False
    assert is_valid_plot_summary("Experience Amsterdam, available in high-definition verified media formats. Choose individual episodes or download all files at high speed.") is False
    assert is_valid_plot_summary("Downloaded personal media saved on device. 1 video file(s) available for streaming and offline playback.") is False
    assert is_valid_plot_summary("Popeye the Sailor — Verified animated feature ready for instant streaming and high-speed direct download.") is False

    # Technical metadata lists must fail
    tech_meta = "Filename: Movie.2024.720p.mkv Filesize: 450 MB Duration: 1h 45m Audio: AAC 2.0 Resolution: 1280x720"
    assert is_valid_plot_summary(tech_meta) is False

    # Forum spam / marketing boilerplate must fail
    assert is_valid_plot_summary("Iam buying a book. Ihave bought a book. Iwill have written a book. Iam buying a book.") is False
    assert is_valid_plot_summary("DramaKey is the home of all Asian, Movies and Dramas. Download your favorite series here.") is False


def test_clean_plot_summary():
    """Verify stripping of leading labels and trailing promotional tags."""
    raw = "Synopsis: An elite operative is framed for treason and must survive while hunting down the mole. Source: Wikipedia"
    cleaned = clean_plot_summary(raw)
    assert not cleaned.startswith("Synopsis:")
    assert "elite operative" in cleaned
    assert "Source: Wikipedia" not in cleaned


def test_extract_source_plot_summary_from_dom():
    """Verify DOM extraction prioritizes genuine narrative over download boilerplate."""
    html_with_boilerplate = """
    <html><body>
    <div class="entry-content">
        <p>Download Veil of Shadows (Chinese Drama). DramaKey is the home of all Asian, Movies and Dramas.</p>
        <p>Lu Wuyi, the youngest nine-tailed fox of the mysterious Formless Moon Sect, sets out on a perilous mission with her companions.</p>
        <p>Filename: Veil.of.Shadows.S01E01.mkv Filesize: 95 MB</p>
    </div>
    </body></html>
    """
    soup = BeautifulSoup(html_with_boilerplate, "html.parser")
    extracted = extract_source_plot_summary(soup)
    assert extracted is not None
    assert "Lu Wuyi, the youngest nine-tailed fox" in extracted
    assert "DramaKey is the home" not in extracted


@pytest.mark.asyncio
async def test_resolve_source_first():
    """A valid source synopsis must be accepted immediately without external lookups."""
    genuine_source_text = (
        "When an ancient artifact is stolen from the national museum, a retired art thief "
        "is coerced into assembling his former crew for one final heist."
    )
    result = await resolve_verified_overview(
        raw_title="The Heist",
        year="2024",
        source_synopsis=genuine_source_text
    )
    assert result == genuine_source_text


@pytest.mark.asyncio
async def test_classic_cartoons_plot():
    """Classic cartoons must return their authentic narrative summaries."""
    popeye = await resolve_verified_overview(
        raw_title="Popeye the Sailor Meets Sindbad the Sailor",
        genre="Cartoon",
        content_type="movie"
    )
    assert "Sindbad the Sailor proclaims himself the greatest sailor" in popeye
    assert "spinach-powered" in popeye

    superman = await resolve_verified_overview(
        raw_title="Superman (1941)",
        genre="Cartoon",
        content_type="movie"
    )
    assert "Metropolis" in superman
    assert "Lois Lane" in superman


@pytest.mark.asyncio
async def test_disambiguate_duplicate_movie_titles():
    """Disambiguate titles sharing a name across different years and media types."""
    # 'Home (2015)' should match the DreamWorks animation
    home_2015 = await resolve_verified_overview(
        raw_title="Home",
        year="2015",
        content_type="movie",
        genre="Hollywood"
    )
    assert "animated" in home_2015.lower() or "alien" in home_2015.lower() or "boov" in home_2015.lower() or "science fiction" in home_2015.lower()
    # It must NOT be the 2020 docuseries about architecture
    assert "innovative homes" not in home_2015.lower()


@pytest.mark.asyncio
async def test_safe_fallback_no_hallucination():
    """If a title cannot be verified, return safe unavailable message without hallucination."""
    fake_title = "ZzzzX999NonExistentUnrealMovieTitle999"
    result = await resolve_verified_overview(
        raw_title=fake_title,
        year="2029",
        content_type="movie"
    )
    assert result == "Plot summary unavailable at the moment."
