"""Adapters registry – factory for site-specific source adapters.

Maps site choice numbers (1-6) to their corresponding SourceAdapter implementations.
Used by the agent orchestration to select the appropriate adapter for each genre.
"""

from __future__ import annotations

from movie_agent.adapters.thenkiri import ThenkiriAdapter
from movie_agent.adapters.dramakey import DramakeyAdapter
from movie_agent.adapters.hollywood import HollywoodAdapter
from movie_agent.adapters.nollywood import NollywoodAdapter
from movie_agent.adapters.anime import AnimeAdapter
from movie_agent.adapters.bollywood import BollywoodAdapter
from movie_agent.adapters.archive_adapter import ArchiveAdapter
from movie_agent.adapters.cartoon_adapter import CartoonAdapter
from movie_agent.adapters.goojara import GoojaraAdapter


# Registry: site_choice_key -> adapter class
ADAPTER_REGISTRY: dict[str, type] = {
    "1": ThenkiriAdapter,
    "2": DramakeyAdapter,
    "3": HollywoodAdapter,
    "4": NollywoodAdapter,
    "5": AnimeAdapter,
    "6": BollywoodAdapter,
    "7": CartoonAdapter,
    "19": GoojaraAdapter,
    "goojara": GoojaraAdapter,
}


def get_adapter(site_choice: str) -> type:
    """Return the SourceAdapter class for a given site choice.

    Args:
        site_choice: "1"-"7" or "19" or adapter key name.

    Returns:
        Subclass of SourceAdapter configured for the requested genre.

    Raises:
        ValueError: If site_choice is not recognized.
    """
    adapter_class = ADAPTER_REGISTRY.get(str(site_choice))
    if adapter_class is None:
        raise ValueError(f"Unknown site choice: {site_choice}.")
    return adapter_class


def list_available_adapters() -> list[str]:
    """Return a list of adapter display names keyed by choice number."""
    return [
        f"[{key}] {ADAPTER_REGISTRY[key].__name__}"
        for key in sorted(ADAPTER_REGISTRY.keys())
    ]