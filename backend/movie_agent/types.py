"""Shared type definitions for Movie Agent — first-class contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TypedDict, Literal, Any


# ---------------------------------------------------------------------------
# Legacy catalog types (kept for backward compat with scrapers)
# ---------------------------------------------------------------------------

class CatalogItem(TypedDict):
    title: str
    url: str
    year: str
    episodes: str


class SiteConfig(TypedDict, total=False):
    name: str
    genre: str
    primary: str
    fallbacks: list[str]
    catalog_path: str
    search_path: str
    scraper: str


# ---------------------------------------------------------------------------
# Source health
# ---------------------------------------------------------------------------

SourceHealthStatus = Literal[
    "AVAILABLE",
    "AVAILABLE_WITH_REDIRECT",
    "PARTIAL",
    "BLOCKED",
    "TIMEOUT",
    "DNS_FAILURE",
    "SERVER_ERROR",
    "INVALID_CONTENT",
    "UNKNOWN",
]

@dataclass
class SourceHealth:
    status: SourceHealthStatus
    redirect_chain: list[str] = field(default_factory=list)
    response_time: float | None = None
    content_type: str | None = None
    content_length: int | None = None
    html_length: int | None = None
    site_markers: dict[str, bool] = field(default_factory=dict)


@dataclass
class SourceCapability:
    search: bool = True
    catalog: bool = True
    detail_page: bool = True
    series: bool = True
    episodes: bool = True
    quality_selection: bool = False
    download_page: bool = False
    direct_media: bool = False
    requires_browser: bool = True
    catalog_scope: CatalogScopeValue = "UNKNOWN"
    genre_metadata_quality: GenreMetadataQualityValue = "UNKNOWN"


# ---------------------------------------------------------------------------
# Series / Episode
# ---------------------------------------------------------------------------

@dataclass
class Episode:
    series_title: str
    season: int
    episode: int
    title: str
    url: str
    episode_number: str | None = None


@dataclass
class Series:
    title: str
    url: str
    year: str | None = None
    episodes: list[Episode] = field(default_factory=list)


# ---------------------------------------------------------------------------
# URL classification
# ---------------------------------------------------------------------------

URLTypeValue = Literal[
    "UNKNOWN",
    "CATALOG",
    "DETAIL",
    "EPISODE",
    "DOWNLOAD_PAGE",
    "FILE_HOST",
    "DIRECT_MEDIA",
    "ADVERTISEMENT",
    "TRACKER",
]

@dataclass
class URLClassification:
    url_type: URLTypeValue
    confidence: float
    reason: str | None = None


class URLType(TypedDict):
    type: URLTypeValue
    confidence: float


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    is_media: bool
    confidence: float
    content_type: str | None = None
    content_length: int | None = None
    extension: str | None = None
    magic_bytes: bytes | None = None
    reasons: list[str] = field(default_factory=list)
    rejection_reason: str | None = None


# ---------------------------------------------------------------------------
# Download candidate
# ---------------------------------------------------------------------------

@dataclass
class DownloadCandidate:
    url: str
    source_url: str
    host: str
    title: str | None = None
    episode: str | None = None
    quality: str | None = None
    extension: str | None = None
    content_type: str | None = None
    content_length: int | None = None
    content_range: str | None = None
    magic_bytes: bytes | None = None
    redirect_chain: list[str] = field(default_factory=list)
    confidence: float = 0.5
    requires_resolution: bool = True
    is_direct_media: bool = False


@dataclass
class ResolvedMedia:
    original_url: str
    final_url: str
    content_type: str | None = None
    content_length: int | None = None
    extension: str | None = None
    is_media: bool = False
    confidence: float = 0.0
    validation: ValidationResult | None = None
    download_path: str | None = None


@dataclass
class DownloadJob:
    media: ResolvedMedia
    destination: str
    folder_name: str


@dataclass
class DownloadResult:
    success: bool
    destination: str
    file_path: str | None = None
    file_size: int = 0
    file_valid: bool = False
    validated_size: int | None = None
    validated_content_type: str | None = None
    validated_extension: str | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Agent errors
# ---------------------------------------------------------------------------

AgentErrorType = Literal[
    "SOURCE_HEALTH",
    "CATALOG_EMPTY",
    "SEARCH_FAILED",
    "DETAIL_PAGE_INVALID",
    "EPISODE_PARSE",
    "DOWNLOAD_CANDIDATE_SCORE",
    "MEDIA_VALIDATION",
    "DOWNLOAD_FAILED",
    "FILE_VALIDATION",
    "NETWORK_ERROR",
    "PARSER_ERROR",
    "AI_UNAVAILABLE",
]

@dataclass
class AgentError:
    error_type: AgentErrorType
    message: str
    stage: str
    retryable: bool
    source: str | None = None
    details: dict[str, Any] | None = None


@dataclass
class SourceAdapterError:
    code: str
    message: str
    retryable: bool


@dataclass
class CandidateScoring:
    positive: list[str] = field(default_factory=list)
    negative: list[str] = field(default_factory=list)
    score: float = 0.0
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pipeline result status (formalized PASS/PARTIAL/NOT_TESTABLE/FAIL)
# ---------------------------------------------------------------------------

ResultStatus = Literal["PASS", "PARTIAL", "NOT_TESTABLE", "FAIL"]


class ResultStatusEnum(str, Enum):
    PASS = "PASS"
    PARTIAL = "PARTIAL"
    NOT_TESTABLE = "NOT_TESTABLE"
    FAIL = "FAIL"


@dataclass
class StageResult:
    stage: str
    status: ResultStatus
    reason: str | None = None
    retryable: bool = False
    fallback_available: bool = False
    details: dict[str, Any] | None = None


@dataclass
class PipelineResult:
    status: ResultStatus
    source: str | None = None
    reason: str | None = None
    retryable: bool = False
    completed_stages: list[str] = field(default_factory=list)
    blocked_stage: str | None = None
    fallback_available: bool = False
    candidate_count: int = 0
    successful_stage_count: int = 0
    stage_results: list[StageResult] = field(default_factory=list)
    error: str | None = None

    def to_compact_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "source": self.source,
            "reason": self.reason,
            "retryable": self.retryable,
            "completed_stages": self.completed_stages,
            "blocked_stage": self.blocked_stage,
            "fallback_available": self.fallback_available,
            "candidate_count": self.candidate_count,
            "successful_stage_count": self.successful_stage_count,
        }


# ---------------------------------------------------------------------------
# Content Identity & Genre Integrity (Phase 4)
# ---------------------------------------------------------------------------

ContentTypeValue = Literal["MOVIE", "SERIES", "ANIME", "EPISODE", "UNKNOWN"]
GenreMatchValue = Literal["MATCH", "MISMATCH", "UNKNOWN"]
CatalogScopeValue = Literal["GENRE_SPECIFIC", "MIXED", "UNKNOWN"]
GenreMetadataQualityValue = Literal["STRONG", "INSUFFICIENT", "UNKNOWN"]


@dataclass
class ContentIdentity:
    title: str
    normalized_title: str
    year: str | None = None
    content_type: ContentTypeValue = "UNKNOWN"
    genres: list[str] = field(default_factory=list)
    language: list[str] = field(default_factory=list)
    country: list[str] = field(default_factory=list)
    source: str | None = None
    source_url: str | None = None
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)


@dataclass
class GenreValidationResult:
    match: GenreMatchValue
    confidence: float
    requested_genre: str
    evidence: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ContentTypeValidationResult:
    content_type: ContentTypeValue
    confidence: float
    evidence: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Request Intent Contract (Phase 5)
# ---------------------------------------------------------------------------

@dataclass
class UserRequest:
    raw_request: str
    title: str
    normalized_title: str
    content_type: ContentTypeValue = "UNKNOWN"
    genre: str | None = None
    season: int | None = None
    episode: int | None = None
    episode_range: tuple[int, int] | None = None
    year: str | None = None
    quality: str | None = None
    language: str | None = None
    destination: str | None = None


# ---------------------------------------------------------------------------
# Failure Taxonomy (Phase 5)
# ---------------------------------------------------------------------------

FailureType = Literal[
    "DNS_FAILURE",
    "TIMEOUT",
    "SERVER_ERROR",
    "BLOCKED",
    "SOURCE_UNAVAILABLE",
    "CATALOG_EMPTY",
    "CONTENT_NOT_FOUND",
    "IDENTITY_MISMATCH",
    "GENRE_MISMATCH",
    "GENRE_FILTER_UNRELIABLE",
    "HUMAN_VERIFICATION_REQUIRED",
    "INVALID_URL",
    "ADVERTISEMENT",
    "INVALID_MEDIA",
    "HTML_RESPONSE",
    "MEDIA_TRUNCATED",
    "DOWNLOAD_FAILED",
    "FILE_VALIDATION_FAILED",
    "TOOL_ERROR",
    "AGENT_TIMEOUT",
]


@dataclass
class FailureInfo:
    failure_type: FailureType
    retryable: bool
    fallback_possible: bool
    user_action_required: bool
    reason: str | None = None


# ---------------------------------------------------------------------------
# Candidate Management (Phase 5)
# ---------------------------------------------------------------------------

@dataclass
class ManagedCandidate:
    url: str
    normalized_url: str
    source: str | None = None
    host: str | None = None
    candidate_type: str | None = None
    confidence: float = 0.0
    validation_status: str | None = None
    failure_reason: str | None = None
    attempt_count: int = 0


# ---------------------------------------------------------------------------
# Observability Trace (Phase 5)
# ---------------------------------------------------------------------------

@dataclass
class ExecutionTrace:
    run_id: str
    request: str | None = None
    intent: dict[str, Any] | None = None
    source: str | None = None
    search_count: int = 0
    identity_match: str | None = None
    episodes_found: int = 0
    candidates_resolved: int = 0
    validations_attempted: int = 0
    validations_valid: int = 0
    downloads_attempted: int = 0
    files_validated: int = 0
    result: str | None = None
    stages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "request": self.request,
            "intent": self.intent,
            "source": self.source,
            "search": self.search_count,
            "identity": self.identity_match,
            "episodes": self.episodes_found,
            "candidates": self.candidates_resolved,
            "validations": f"{self.validations_valid}/{self.validations_attempted}",
            "downloads": self.downloads_attempted,
            "files": self.files_validated,
            "result": self.result,
            "stages": self.stages,
        }
