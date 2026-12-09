"""Phase 6 — Media Resolution Engine.

Turns an episode/movie detail URL (or a DownloadCandidate) into zero or more
validated ``DownloadCandidate``/``ResolvedMedia`` objects, modelling the process
as a bounded candidate graph with host-specific resolvers.

Design principles (per AGENTS.md + Phase 6 spec):
  * Validation truth lives in the central media validator — never duplicated.
  * Human verification is detected and reported, never bypassed.
  * Limits (depth/candidates/runtime) bound the search; no infinite expansion.
  * The engine produces candidates; the downloader owns the actual download.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from movie_agent.config import (
    MAX_RESOLUTION_DEPTH,
    MAX_CANDIDATES,
    MAX_RESOLUTION_RUNTIME,
    SINGLE_RESOLVER_TIMEOUT,
)
from movie_agent.media.resolution_result import (
    ResolutionResult,
    ResolutionStatus,
    CandidateNode,
    CandidateNodeType,
)
from movie_agent.media.candidate_graph import CandidateGraph, normalize_url
from movie_agent.media.candidate_ranker import rank_candidates, downloadable_nodes
from movie_agent.media.detectors import detect_human_verification
from movie_agent.network.url_classifier import classify_url, REJECTED_SCHEMES
from movie_agent.network.client import DEFAULT_USER_AGENT
from movie_agent.types import DownloadCandidate, ResolvedMedia


def _get_host_resolver(url: str):
    """Lazy import to avoid a circular import with movie_agent.media_hosts."""
    from movie_agent.media_hosts import get_resolver
    return get_resolver(url)

logger = logging.getLogger(__name__)


class MediaResolver:
    """Default orchestrating resolver for the agent."""

    def __init__(
        self,
        max_depth: int = MAX_RESOLUTION_DEPTH,
        max_candidates: int = MAX_CANDIDATES,
        max_runtime: float = MAX_RESOLUTION_RUNTIME,
    ):
        self.max_depth = max_depth
        self.max_candidates = max_candidates
        self.max_runtime = max_runtime
        self._cache: dict[str, ResolutionResult] = {}

    # -- public API --------------------------------------------------------

    async def resolve_candidate(
        self,
        candidate: DownloadCandidate | None = None,
        *,
        url: str | None = None,
        title: str | None = None,
        episode: int | None = None,
        source: str | None = None,
    ) -> ResolutionResult:
        """Resolve a candidate (or raw url) into a ResolutionResult."""
        if candidate is not None:
            url = candidate.url
            title = title or candidate.title
            source = source or candidate.source_url
        if not url:
            return ResolutionResult(
                status=ResolutionStatus.INVALID,
                blocked_reason="no_url",
                retryable=False,
                evidence=["empty_url"],
            )
        cache_key = normalize_url(url)
        if cache_key in self._cache:
            return self._cache[cache_key]

        start = time.time()
        graph = CandidateGraph(max_depth=self.max_depth, max_candidates=self.max_candidates)

        # Layer 1: scheme guard — only http/https are supported transports.
        from urllib.parse import urlparse
        scheme = urlparse(url).scheme.lower()
        if scheme not in ("http", "https"):
            res = ResolutionResult(
                status=ResolutionStatus.INVALID,
                blocked_reason="invalid_scheme",
                retryable=False,
                evidence=[f"rejected_scheme:{scheme}"],
            )
            self._cache[cache_key] = res
            return res

        status, nodes = await self._expand(url, graph, title=title, source=source, start=start)

        # Build ranking + pick best media.
        ranked = rank_candidates(graph.nodes)
        dl_nodes = downloadable_nodes(graph.nodes)
        resolved: ResolvedMedia | None = None
        direct_count = 0
        file_host_count = 0
        hv = False
        best_conf = 0.0
        cand_list: list[DownloadCandidate] = []
        for n in dl_nodes:
            if n.resolved_media is not None:
                if n.classification == CandidateNodeType.DIRECT_MEDIA:
                    direct_count += 1
                    best_conf = max(best_conf, n.confidence)
                    if resolved is None:
                        resolved = n.resolved_media
                elif n.classification == CandidateNodeType.FILE_HOST:
                    file_host_count += 1
            if n.classification in (CandidateNodeType.ADVERTISEMENT,):
                continue
            cand_list.append(self._to_candidate(n))

        for n in graph.nodes:
            if n.classification == CandidateNodeType.HUMAN_VERIFICATION:
                hv = True

        elapsed_ms = int((time.time() - start) * 1000)

        # Decide final status.
        if resolved is not None:
            final_status = ResolutionStatus.RESOLVED
        elif hv:
            final_status = ResolutionStatus.HUMAN_VERIFICATION_REQUIRED
        elif status == ResolutionStatus.REDIRECT_LOOP:
            final_status = ResolutionStatus.REDIRECT_LOOP
        elif status == ResolutionStatus.LIMIT_REACHED:
            final_status = ResolutionStatus.LIMIT_REACHED
        else:
            final_status = ResolutionStatus.INTERMEDIATE

        result = ResolutionResult(
            status=final_status,
            candidates=cand_list,
            nodes=graph.nodes,
            resolved_media=resolved,
            retryable=final_status in (ResolutionStatus.INTERMEDIATE, ResolutionStatus.LIMIT_REACHED),
            blocked_reason=(
                "HUMAN_VERIFICATION_REQUIRED"
                if hv and resolved is None
                else None
            ),
            evidence=[f"expanded:{len(graph.nodes)}", f"status:{status.value}"],
            source=source,
            title=title,
            elapsed_ms=elapsed_ms,
            direct_media_count=direct_count,
            file_host_count=file_host_count,
            human_verification=hv,
            best_confidence=best_conf,
        )
        self._cache[cache_key] = result
        return result

    async def resolve_interactive(
        self,
        url: str,
        *,
        title: str | None = None,
        source: str | None = None,
        timeout: float = 120.0,
    ) -> ResolutionResult:
        """Human-in-the-Loop (HITL) resolution: launches a visible (headed) browser
        for the user to complete a verification/CAPTCHA challenge, then captures the
        post-verification target URL and resolves the media.
        """
        from urllib.parse import urlparse
        scheme = urlparse(url).scheme.lower()
        if scheme not in ("http", "https"):
            return ResolutionResult(
                status=ResolutionStatus.INVALID,
                blocked_reason="invalid_scheme",
                retryable=False,
                evidence=[f"rejected_scheme:{scheme}"],
            )

        from playwright.async_api import async_playwright
        logger.info("[HITL] Starting interactive resolution for %s", url)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=False)
                context = await browser.new_context()
                from movie_agent.config import is_palmstore_ad_url
                await context.route(
                    "**/*",
                    lambda route, req: route.abort() if is_palmstore_ad_url(req.url) else route.continue_(),
                )
                page = await context.new_page()

                print(f"\n{'='*70}")
                print(f"[HUMAN-IN-THE-LOOP] Interactive Verification Window Opened")
                print(f"URL: {url}")
                print("Please complete the CAPTCHA / verification in the browser window.")
                print(f"Waiting up to {int(timeout)}s for post-verification navigation...")
                print(f"{'='*70}\n")

                await page.goto(url, wait_until="domcontentloaded", timeout=45000)

                start_t = time.time()
                resolved_url = None
                norm_init_url = normalize_url(url).lower()
                is_challenge_page = any(p in norm_init_url for p in ("areyouhuman", "challenge", "captcha"))

                # Capture network media streams (HLS/m3u8/mp4) during interactive session
                captured_streams: list[str] = []
                def _on_hitl_res(response):
                    ru = response.url
                    r_low = ru.lower()
                    r_ct = response.headers.get("content-type", "").lower()
                    if any(k in r_low for k in (".mp4", ".mkv", ".m3u8")) or "video/" in r_ct or "mpegurl" in r_ct:
                        if not any(bad in r_low for bad in ("ad.", "google", "doubleclick", "analytics", "banner")):
                            captured_streams.append(ru)
                page.on("response", _on_hitl_res)

                while time.time() - start_t < timeout:
                    await asyncio.sleep(2)
                    try:
                        if page.is_closed():
                            break

                        # Check if network response captured a direct media stream
                        if captured_streams:
                            resolved_url = captured_streams[0]
                            break

                        cur_url = page.url
                        norm_cur_url = normalize_url(cur_url).lower()

                        # Only count as post-verification navigation if the initial URL was a challenge page
                        # and has now navigated to a real landing/media URL
                        if is_challenge_page and norm_cur_url != norm_init_url:
                            hv = detect_human_verification(None, cur_url)
                            if not hv.detected and not any(p in norm_cur_url for p in ("areyouhuman", "challenge", "captcha")):
                                resolved_url = cur_url
                                await asyncio.sleep(2)
                                resolved_url = page.url
                                break

                        # Check if page DOM contains direct file links
                        links = await page.evaluate(r"""() => {
                            const all = Array.from(document.querySelectorAll('a[href]')).map(a => a.href);
                            return all.filter(h => {
                                const lower = h.toLowerCase();
                                if (lower.includes('areyouhuman') || lower.endsWith('.html') || lower.endsWith('/')) return false;
                                return lower.endsWith('.mp4') || lower.endsWith('.mkv') || lower.endsWith('.m3u8') ||
                                       lower.includes('pixeldrain.com/u/') ||
                                       lower.includes('/dwbe/') || lower.includes('/fsmc/') ||
                                       lower.includes('/d/') || lower.includes('downloadwella.com/d/');
                            });
                        }""")
                        if links:
                            resolved_url = links[0]
                            break
                    except Exception:
                        if page.is_closed():
                            break

                await browser.close()

                if resolved_url:
                    print(f"[HUMAN-IN-THE-LOOP] Verification complete! Captured URL: {resolved_url}")
                    res = await self.resolve_candidate(url=resolved_url, title=title, source=source)
                    if res.evidence is not None:
                        res.evidence.append("human_in_the_loop_resolved")
                    return res
                else:
                    return ResolutionResult(
                        status=ResolutionStatus.FAILED,
                        blocked_reason="interactive_timeout_or_unresolved",
                        retryable=True,
                        evidence=["hitl_timeout"],
                    )
        except Exception as e:
            logger.error("[HITL] Interactive resolution error: %s", e)
            return ResolutionResult(
                status=ResolutionStatus.FAILED,
                blocked_reason=f"hitl_error:{str(e)[:100]}",
                retryable=True,
                evidence=[f"hitl_exception:{type(e).__name__}"],
            )

    # -- internals ---------------------------------------------------------

    async def _expand(self, url: str, graph: CandidateGraph, *, title, source, start: float, depth: int = 0):
        if depth > self.max_depth or len(graph.nodes) >= self.max_candidates:
            return ResolutionStatus.LIMIT_REACHED, graph.nodes
        if time.time() - start > self.max_runtime:
            return ResolutionStatus.LIMIT_REACHED, graph.nodes

        cls = classify_url(url)
        host = self._host(url)

        # Human-verification marker on the URL itself.
        hv = detect_human_verification(None, url)
        if hv.detected:
            graph.add(
                url, CandidateNodeType.HUMAN_VERIFICATION, host,
                depth=depth, confidence=0.9, evidence=hv.evidence, source=source or "",
            )
            return ResolutionStatus.HUMAN_VERIFICATION_REQUIRED, graph.nodes

        # Advertisement hosts are recorded but never expanded.
        if cls.url_type == "ADVERTISEMENT":
            graph.add(url, CandidateNodeType.ADVERTISEMENT, host, depth=depth, confidence=0.95, evidence=["ad_domain"], source=source or "")
            return ResolutionStatus.INTERMEDIATE, graph.nodes

        # Dispatch to a dedicated host resolver if one handles this URL.
        host_resolver = _get_host_resolver(url)
        if host_resolver is not None:
            sub = await host_resolver.resolve(
                url,
                type("_Ctx", (), {"title": title, "episode": None, "source": source, "use_browser": False})(),
            )
            self._absorb(sub, graph, parent_url=url, depth=depth, source=source)
            return sub.status, graph.nodes

        # Otherwise treat as a generic URL: validate it directly.
        from movie_agent.media_hosts._http import validate_url_as_media
        is_media, vr, final_url, err = await validate_url_as_media(url, timeout=SINGLE_RESOLVER_TIMEOUT)
        if err == "HUMAN_VERIFICATION":
            graph.add(url, CandidateNodeType.HUMAN_VERIFICATION, host, depth=depth, confidence=0.9, evidence=["human_verification"], source=source or "")
            return ResolutionStatus.HUMAN_VERIFICATION_REQUIRED, graph.nodes
        if is_media and vr is not None:
            media = ResolvedMedia(
                original_url=url, final_url=final_url,
                content_type=vr.content_type, content_length=vr.content_length,
                extension=vr.extension, is_media=True, confidence=vr.confidence, validation=vr,
            )
            graph.add(
                final_url, CandidateNodeType.DIRECT_MEDIA, host,
                depth=depth, confidence=vr.confidence, evidence=["magic_validation"], source=source or "",
                resolved_media=media,
            )
            return ResolutionStatus.RESOLVED, graph.nodes
        # Not direct media: record intermediate node; do not expand further unless
        # a host resolver (above) knows how to continue.
        node_type = (
            CandidateNodeType.INTERMEDIATE
            if cls.url_type in ("INTERMEDIATE", "FILE_HOST", "UNKNOWN", "DETAIL", "EPISODE")
            else CandidateNodeType.UNKNOWN
        )
        graph.add(url, node_type, host, depth=depth, confidence=0.3, evidence=["not_direct_media"], source=source or "")
        return ResolutionStatus.INTERMEDIATE, graph.nodes

    def _absorb(self, sub: ResolutionResult, graph: CandidateGraph, *, parent_url, depth, source):
        for n in sub.nodes:
            graph.add(
                n.url, n.classification, n.host,
                parent_url=parent_url, depth=depth + 1,
                confidence=n.confidence, evidence=n.evidence, source=source or "",
                resolved_media=n.resolved_media,
            )

    @staticmethod
    def _host(url: str) -> str:
        from urllib.parse import urlparse
        return (urlparse(url).hostname or "").lower()

    @staticmethod
    def _to_candidate(node: CandidateNode) -> DownloadCandidate:
        m = node.resolved_media
        return DownloadCandidate(
            url=node.url,
            source_url=node.url,
            host=node.host,
            title=node.url.split("/")[-1] or node.host,
            confidence=node.confidence,
            content_type=m.content_type if m else None,
            content_length=m.content_length if m else None,
            extension=m.extension if m else None,
            is_direct_media=node.classification == CandidateNodeType.DIRECT_MEDIA,
        )
