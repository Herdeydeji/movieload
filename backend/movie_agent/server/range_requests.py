"""Byte-range parsing and response planning for the zero-retention media relay.

The device broker never stores media, so a partial response is produced by

1. asking the upstream for the requested range (cheap when it honours Range), and
2. slicing the streamed bytes to the exact offsets when it does not.

No whole-file buffering is involved: :func:`DeviceDownloadBroker.iter_upstream`
drops bytes before ``start`` and stops after ``length``.

All parsing here is pure and total -- it never raises on hostile input. That is
what keeps an "extremely large Range" request away from the upstream host.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Anything longer cannot be a sensible byte offset and would only burn CPU /
# upstream bandwidth. Refuse it before we open a network connection.
MAX_RANGE_DIGITS = 18

_RANGE_UNIT = re.compile(r"(?i)^bytes\s*=\s*(.+)$")
_CLOSED = re.compile(r"^(\d+)-(\d+)$")
_OPEN = re.compile(r"^(\d+)-$")
_SUFFIX = re.compile(r"^-(\d+)$")
_CONTENT_RANGE = re.compile(r"(?i)^bytes\s+(\d+)-(\d+)/(\d+|\*)$")
_TOO_LARGE = re.compile(r"\d{%d,}" % (MAX_RANGE_DIGITS + 1))


@dataclass(frozen=True)
class RangeSpec:
    mode: str  # "closed" | "open" | "suffix"
    start: Optional[int] = None
    end: Optional[int] = None
    suffix: Optional[int] = None


@dataclass(frozen=True)
class RangePlan:
    """What the relay should do about one Range request header."""

    status: str  # none | ready | upstream | invalid | unsatisfiable
    spec: Optional[RangeSpec] = None
    start: Optional[int] = None
    end: Optional[int] = None
    length: Optional[int] = None
    total: Optional[int] = None
    content_range: Optional[str] = None  # synthesised 416 value when refused
    upstream_range: Optional[str] = None  # Range value to forward, if any
    reason: str = ""

    @property
    def is_partial(self) -> bool:
        return self.status in ("ready", "upstream")


@dataclass(frozen=True)
class FinalizedRange:
    """Exact offsets to relay after the upstream response is known."""

    content_range: str
    content_length: int
    skip: int
    limit: Optional[int]
    total: Optional[int]


class RangeConflict(Exception):
    """The upstream cannot satisfy the planned range without guessing bytes."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def parse_range_header(value: Optional[str]) -> tuple[Optional[RangeSpec], str]:
    """Parse a single ``Range`` header. Returns ``(spec, "ok"|"none"|reason)``."""
    if value is None or not str(value).strip():
        return None, "none"
    raw = str(value).strip()
    if _TOO_LARGE.search(raw):
        return None, "range_too_large"
    match = _RANGE_UNIT.fullmatch(raw)
    if not match:
        return None, "unsupported_unit"
    spec_text = match.group(1).strip()
    if "," in spec_text:
        return None, "multi_range_unsupported"

    closed = _CLOSED.fullmatch(spec_text)
    if closed:
        start, end = int(closed.group(1)), int(closed.group(2))
        if start > end:
            return None, "inverted_range"
        return RangeSpec("closed", start=start, end=end), "ok"

    opened = _OPEN.fullmatch(spec_text)
    if opened:
        return RangeSpec("open", start=int(opened.group(1))), "ok"

    suffix = _SUFFIX.fullmatch(spec_text)
    if suffix:
        count = int(suffix.group(1))
        if count <= 0:
            return None, "zero_suffix"
        return RangeSpec("suffix", suffix=count), "ok"

    return None, "malformed"


def plan_range(value: Optional[str], total: Optional[int]) -> RangePlan:
    """Validate a Range header and build a plan *before* any network work.

    ``total`` is the size recorded on the ticket. When it is known we can serve
    every valid range ourselves by slicing the stream, so we never depend on
    the upstream supporting random access. When it is unknown we must rely on
    an upstream 206 response and refuse anything we cannot verify.
    """
    known_total: Optional[int] = None
    if total is not None:
        try:
            known_total = max(0, int(total))
        except (TypeError, ValueError):
            known_total = None

    spec, reason = parse_range_header(value)
    if reason == "none":
        return RangePlan("none", total=known_total)
    if reason != "ok":
        return RangePlan(
            "invalid",
            total=known_total,
            reason=reason,
            content_range=f"bytes */{known_total}" if known_total is not None else None,
        )

    assert spec is not None
    if known_total is not None and known_total == 0:
        return RangePlan(
            "unsatisfiable",
            spec=spec,
            total=0,
            reason="empty_media",
            content_range="bytes */0",
        )

    if spec.mode == "closed":
        assert spec.start is not None and spec.end is not None
        if known_total is not None:
            if spec.start >= known_total:
                return RangePlan(
                    "unsatisfiable",
                    spec=spec,
                    total=known_total,
                    reason="start_beyond_eof",
                    content_range=f"bytes */{known_total}",
                )
            end = min(spec.end, known_total - 1)
            length = end - spec.start + 1
            return RangePlan(
                "ready",
                spec=spec,
                start=spec.start,
                end=end,
                length=length,
                total=known_total,
                content_range=f"bytes {spec.start}-{end}/{known_total}",
                upstream_range=f"bytes={spec.start}-{end}",
            )
        length = spec.end - spec.start + 1
        return RangePlan(
            "upstream",
            spec=spec,
            start=spec.start,
            end=spec.end,
            length=length,
            upstream_range=f"bytes={spec.start}-{spec.end}",
        )

    if spec.mode == "open":
        assert spec.start is not None
        if known_total is not None:
            if spec.start >= known_total:
                return RangePlan(
                    "unsatisfiable",
                    spec=spec,
                    total=known_total,
                    reason="start_beyond_eof",
                    content_range=f"bytes */{known_total}",
                )
            end = known_total - 1
            return RangePlan(
                "ready",
                spec=spec,
                start=spec.start,
                end=end,
                length=known_total - spec.start,
                total=known_total,
                content_range=f"bytes {spec.start}-{end}/{known_total}",
                upstream_range=f"bytes={spec.start}-{end}",
            )
        return RangePlan(
            "upstream",
            spec=spec,
            start=spec.start,
            upstream_range=f"bytes={spec.start}-",
        )

    # suffix range: -N means the last N bytes.
    assert spec.suffix is not None
    if known_total is not None:
        start = max(0, known_total - spec.suffix)
        end = known_total - 1
        return RangePlan(
            "ready",
            spec=spec,
            start=start,
            end=end,
            length=end - start + 1,
            total=known_total,
            content_range=f"bytes {start}-{end}/{known_total}",
            upstream_range=f"bytes={start}-{end}",
        )
    return RangePlan(
        "upstream",
        spec=spec,
        suffix=spec.suffix,
        upstream_range=f"bytes=-{spec.suffix}",
    )


def parse_content_range(value: Optional[str]) -> Optional[tuple[int, int, Optional[int]]]:
    """Parse an upstream ``Content-Range`` into ``(start, end, total)``."""
    if not value:
        return None
    match = _CONTENT_RANGE.fullmatch(str(value).strip())
    if not match:
        return None
    start, end = int(match.group(1)), int(match.group(2))
    if start > end:
        return None
    total_raw = match.group(3)
    total = None if total_raw == "*" else int(total_raw)
    if total is not None and end >= total:
        return None
    return start, end, total


def finalize_partial(
    plan: RangePlan,
    upstream_status: int,
    upstream_content_range: Optional[str],
    upstream_content_length: Optional[str] = None,
) -> FinalizedRange:
    """Decide the exact byte window to relay from an upstream response.

    Raises :class:`RangeConflict` when the response cannot be trusted; the
    caller must then refuse the request rather than invent byte offsets.
    """
    if not plan.is_partial or plan.spec is None:
        raise RangeConflict("not_a_partial_plan")

    upstream = parse_content_range(upstream_content_range)

    if plan.status == "upstream":
        # Total is unknown on the ticket: only a verifiable upstream 206 can
        # define where these bytes begin.
        if upstream_status != 206 or upstream is None:
            raise RangeConflict("UPSTREAM_RANGE_UNSUPPORTED")
        ustart, uend, utotal = upstream
        if plan.spec.mode == "closed":
            if ustart != plan.start or uend > (plan.end or uend):
                raise RangeConflict("UPSTREAM_RANGE_MISMATCH")
        elif plan.spec.mode == "open":
            if ustart != plan.start:
                raise RangeConflict("UPSTREAM_RANGE_MISMATCH")
        else:
            if utotal is None or uend - ustart + 1 > (plan.suffix or 0):
                raise RangeConflict("UPSTREAM_RANGE_MISMATCH")
        length = uend - ustart + 1
        return FinalizedRange(
            content_range=upstream_content_range or f"bytes {ustart}-{uend}/{utotal or '*'}",
            content_length=length,
            skip=0,
            limit=length,
            total=utotal,
        )

    # Total is known: we can always produce exact bytes locally, so an upstream
    # that ignored Range is fine -- we simply skip to ``start`` in the stream.
    assert plan.start is not None and plan.end is not None and plan.length is not None
    skip = 0
    if upstream_status == 206:
        if upstream is None or upstream[0] != plan.start:
            raise RangeConflict("UPSTREAM_RANGE_MISMATCH")
        skip = 0
    elif upstream_status == 200:
        skip = plan.start
    else:
        raise RangeConflict("UPSTREAM_RANGE_UNSUPPORTED")

    return FinalizedRange(
        content_range=plan.content_range or f"bytes {plan.start}-{plan.end}/{plan.total}",
        content_length=plan.length,
        skip=skip,
        limit=plan.length,
        total=plan.total,
    )


def partial_headers(
    finalized: FinalizedRange,
    content_type: str,
    disposition: str,
) -> dict[str, str]:
    """Build honest headers for a 206 response."""
    return {
        "Content-Range": finalized.content_range,
        "Content-Length": str(finalized.content_length),
        "Accept-Ranges": "bytes",
        "Content-Disposition": disposition,
        "Content-Type": content_type,
        # Media is already compressed; GZipMiddleware must not re-encode a
        # partial response or it would invalidate Content-Range/Length.
        "Content-Encoding": "identity",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
