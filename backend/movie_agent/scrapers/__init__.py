"""Scraper registry – factory for site-specific fetchers."""
from __future__ import annotations

from movie_agent.config import SITE_REGISTRY


def get_scraper(site_choice: str):
    """Return the fetch_catalog callable for a site choice."""
    cfg = SITE_REGISTRY.get(site_choice)
    scraper_type = cfg.get("scraper") if cfg else None

    # Resolve based on scraper declared in SITE_REGISTRY or fallback to site_choice ID
    if scraper_type == "thenkiri" or site_choice == "1":
        from movie_agent.scrapers.thenkiri_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "dramakey" or site_choice == "2":
        from movie_agent.scrapers.dramakey_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "hollywood" or site_choice == "3":
        from movie_agent.scrapers.hollywood_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "nollywood" or site_choice == "4":
        from movie_agent.scrapers.nollywood_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "anime" or site_choice == "5":
        from movie_agent.scrapers.anime_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "bollywood" or site_choice == "6":
        from movie_agent.scrapers.bollywood_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "cartoon" or site_choice == "7":
        from movie_agent.scrapers.cartoon_scraper import fetch_catalog
        return fetch_catalog
    if scraper_type == "goojara" or site_choice in ("19", "goojara"):
        from movie_agent.scrapers.goojara_scraper import fetch_catalog
        return fetch_catalog
    raise ValueError(f"Unknown site choice: {site_choice}")
