"""PalmStore (and general) ad blocking must be complete and case-insensitive."""

from movie_agent.config import AD_DOMAINS, is_ad_url, is_palmstore_ad_url
from movie_agent.network.url_classifier import classify_url


def test_palmstore_domains_are_blocked():
    assert any("palmstore" in d for d in AD_DOMAINS)
    for url in (
        "https://PalmStore.com/banner.js",
        "https://ads.palmstore.net/click?id=1",
        "https://cdn.palm-store.com/pop.js",
        "https://tracker.palmstoreads.com/px",
    ):
        assert is_ad_url(url), url
        assert is_palmstore_ad_url(url), url


def test_palmstore_is_not_a_download_target():
    result = classify_url("https://ads.palmstore.com/redirect?to=movie.mp4")
    assert result.url_type == "ADVERTISEMENT"


def test_unrelated_hosts_are_not_blocked():
    assert not is_palmstore_ad_url("https://thenkiri.com/episode/1")
    assert not is_ad_url("https://example.com/movie.mp4")
