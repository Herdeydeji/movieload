"""Zero-retention device download broker.

The browser owns the file. This module only:

* resolves a source page to a validated direct media URL,
* issues a short-lived opaque ticket for that URL,
* relays the bytes to the browser on demand (never touching disk),
* can stream several tickets as a ZIP archive for mobile users.

Nothing in this module opens a local file for writing. Media bytes live in
memory only for as long as a chunk takes to travel from upstream to client.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import socket
import struct
import time
import uuid
import zlib
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, Iterable, List, Optional
from urllib.parse import urlparse

import httpx

from movie_agent.config import (
    DEVICE_ALLOW_PRIVATE_HOSTS,
    DEVICE_MAX_ACTIVE_STREAMS,
    DEVICE_TICKET_TTL,
)
from movie_agent.downloaders.media_validator import validate_bytes
from movie_agent.network.url_classifier import classify_url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
CHUNK_SIZE = 256 * 1024
BAD_SCHEMES = {"javascript", "data", "file", "about", "ftp", "blob"}


class DeviceDownloadError(Exception):
    """Typed broker failure that routes can convert into an honest response."""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Naming helpers
# ---------------------------------------------------------------------------

_ILLEGAL_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_QUALITY_NOISE = re.compile(
    r"\b(1080p|720p|480p|360p|2160p|4k|web[- ]?dl|webrip|bluray|brrip|hdrip|"
    r"x264|x265|hevc|aac|ddp?5\.1|hindi|dual audio|esub|subbed|dubbed)\b",
    re.IGNORECASE,
)
_SITE_SUFFIX = re.compile(r"\s*\|\s*download.*$", re.IGNORECASE)
_SERIES_SUFFIX = re.compile(
    r"[\s\-–]*\b(?:s\d{1,2}|season\s*\d+)\b[\s\-–]*"
    r"(?:\((?:complete|ongoing|finished)\))?[\s\-–]*$",
    re.IGNORECASE,
)


def sanitize_filename(value: str, max_length: int = 120) -> str:
    """Return a filesystem-safe name that keeps the title readable."""
    text = _ILLEGAL_FILENAME.sub(" ", value or "")
    text = re.sub(r"\s+", " ", text).strip(" .")
    if len(text) > max_length:
        text = text[:max_length].rstrip(" .")
    return text or "MovieLoad download"


def clean_device_title(title: str) -> str:
    """Strip site boilerplate and quality tags from a title used as a file name."""
    text = _SITE_SUFFIX.sub("", title or "")
    text = _QUALITY_NOISE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" -_.")
    return text or "MovieLoad download"


def normalize_variant(value: str) -> str:
    """Reduce a quality label to a short, filename-safe tag (e.g. ``1080P``)."""
    tag = re.sub(r"[^A-Za-z0-9]+", "", value or "")[:10].upper()
    return tag


def build_device_filename(
    *,
    title: str,
    year: Optional[str],
    is_series: bool,
    episode_num: int,
    extension: str,
    variant: str = "",
) -> str:
    """Build an ordered, readable file name (no path separators)."""
    clean = clean_device_title(title)
    ext = extension if extension.startswith(".") else f".{extension}"
    ext = ext.lower()
    if ext not in {".mp4", ".mkv", ".webm", ".avi", ".mov"}:
        ext = ".mp4"
    year_txt = (year or "").strip()
    tag = normalize_variant(variant)
    suffix = f" [{tag}]" if tag else ""
    if is_series:
        clean = _SERIES_SUFFIX.sub("", clean).strip(" -_.") or clean
        name = f"{clean} - S01E{max(1, int(episode_num)):02d}{suffix}{ext}"
    else:
        has_year = bool(year_txt and year_txt in clean)
        name = f"{clean}{'' if has_year or not year_txt else f' ({year_txt})'}{suffix}{ext}"
    return sanitize_filename(name)


# ---------------------------------------------------------------------------
# Tickets
# ---------------------------------------------------------------------------


@dataclass
class DeviceTicket:
    ticket_id: str
    url: str
    referer: str
    filename: str
    content_type: str
    size: Optional[int]
    kind: str  # "media" | "hls"
    episode_num: int
    title: str
    is_series: bool
    # Some hosts embed a PNG banner as an extra video track. Such files freeze
    # on a still image in several players, so they are stream-copy remuxed.
    normalize: bool = False
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)

    def public(self) -> Dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "stream_url": f"/api/device/stream/{self.ticket_id}",
            "filename": self.filename,
            "content_type": self.content_type,
            "size": self.size,
            "kind": self.kind,
            "episode_num": self.episode_num,
            "expires_in": DEVICE_TICKET_TTL,
        }


class DeviceDownloadBroker:
    """In-memory ticket registry plus guarded streaming primitives."""

    def __init__(self) -> None:
        self._tickets: Dict[str, DeviceTicket] = {}
        self._lock = asyncio.Lock()
        self._active_streams = 0
        self._client: Optional[httpx.AsyncClient] = None
        self._client_lock = asyncio.Lock()

    # -- shared HTTP client (construction is expensive on this machine) -----

    async def client(self) -> httpx.AsyncClient:
        if self._client is not None and not self._client.is_closed:
            return self._client
        async with self._client_lock:
            if self._client is None or self._client.is_closed:
                # TLS verification is ON by default. An operator may only opt
                # out explicitly and deliberately via the environment.
                self._client = await asyncio.to_thread(
                    httpx.AsyncClient,
                    verify=os.getenv("MOVIELOAD_INSECURE_TLS", "0") != "1",
                    follow_redirects=True,
                    timeout=httpx.Timeout(30.0, connect=10.0, read=120.0),
                    limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
                )
        return self._client

    # -- ticket lifecycle ---------------------------------------------------

    async def _purge_expired(self) -> None:
        now = time.time()
        stale = [
            tid
            for tid, ticket in self._tickets.items()
            if now - ticket.last_used_at > DEVICE_TICKET_TTL
        ]
        for tid in stale:
            self._tickets.pop(tid, None)

    async def issue(self, ticket: DeviceTicket) -> DeviceTicket:
        async with self._lock:
            await self._purge_expired()
            self._tickets[ticket.ticket_id] = ticket
        return ticket

    async def get(self, ticket_id: str) -> DeviceTicket:
        async with self._lock:
            await self._purge_expired()
            ticket = self._tickets.get(ticket_id)
            if not ticket:
                raise DeviceDownloadError(
                    "TICKET_EXPIRED",
                    "This download link expired. Start the download again.",
                    status_code=410,
                )
            ticket.last_used_at = time.time()
            return ticket

    async def release(self, ticket_id: str) -> None:
        async with self._lock:
            self._tickets.pop(ticket_id, None)

    async def acquire_stream_slot(self) -> None:
        async with self._lock:
            if self._active_streams >= DEVICE_MAX_ACTIVE_STREAMS:
                raise DeviceDownloadError(
                    "TOO_MANY_STREAMS",
                    "Too many simultaneous downloads. Wait for one to finish.",
                    status_code=429,
                )
            self._active_streams += 1

    async def release_stream_slot(self) -> None:
        async with self._lock:
            self._active_streams = max(0, self._active_streams - 1)

    # -- media probing ------------------------------------------------------

    async def _assert_public_host(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme.lower() not in {"http", "https"}:
            raise DeviceDownloadError("BAD_SCHEME", "Only http/https media links are allowed.")
        if not parsed.hostname:
            raise DeviceDownloadError("BAD_URL", "The resolved media link has no host.")
        if DEVICE_ALLOW_PRIVATE_HOSTS:
            return

        host = parsed.hostname.lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            raise DeviceDownloadError("PRIVATE_HOST", "Refusing to relay a private host.")

        def _resolve() -> List[str]:
            try:
                infos = socket.getaddrinfo(host, None)
            except Exception:
                return []
            return [info[4][0] for info in infos]

        addresses = await asyncio.to_thread(_resolve)
        for addr in addresses:
            try:
                ip = ipaddress.ip_address(addr)
            except ValueError:
                continue
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                raise DeviceDownloadError(
                    "PRIVATE_HOST", "Refusing to relay a private network address."
                )

    @staticmethod
    def _total_from_headers(headers: httpx.Headers) -> Optional[int]:
        content_range = headers.get("content-range", "")
        match = re.search(r"/\s*(\d+)\s*$", content_range)
        if match:
            return int(match.group(1))
        length = headers.get("content-length")
        if length and length.isdigit():
            return int(length)
        return None

    async def _probe(
        self, url: str, referer: str
    ) -> tuple[str, Optional[int], str, str]:
        """Range-probe an upstream URL.

        Returns ``(kind, size, content_type, extension_hint)`` or raises.
        """
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": referer or url,
            "Accept": "*/*",
            "Range": "bytes=0-4095",
        }
        client = await self.client()
        try:
            async with client.stream(
                "GET", url, headers=headers, timeout=httpx.Timeout(20.0, read=20.0)
            ) as response:
                if response.status_code in (401, 403):
                    raise DeviceDownloadError(
                        "SOURCE_BLOCKED",
                        "The file host rejected the download request.",
                        status_code=502,
                    )
                if response.status_code >= 400:
                    raise DeviceDownloadError(
                        "SOURCE_UNAVAILABLE",
                        f"The file host returned HTTP {response.status_code}.",
                        status_code=502,
                    )
                content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                size = self._total_from_headers(response.headers)
                head = b""
                async for chunk in response.aiter_bytes(CHUNK_SIZE):
                    head += chunk
                    if len(head) >= 4096:
                        break

                if not head:
                    raise DeviceDownloadError(
                        "EMPTY_RESPONSE", "The file host returned no data."
                    )

                text_head = head[:2048].lstrip()
                is_hls = (
                    "mpegurl" in content_type
                    or url.lower().split("?")[0].endswith(".m3u8")
                    or text_head.startswith(b"#EXTM3U")
                )
                if is_hls:
                    if b"#EXTM3U" not in head[:4096]:
                        raise DeviceDownloadError(
                            "INVALID_HLS", "The HLS playlist could not be verified."
                        )
                    return "hls", size, "video/mp4", ".mp4"

                result = validate_bytes(head, content_type=content_type, content_length=size)
                if not result.is_media:
                    reason = result.rejection_reason or "not_media"
                    raise DeviceDownloadError(
                        "NOT_MEDIA",
                        f"The host did not return a video file ({reason}). "
                        "It may require human verification.",
                        status_code=502,
                    )
                extension = result.extension or ".mp4"
                return "media", size, content_type or "video/mp4", extension
        except httpx.HTTPError as exc:
            raise DeviceDownloadError(
                "SOURCE_UNREACHABLE",
                f"The file host could not be reached: {type(exc).__name__}.",
                status_code=502,
            ) from exc

    # -- preparation --------------------------------------------------------

    @staticmethod
    def _pick_page_url(episode: Dict[str, Any]) -> str:
        raw_href = str(episode.get("href") or episode.get("url") or "").strip()
        stream_url = str(episode.get("stream_url") or "").strip()
        if raw_href.startswith(("http://", "https://")):
            if not ("127.0.0.1" in raw_href or "localhost" in raw_href):
                return raw_href
            return stream_url or raw_href
        if raw_href:
            return raw_href
        return stream_url

    @staticmethod
    async def _resolve_media_url(page_url: str, episode_title: str) -> str:
        lower = page_url.lower()
        if lower.startswith(("/", "library://")):
            raise DeviceDownloadError(
                "NO_SOURCE_URL",
                "This episode has no external source link to download from.",
            )
        if lower.endswith((".mp4", ".mkv", ".webm", ".avi")) and not lower.endswith(".html"):
            return page_url

        resolved: Optional[str] = None
        if "ratedwap.com" in page_url:
            try:
                from movie import resolve_ratedwap_media

                media_url, gate_url = await resolve_ratedwap_media(page_url)
                if media_url:
                    resolved = media_url
                elif gate_url:
                    raise DeviceDownloadError(
                        "HUMAN_VERIFICATION_REQUIRED",
                        "This host requires interactive human verification before it will "
                        "release the file. Open the source page to complete it.",
                        status_code=409,
                    )
            except DeviceDownloadError:
                raise
            except Exception:
                resolved = None

        if not resolved:
            from movie_agent.server.task_runner import _resolve_single_landing_sync

            resolved = await asyncio.to_thread(
                _resolve_single_landing_sync, page_url, episode_title
            )
        if not resolved:
            raise DeviceDownloadError(
                "RESOLUTION_FAILED",
                "The media file could not be located on the host.",
                status_code=502,
            )
        return resolved

    async def prepare_episode(
        self,
        *,
        title: str,
        year: Optional[str],
        is_series: bool,
        episode: Dict[str, Any],
        episode_num: int,
        episode_title: str = "",
        variant: str = "",
    ) -> DeviceTicket:
        """Resolve, validate and ticket one episode. No bytes are stored."""
        page_url = self._pick_page_url(episode)
        if not page_url:
            raise DeviceDownloadError(
                "NO_SOURCE_URL", "This episode does not expose a source link."
            )

        resolved = await self._resolve_media_url(page_url, episode_title)

        parsed_resolved = urlparse(resolved)
        if parsed_resolved.scheme.lower() in BAD_SCHEMES:
            raise DeviceDownloadError("BAD_SCHEME", "Unsupported media link scheme.")

        try:
            classification = classify_url(resolved)
        except Exception:
            classification = None
        if classification is not None and str(getattr(classification, "url_type", "")).upper() == "ADVERTISEMENT":
            raise DeviceDownloadError("AD_URL", "The resolved link is an advertisement.")

        await self._assert_public_host(resolved)

        page_host = urlparse(page_url).netloc
        referer = f"{urlparse(page_url).scheme}://{page_host}/" if page_host else resolved

        kind, size, content_type, extension = await self._probe(resolved, referer)

        # Artwork tracks hidden in the container freeze some players on a still
        # image; mark these files for a stream-copy clean-up on delivery.
        streams = await _probe_streams(resolved, referer)
        needs_normalize = kind == "media" and _has_extra_video_track(streams)
        if needs_normalize:
            # The clean-up writes Matroska, so the name and type must match.
            extension = ".mkv"
            content_type = "video/x-matroska"

        filename = build_device_filename(
            title=title,
            year=year,
            is_series=is_series,
            episode_num=episode_num,
            extension=extension,
            variant=variant,
        )

        ticket = DeviceTicket(
            ticket_id=uuid.uuid4().hex + uuid.uuid4().hex[:8],
            url=resolved,
            referer=referer,
            filename=filename,
            content_type=content_type,
            size=size,
            kind=kind,
            episode_num=episode_num,
            title=title,
            is_series=is_series,
            normalize=needs_normalize,
        )
        return await self.issue(ticket)

    # -- streaming ----------------------------------------------------------

    async def open_upstream(
        self, ticket: DeviceTicket, range_header: Optional[str]
    ) -> httpx.Response:
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": ticket.referer or ticket.url,
            "Accept": "*/*",
        }
        if range_header:
            headers["Range"] = range_header
        client = await self.client()
        request = client.build_request(
            "GET",
            ticket.url,
            headers=headers,
            timeout=httpx.Timeout(30.0, connect=15.0, read=180.0),
        )
        return await client.send(request, stream=True)

    async def stream_media(
        self, ticket_id: str, range_header: Optional[str]
    ) -> tuple[httpx.Response, Dict[str, str], str]:
        """Open the upstream response and return ``(response, headers, kind)``."""
        ticket = await self.get(ticket_id)
        await self.acquire_stream_slot()
        try:
            upstream = await self.open_upstream(ticket, range_header)
        except httpx.HTTPError as exc:
            await self.release_stream_slot()
            raise DeviceDownloadError(
                "SOURCE_UNREACHABLE",
                f"The file host could not be reached: {type(exc).__name__}.",
                status_code=502,
            ) from exc
        except Exception:
            await self.release_stream_slot()
            raise

        content_type = (upstream.headers.get("content-type") or ticket.content_type).split(";")[0]
        if content_type.lower() in {"text/html", "application/json"}:
            await upstream.aclose()
            await self.release_stream_slot()
            raise DeviceDownloadError(
                "NOT_MEDIA",
                "The host returned an error page instead of the video file.",
                status_code=502,
            )

        filename = ticket.filename
        ascii_name = filename.encode("ascii", "ignore").decode() or "MovieLoad download"
        disposition = (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{_rfc5987(filename)}"
        )
        # Only advertise byte ranges when the ticket knows its total size: that
        # is what lets the relay verify and slice a partial response exactly.
        headers = {
            "Content-Disposition": disposition,
            "Accept-Ranges": "bytes" if ticket.size is not None else "none",
            # Keep byte offsets honest: no transparent gzip on media streams.
            "Content-Encoding": "identity",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        }
        if upstream.headers.get("content-length"):
            headers["Content-Length"] = upstream.headers["content-length"]
        if upstream.headers.get("content-range"):
            headers["Content-Range"] = upstream.headers["content-range"]

        return upstream, headers, ticket.kind

    @staticmethod
    def iter_upstream(
        upstream: httpx.Response,
        skip: int = 0,
        limit: Optional[int] = None,
    ) -> AsyncIterator[bytes]:
        """Relay a byte window of an upstream stream without buffering the file.

        ``skip`` bytes are read and discarded across chunk boundaries; at most
        ``limit`` bytes are yielded. This lets us serve an exact 206 even when
        the upstream ignored the Range header and returned the whole file.
        """
        async def _gen() -> AsyncIterator[bytes]:
            remaining_skip = max(0, int(skip or 0))
            remaining = None if limit is None else max(0, int(limit))
            try:
                async for chunk in upstream.aiter_bytes(CHUNK_SIZE):
                    if not chunk:
                        continue
                    if remaining_skip:
                        if len(chunk) <= remaining_skip:
                            remaining_skip -= len(chunk)
                            continue
                        chunk = chunk[remaining_skip:]
                        remaining_skip = 0
                    if remaining is not None:
                        if remaining <= 0:
                            break
                        if len(chunk) > remaining:
                            chunk = chunk[:remaining]
                        remaining -= len(chunk)
                    yield chunk
                    if remaining is not None and remaining <= 0:
                        break
            finally:
                await upstream.aclose()

        return _gen()

    @staticmethod
    def iter_hls(ticket: DeviceTicket) -> AsyncIterator[bytes]:
        async def _gen() -> AsyncIterator[bytes]:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise DeviceDownloadError(
                    "FFMPEG_MISSING",
                    "This stream is HLS and ffmpeg is not installed on the server.",
                    status_code=501,
                )
            args = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-headers",
                f"Referer: {ticket.referer}\r\nUser-Agent: {USER_AGENT}\r\n",
                "-i",
                ticket.url,
                "-c",
                "copy",
                "-movflags",
                "frag_keyframe+empty_moov",
                "-f",
                "mp4",
                "pipe:1",
            ]
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                assert proc.stdout is not None
                while True:
                    chunk = await proc.stdout.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    yield chunk
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                await proc.wait()

        return _gen()


def _rfc5987(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


# ---------------------------------------------------------------------------
# Playback compatibility
# ---------------------------------------------------------------------------

# Normalisation buffers the whole remux in memory (no server disk writes), so
# only one may run at a time.
_normalize_slots = asyncio.Semaphore(1)


def _ffprobe_headers(referer: str, url: str) -> str:
    return f"Referer: {referer or url}\r\nUser-Agent: {USER_AGENT}\r\n"


async def _probe_streams(source: str, referer: str) -> list[dict[str, Any]]:
    """List container streams with ffprobe; failures are non-fatal."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return []
    args = ["ffprobe", "-v", "error"]
    if source.startswith(("http://", "https://")):
        args += ["-headers", _ffprobe_headers(referer, source)]
    args += [
        "-show_entries",
        "stream=codec_type,codec_name:stream_tags=filename,mimetype",
        "-of",
        "json",
        source,
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=45)
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    try:
        payload = json.loads(out or b"{}")
        return payload.get("streams", [])
    except (ValueError, TypeError):
        return []


def _has_extra_video_track(streams: list[dict[str, Any]]) -> bool:
    """True when a file carries artwork or a second video track."""
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    if len(videos) > 1:
        return True
    for stream in videos:
        tags = stream.get("tags") or {}
        mimetype = str(tags.get("mimetype") or "").lower()
        filename = str(tags.get("filename") or "").lower()
        if mimetype.startswith("image/") or filename.endswith(
            (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        ):
            return True
    return False


async def normalized_media_bytes(ticket: DeviceTicket) -> bytes:
    """Stream-copy the file to one video track + audio, entirely in memory.

    Drops embedded artwork such as DramakeyBanner.png, which some players pick
    as the video stream and display as a frozen image for the whole runtime.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise DeviceDownloadError(
            "FFMPEG_MISSING",
            "This file needs compatibility clean-up but ffmpeg is not installed.",
            status_code=501,
        )

    async with _normalize_slots:
        args = [ffmpeg, "-hide_banner", "-loglevel", "error"]
        if ticket.url.startswith(("http://", "https://")):
            args += ["-headers", _ffprobe_headers(ticket.referer, ticket.url)]
        args += [
            "-i",
            ticket.url,
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-c",
            "copy",
            "-disposition:v:0",
            "default",
            "-f",
            "matroska",
            "pipe:1",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            cleaned, errors = await proc.communicate()
        except Exception as exc:
            raise DeviceDownloadError(
                "NORMALIZE_FAILED",
                f"The compatibility clean-up could not run: {type(exc).__name__}.",
                status_code=502,
            ) from exc
        if proc.returncode != 0 or not cleaned:
            detail = (errors or b"").decode("utf-8", "replace").strip().splitlines()
            raise DeviceDownloadError(
                "NORMALIZE_FAILED",
                detail[-1][:180] if detail else "The compatibility clean-up produced no data.",
                status_code=502,
            )

        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            verify = await asyncio.create_subprocess_exec(
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name",
                "-of",
                "json",
                "-i",
                "pipe:0",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await verify.communicate(cleaned)
            if verify.returncode != 0:
                raise DeviceDownloadError(
                    "NORMALIZE_INVALID",
                    "The cleaned file failed container validation.",
                    status_code=502,
                )
            try:
                streams = json.loads(out or b"{}").get("streams", [])
            except (ValueError, TypeError):
                streams = []
            if _has_extra_video_track(streams):
                raise DeviceDownloadError(
                    "NORMALIZE_INVALID",
                    "The cleaned file still contains extra artwork tracks.",
                    status_code=502,
                )
        return cleaned


broker = DeviceDownloadBroker()


# ---------------------------------------------------------------------------
# Streaming ZIP (ZIP64, no temp files)
# ---------------------------------------------------------------------------


class StreamingZipWriter:
    """Minimal ZIP64 writer for a sequence of upstream responses.

    Used by the mobile "complete series" download. Every entry is written with a
    data descriptor and ZIP64 sizes so archives larger than 4 GB stay readable.
    """

    LOCAL_SIG = b"PK\x03\x04"
    DATA_SIG = b"PK\x07\x08"
    CENTRAL_SIG = b"PK\x01\x02"
    EOCD64_SIG = b"PK\x06\x06"
    EOCD64_LOCATOR_SIG = b"PK\x06\x07"
    EOCD_SIG = b"PK\x05\x06"

    def __init__(self) -> None:
        self.entries: List[tuple[str, int, int, int]] = []
        self.offset = 0

    def _local_header(self, name_bytes: bytes) -> bytes:
        return (
            struct.pack(
                "<4sHHHHHIIIHH",
                self.LOCAL_SIG,
                45,
                0x808,
                0,
                0,
                0,
                0,
                0xFFFFFFFF,
                0xFFFFFFFF,
                len(name_bytes),
                20,
            )
            + name_bytes
            + struct.pack("<HHQQ", 0x0001, 16, 0, 0)
        )

    def begin(self, name: str) -> bytes:
        name_bytes = name.encode("utf-8")
        header = self._local_header(name_bytes)
        self._pending = (name, self.offset)
        self.offset += len(header)
        return header

    def end_entry(self, crc: int, size: int) -> bytes:
        name, start_offset = self._pending
        self.offset += size  # payload bytes already yielded to the client
        descriptor = struct.pack("<4sIQQ", self.DATA_SIG, crc & 0xFFFFFFFF, size, size)
        self.offset += len(descriptor)
        self.entries.append((name, crc & 0xFFFFFFFF, size, start_offset))
        return descriptor

    def finalize(self) -> bytes:
        central_start = self.offset
        out = bytearray()
        for name, crc, size, local_offset in self.entries:
            name_bytes = name.encode("utf-8")
            central = struct.pack(
                "<4sHHHHHHIIIHHHHHII",
                self.CENTRAL_SIG,
                45,
                45,
                0x808,
                0,
                0,
                0,
                crc,
                0xFFFFFFFF,
                0xFFFFFFFF,
                len(name_bytes),
                28,
                0,
                0,
                0,
                0,
                0xFFFFFFFF,
            )
            extra = struct.pack("<HHQQQ", 0x0001, 24, size, size, local_offset)
            out.extend(central)
            out.extend(name_bytes)
            out.extend(extra)
            self.offset += len(central) + len(name_bytes) + len(extra)

        central_size = self.offset - central_start
        count = len(self.entries)

        eocd64_offset = self.offset
        eocd64 = struct.pack(
            "<4sQHHIIQQQQ",
            self.EOCD64_SIG,
            44,
            45,
            45,
            0,
            0,
            count,
            count,
            central_size,
            central_start,
        )
        out.extend(eocd64)
        self.offset += len(eocd64)

        locator = struct.pack("<4sIQI", self.EOCD64_LOCATOR_SIG, 0, eocd64_offset, 1)
        out.extend(locator)
        self.offset += len(locator)

        eocd = struct.pack(
            "<4sHHHHIIH",
            self.EOCD_SIG,
            0,
            0,
            0xFFFF,
            0xFFFF,
            0xFFFFFFFF,
            0xFFFFFFFF,
            0,
        )
        out.extend(eocd)
        self.offset += len(eocd)
        return bytes(out)


async def stream_zip(
    tickets: Iterable[DeviceTicket], archive_name: str
) -> AsyncIterator[bytes]:
    """Yield a ZIP archive whose entries are fetched from the upstream hosts."""
    writer = StreamingZipWriter()
    for ticket in tickets:
        await broker.acquire_stream_slot()
        upstream: Optional[httpx.Response] = None
        try:
            upstream = await broker.open_upstream(ticket, None)
            if upstream.status_code >= 400:
                raise DeviceDownloadError(
                    "ZIP_SOURCE_FAILED",
                    f"{ticket.filename}: upstream returned HTTP {upstream.status_code}.",
                    status_code=502,
                )
            content_type = (upstream.headers.get("content-type") or "").lower()
            if content_type.startswith(("text/html", "application/json")):
                raise DeviceDownloadError(
                    "ZIP_SOURCE_FAILED",
                    f"{ticket.filename}: upstream returned an error page.",
                    status_code=502,
                )
            yield writer.begin(ticket.filename)
            crc = 0
            size = 0
            async for chunk in upstream.aiter_bytes(CHUNK_SIZE):
                if not chunk:
                    continue
                crc = zlib.crc32(chunk, crc)
                size += len(chunk)
                yield chunk
            yield writer.end_entry(crc, size)
        finally:
            if upstream is not None:
                await upstream.aclose()
            await broker.release_stream_slot()
    yield writer.finalize()
