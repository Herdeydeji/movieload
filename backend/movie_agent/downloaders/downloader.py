"""Downloader — aria2c wrapper with temp file + post-validation."""

from __future__ import annotations

import os
import subprocess
import tempfile
import shutil
from pathlib import Path

from movie_agent.config import ARIA2C_PATH, DOWNLOADS_BASE
from movie_agent.types import DownloadJob, DownloadResult, ResolvedMedia
from movie_agent.downloaders.media_validator import validate_file

ARIA2C_TIMEOUT = 300
MIN_SIZE = 1024


def _build_cmd(aria2c: str, list_file: str, out_dir: str, extra: list[str] | None = None) -> list[str]:
    cmd = [
        aria2c,
        "-i", list_file,
        "-d", out_dir,
        "-j", "2",
        "-x", "8",
        "-s", "8",
        "--connect-timeout=15",
        "--timeout=25",
        "--max-tries=2",
        "--retry-wait=2",
        "--max-file-not-found=2",
        "--check-certificate=false",
        "--auto-file-renaming=true",
        "--user-agent=Mozilla/5.0 (Windows NT 10.0 Win64 x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    ]
    if extra: cmd.extend(extra)
    return cmd


def _safe_unlink(path: Path) -> None:
    import time
    for _ in range(3):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.15)
        except Exception:
            return


def download_sync(media: ResolvedMedia, destination: str, folder_name: str, aria2c_path: str | None = None) -> DownloadResult:
    dest = Path(destination) / folder_name if not Path(destination).name == folder_name else Path(destination)
    # If destination already includes folder, avoid duplication
    # Heuristic: if destination ends with folder_name, use it directly
    if Path(destination).name != folder_name:
        dest = Path(destination) / folder_name
    else:
        dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    aria2c = aria2c_path or ARIA2C_PATH
    # temp list file inside dest
    list_file = dest / "episodes.txt"
    # If media is direct, write final_url; else original
    url = media.final_url or media.original_url
    # Security: validate URL scheme
    from urllib.parse import urlparse as _up
    p = _up(url)
    if p.scheme not in ("http","https"):
        return DownloadResult(success=False, destination=str(dest), error=f"rejected_scheme:{p.scheme}", file_valid=False)
    with open(list_file, "w") as f:
        f.write(url + "\n")
    cmd = _build_cmd(aria2c, str(list_file), str(dest))
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=ARIA2C_TIMEOUT)
        exit_code = result.returncode
        stderr = result.stderr[:500] if result.stderr else ""
    except subprocess.TimeoutExpired:
        return DownloadResult(success=False, destination=str(dest), error="aria2c timeout", file_valid=False)
    except FileNotFoundError:
        return DownloadResult(success=False, destination=str(dest), error="aria2c not found", file_valid=False)
    except Exception as e:
        return DownloadResult(success=False, destination=str(dest), error=str(e)[:300], file_valid=False)

    if exit_code != 0:
        return DownloadResult(success=False, destination=str(dest), error=f"aria2c exit {exit_code}: {stderr}", file_valid=False)

    # find downloaded file (exclude episodes.txt and .aria2)
    candidates = [p for p in dest.iterdir() if p.is_file() and p.name not in ("episodes.txt",) and not p.suffix == ".aria2"]
    if not candidates:
        return DownloadResult(success=False, destination=str(dest), error="no file after aria2c", file_valid=False)
    main = max(candidates, key=lambda x: x.stat().st_size)
    size = main.stat().st_size
    if size < MIN_SIZE:
        _safe_unlink(main)
        return DownloadResult(success=False, destination=str(dest), error=f"file too small:{size}", file_valid=False, file_size=size)
    vr = validate_file(main, content_type=media.content_type)
    if not vr.is_media:
        _safe_unlink(main)
        return DownloadResult(success=False, destination=str(dest), error=f"validation failed: {vr.rejection_reason} {vr.reasons}", file_valid=False, file_size=size, validated_content_type=vr.content_type)
    return DownloadResult(success=True, destination=str(dest), file_path=str(main), file_size=size, file_valid=True, validated_size=size, validated_content_type=vr.content_type, validated_extension=vr.extension)


async def download_media(job: DownloadJob, aria2c_path: str | None = None) -> DownloadResult:
    # async wrapper for compatibility
    import asyncio
    return await asyncio.to_thread(download_sync, job.media, job.destination, job.folder_name, aria2c_path)
