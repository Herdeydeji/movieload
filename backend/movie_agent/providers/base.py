"""Unified Content Provider Architecture and Common Content Model for MovieLoad."""

from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any


@dataclass
class NormalizedContent:
    """Canonical normalized content model across all MovieLoad providers."""
    id: str
    title: str
    type: str = "movie"  # "movie" | "series" | "anime"
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    description: Optional[str] = None
    release_date: Optional[str] = None
    year: Optional[str] = None
    genres: List[str] = field(default_factory=list)
    rating: Optional[str] = None
    language: Optional[str] = None
    country: Optional[str] = None
    episodes: Optional[str] = None
    seasons: Optional[int] = None
    source: str = ""
    source_id: Optional[str] = None
    detail_url: str = ""

    def to_catalog_dict(self, default_site: int = 19) -> Dict[str, Any]:
        """Convert to standard MovieLoad catalog item dictionary."""
        return {
            "title": self.title,
            "url": self.detail_url,
            "poster": self.poster,
            "year": self.year or self.release_date,
            "episodes": self.episodes or ("Series" if self.type == "series" else "Feature Movie"),
            "description": self.description,
            "genres": self.genres,
            "genre": self.genres[0] if self.genres else "Movie",
            "source": self.source,
            "site": default_site,
        }


class ContentProvider(ABC):
    """Abstract interface for all content providers in MovieLoad."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider unique name identifier."""
        pass

    @property
    @abstractmethod
    def priority(self) -> int:
        """Fallback priority ranking (1 = primary, 10 = low fallback)."""
        pass

    @abstractmethod
    async def search(self, query: str, max_items: int = 25) -> List[NormalizedContent]:
        """Search content with normalized output."""
        pass

    @abstractmethod
    async def get_catalog(self, page: int = 1, max_items: int = 25) -> List[NormalizedContent]:
        """Get general catalog items."""
        pass

    @abstractmethod
    async def is_available(self) -> bool:
        """Check provider operational status."""
        pass
