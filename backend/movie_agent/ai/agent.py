"""Agent state machine and orchestrator (Sections 30-34)."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from enum import Enum

class AgentState(str, Enum):
    IDLE="IDLE"; SELECT_GENRE="SELECT_GENRE"; DISCOVER_SOURCES="DISCOVER_SOURCES"; SEARCH="SEARCH"; SELECT_CONTENT="SELECT_CONTENT"; IDENTITY_CHECK="IDENTITY_CHECK"; GENRE_CHECK="GENRE_CHECK"; RESOLVE_EPISODES="RESOLVE_EPISODES"; RESOLVE_DOWNLOADS="RESOLVE_DOWNLOADS"; VALIDATE_MEDIA="VALIDATE_MEDIA"; DOWNLOAD="DOWNLOAD"; VERIFY_FILE="VERIFY_FILE"; COMPLETE="COMPLETE"; FAILED="FAILED"; RETRY="RETRY"

from movie_agent.types import PipelineResult, StageResult, ResultStatusEnum

def decide_next_action(result: PipelineResult) -> dict:
    """Agent understands PARTIAL vs FAIL per §8-10. Returns {action, reason}."""
    if result.status == ResultStatusEnum.PASS:
        return {"action": "COMPLETE", "reason": "all stages verified"}
    if result.status == ResultStatusEnum.PARTIAL:
        # Autonomous fallback policy: if verification or unreliable filter is encountered,
        # autonomously fallback to the next available candidate or source rather than halting.
        if result.reason in ("HUMAN_VERIFICATION_REQUIRED", "MANUAL_VERIFICATION_REQUIRED", "GENRE_FILTER_UNRELIABLE"):
            # For genre unreliable, fallback to next source if available
            if result.reason == "GENRE_FILTER_UNRELIABLE" and result.fallback_available:
                return {"action": "FALLBACK_SOURCE", "reason": result.reason, "retryable": False, "fallback": True}
            return {"action": "REPORT_PARTIAL", "reason": result.reason, "retryable": False, "fallback": result.fallback_available}
        if result.fallback_available and result.blocked_stage in ("SOURCE_HEALTH","CATALOG","MEDIA_RESOLUTION","GENRE_CHECK","IDENTITY_CHECK"):
            return {"action": "FALLBACK_SOURCE", "reason": result.reason, "retryable": result.retryable}
        if result.retryable:
            return {"action": "RETRY", "reason": result.reason}
        return {"action": "REPORT_PARTIAL", "reason": result.reason, "retryable": False}
    if result.status == ResultStatusEnum.NOT_TESTABLE:
        return {"action": "REPORT_NOT_TESTABLE", "reason": result.reason, "retryable": False}
    return {"action": "FAIL", "reason": result.reason, "retryable": result.retryable}

@dataclass
class AgentContext:
    query: str
    genre: str | None = None
    site: str | None = None
    selected_url: str | None = None
    failed_sources: list[str] = field(default_factory=list)
    tool_calls: int = 0
    max_tool_calls: int = 12
    start_time: float = field(default_factory=time.time)
    max_runtime: int = 300

    def should_continue(self) -> bool:
        if self.tool_calls >= self.max_tool_calls: return False
        if time.time() - self.start_time > self.max_runtime: return False
        return True

# Simple deterministic fallback workflow without LLM (Section 54)
async def deterministic_workflow(site: str, query: str, folder: str) -> str:
    from movie_agent.ai.tools import search_catalog, download_media
    res = await search_catalog(site, query)
    if not res["success"] or not res["items"]:
        return f"No results for '{query}' on site {site}"
    first = res["items"][0]
    # Try to download first item's URL directly (will be validated)
    dl = await download_media(first["url"], folder)
    if dl["success"]:
        return f"Downloaded {first['title']} to {dl['file']}"
    return f"Failed: {dl.get('error')}"
