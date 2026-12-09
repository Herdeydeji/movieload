"""Playback compatibility: remove artwork tracks that freeze some players."""
import asyncio
import json
import shutil
import subprocess

import pytest

from movie_agent.server.device_download import (
    DeviceTicket,
    _has_extra_video_track,
    _probe_streams,
    normalized_media_bytes,
)

pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg/ffprobe are required for container compatibility checks",
)


def _run(*args: str) -> None:
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory):
    root = tmp_path_factory.mktemp("containers")
    base = root / "base.mkv"
    banner = root / "banner.png"
    mixed = root / "with_banner.mkv"
    _run(
        "ffmpeg", "-y", "-f", "lavfi",
        "-i", "testsrc=duration=1:size=160x90:rate=10",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(base),
    )
    _run(
        "ffmpeg", "-y", "-f", "lavfi",
        "-i", "color=c=blue:s=32x32:d=1", "-frames:v", "1", str(banner),
    )
    _run(
        "ffmpeg", "-y", "-i", str(base), "-loop", "1", "-i", str(banner),
        "-map", "0:v:0", "-map", "1:v:0", "-c:v:0", "copy", "-c:v:1", "png",
        "-t", "1", "-f", "matroska", str(mixed),
    )
    return base, mixed


async def _streams_from_bytes(payload: bytes):
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,codec_name",
        "-of", "json", "-i", "pipe:0",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate(payload)
    assert proc.returncode == 0
    return json.loads(out).get("streams", [])


@pytest.mark.asyncio
async def test_artwork_track_is_detected_and_clean_file_is_not(fixtures):
    base, mixed = fixtures
    assert _has_extra_video_track(await _probe_streams(str(mixed), ""))
    assert not _has_extra_video_track(await _probe_streams(str(base), ""))


@pytest.mark.asyncio
async def test_normalized_media_keeps_one_real_video_track(fixtures):
    _, mixed = fixtures
    ticket = DeviceTicket(
        ticket_id="normalize-test",
        url=str(mixed),
        referer="",
        filename="cleaned.mkv",
        content_type="video/x-matroska",
        size=None,
        kind="media",
        episode_num=1,
        title="Test",
        is_series=False,
        normalize=True,
    )
    cleaned = await normalized_media_bytes(ticket)
    assert cleaned.startswith(bytes.fromhex("1a45dfa3"))  # EBML
    streams = await _streams_from_bytes(cleaned)
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    assert len(videos) == 1, streams
    assert videos[0].get("codec_name") != "png"
