"""Phase 6 — Media host resolver registry.

Maps host substrings to resolver instances. Importing this module must NEVER
raise if a host library is unavailable; unsupported hosts are simply absent and
the engine reports UNSUPPORTED for them.
"""

from __future__ import annotations

import logging

from movie_agent.media_hosts.base import HostResolver

logger = logging.getLogger(__name__)

# Lazily import to avoid hard import failures; each resolver is isolated.
_RESOLVERS: list[HostResolver] = []


def _build_registry() -> list[HostResolver]:
    resolvers: list[HostResolver] = []
    specs = [
        ("pixeldrain", "pixeldrain.PixeldrainResolver"),
        ("google_drive", "google_drive.GoogleDriveResolver"),
        ("mega", "mega.MegaResolver"),
        ("hubcloud", "hubcloud.HubCloudResolver"),
        ("kwik", "kwik.KwikResolver"),
        ("downloadwella", "downloadwella.DownloadWellaResolver"),
        ("wetafiles", "wetafiles.WetaFilesResolver"),
    ]
    for module_name, cls_path in specs:
        try:
            mod = __import__(
                f"movie_agent.media_hosts.{module_name}", fromlist=[cls_path.split(".")[0]]
            )
            cls = getattr(mod, cls_path.split(".")[-1])
            resolvers.append(cls())
        except Exception as e:  # pragma: no cover - defensive
            logger.warning(f"Could not load host resolver {module_name}: {e}")
    return resolvers


REGISTRY: list[HostResolver] = _build_registry()


def get_resolver(url: str) -> HostResolver | None:
    for r in REGISTRY:
        if r.supports(url):
            return r
    return None


def resolver_capabilities() -> dict[str, str]:
    """Compact capability report (used by doctor / diagnostics)."""
    out: dict[str, str] = {}
    for r in REGISTRY:
        name = type(r).__name__.replace("Resolver", "")
        out[name] = "READY"
    # Mega is intentionally unsupported rather than falsely READY.
    for r in REGISTRY:
        if type(r).__name__ == "MegaResolver":
            out["Mega"] = "UNSUPPORTED"
    return out


# Re-exports for convenient imports in tests / orchestration.
from movie_agent.media_hosts.pixeldrain import PixeldrainResolver
from movie_agent.media_hosts.google_drive import GoogleDriveResolver
from movie_agent.media_hosts.mega import MegaResolver
from movie_agent.media_hosts.hubcloud import HubCloudResolver
from movie_agent.media_hosts.kwik import KwikResolver
from movie_agent.media_hosts.downloadwella import DownloadWellaResolver
from movie_agent.media_hosts.base import HostResolver, ResolutionContext
