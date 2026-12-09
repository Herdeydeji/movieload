"""Anime Provider Abstraction Base Models and Interface."""

from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any


@dataclass
class AnimeResult:
    """Normalized representation of an anime search or catalog item."""
    id: str
    title: str
    url: str
    poster: Optional[str] = None
    release_year: Optional[str] = None
    episodes: Optional[str] = None
    alternative_titles: List[str] = field(default_factory=list)
    description: Optional[str] = None
    type: str = "Anime"
    status: str = "Completed"
    genres: List[str] = field(default_factory=list)
    provider: str = "unknown"
    provider_id: Optional[str] = None

    def to_catalog_dict(self) -> Dict[str, Any]:
        """Convert to standard MovieLoad catalog item dict."""
        return {
            "title": self.title,
            "url": self.url,
            "poster": self.poster,
            "year": self.release_year,
            "episodes": self.episodes,
            "description": self.description,
            "genres": self.genres,
            "provider": self.provider,
            "genre": "Anime",
            "site": 5,
        }


class AnimeProvider(ABC):
    """Abstract interface for anime content and metadata providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider identifier."""
        pass

    @property
    @abstractmethod
    def priority(self) -> int:
        """Priority order (lower number = higher priority)."""
        pass

    @abstractmethod
    async def search(self, query: str, max_items: int = 20) -> List[AnimeResult]:
        """Search for anime by query string."""
        pass

    @abstractmethod
    async def get_catalog(self, page: int = 1, max_items: int = 25) -> List[AnimeResult]:
        """Fetch general catalog items."""
        pass

    @abstractmethod
    async def availability(self) -> bool:
        """Check if provider is online and available."""
        pass
