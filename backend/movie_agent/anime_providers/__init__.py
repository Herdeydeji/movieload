"""Anime Providers package for MovieLoad."""

from movie_agent.anime_providers.base import AnimeResult, AnimeProvider
from movie_agent.anime_providers.anizone_provider import AniZoneAnimeProvider
from movie_agent.anime_providers.anilist_provider import AniListAnimeProvider
from movie_agent.anime_providers.service import MultiProviderAnimeService, anime_service

__all__ = [
    "AnimeResult",
    "AnimeProvider",
    "AniZoneAnimeProvider",
    "AniListAnimeProvider",
    "MultiProviderAnimeService",
    "anime_service",
]
