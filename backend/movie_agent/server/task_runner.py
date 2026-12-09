"""Background task runner for orchestrating autonomous downloads with WebSocket updates."""

from __future__ import annotations
import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from movie_agent.config import ARIA2C_PATH, DOWNLOADS_BASE, HEADLESS_BROWSER
from movie_agent.content_identity import clean_episode_title
from movie_agent.downloaders.media_validator import validate_bytes, validate_file
from movie_agent.server.ws import ws_manager


def persist_series_metadata(task: TaskProgress, output_dir: str) -> None:
    """Atomically persist truthful series download state to .series_metadata.json.

    Persists poster/thumbnail + source identity so Library cards can render
    the same artwork shown on Explore/Search/Details (thumbnail lifecycle fix).
    """
    try:
        os.makedirs(output_dir, exist_ok=True)
        meta_path = os.path.join(output_dir, ".series_metadata.json")
        data = {
            "task_id": task.task_id,
            "content_id": getattr(task, "content_id", ""),
            "canonical_title": getattr(task, "canonical_title", ""),
            "year": getattr(task, "year", None),
            "title": task.title,
            "folder": task.folder,
            "genre": task.genre,
            "poster": getattr(task, "poster", None),
            "backdrop": getattr(task, "backdrop", None),
            "synopsis": getattr(task, "synopsis", None),
            "source_url": getattr(task, "source_url", None),
            "detail_url": getattr(task, "detail_url", None),
            "status": task.status,
            "progress": task.progress,
            "speed": task.speed,
            "eta": task.eta,
            "total_episodes": task.total_episodes,
            "completed_episodes": task.completed_episodes,
            "failed_episodes": task.failed_episodes,
            "episodes": task.episodes,
            "files": sorted(task.files),
            "created_at": task.created_at,
            "updated_at": time.time(),
        }
        tmp_path = meta_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        try:
            os.replace(tmp_path, meta_path)
        except Exception:
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            try:
                os.remove(tmp_path)
            except Exception:
                pass
    except Exception as e:
        print(f"[TaskRunner] Metadata persist warning: {e}")



@dataclass
class EpisodeTask:
    episode_id: str
    episode_num: int
    title: str
    status: str = "pending"  # pending, resolving, downloading, verifying, completed, failed
    progress: float = 0.0
    bytes_downloaded: Optional[str] = None
    total_bytes: Optional[str] = None
    speed: Optional[str] = None
    eta: Optional[str] = None
    url: str = ""
    file_name: Optional[str] = None
    file_size_mb: Optional[float] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TaskProgress:
    task_id: str
    title: str
    folder: str
    genre: str
    status: str  # queued, resolving, downloading, verifying, completed, partial, failed, cancelled
    content_id: str = ""
    canonical_title: str = ""
    year: Optional[str] = None
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    synopsis: Optional[str] = None
    source_url: Optional[str] = None
    detail_url: Optional[str] = None
    progress: float = 0.0
    speed: str = "0.0 MB/s"
    eta: str = "--:--"
    total_episodes: int = 1
    completed_episodes: int = 0
    failed_episodes: int = 0
    current_episode: str = ""
    episodes: List[Dict[str, Any]] = field(default_factory=list)
    logs: List[str] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TaskRunner:
    def __init__(self) -> None:
        self.tasks: Dict[str, TaskProgress] = {}
        self._raw_items: Dict[str, List[Dict[str, Any]]] = {}
        self._cancel_flags: Dict[str, bool] = {}
        self._pause_flags: Dict[str, bool] = {}
        self._active_procs: Dict[str, subprocess.Popen] = {}
        self._content_locks: Dict[str, asyncio.Lock] = {}
        self._lock_guard = asyncio.Lock()

    async def get_content_lock(self, content_id: str) -> asyncio.Lock:
        """Provide an atomic per-content lock to prevent race conditions during concurrent requests."""
        async with self._lock_guard:
            if content_id not in self._content_locks:
                self._content_locks[content_id] = asyncio.Lock()
            return self._content_locks[content_id]

    def restore_persisted_tasks(self) -> None:
        """Restore past and partial tasks from .series_metadata.json on server startup."""
        if not os.path.isdir(DOWNLOADS_BASE):
            return
        for d in os.listdir(DOWNLOADS_BASE):
            d_path = os.path.join(DOWNLOADS_BASE, d)
            if not os.path.isdir(d_path):
                continue
            meta_path = os.path.join(d_path, ".series_metadata.json")
            if not os.path.isfile(meta_path):
                continue
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                tid = data.get("task_id")
                if not tid or tid in self.tasks:
                    continue

                # Check on-disk media files
                on_disk_files = {
                    fn: os.path.getsize(os.path.join(d_path, fn))
                    for fn in os.listdir(d_path)
                    if os.path.isfile(os.path.join(d_path, fn)) and fn.lower().endswith(('.mp4', '.mkv', '.webm', '.avi'))
                }

                episodes = data.get("episodes", [])
                raw_items = []
                for ep in episodes:
                    ep_num = ep.get("episode_num", 1)
                    raw_title = ep.get("title", f"Episode {ep_num}")
                    ep["title"] = clean_episode_title(raw_title, ep_num, is_series=(len(episodes) > 1))
                    num_patterns = [
                        re.compile(rf'(?:^|\D)(?:ep|e|episode|part)[0_\-]*0*{ep_num}(?:\D|$)', re.IGNORECASE),
                        re.compile(rf'(?:^|\D)s\d+e0*{ep_num}(?:\D|$)', re.IGNORECASE),
                        re.compile(rf'(?:^|\D)0*{ep_num}(?:\D|$)', re.IGNORECASE),
                    ]
                    matched_file = None
                    for fname, fsize in on_disk_files.items():
                        if ep.get("file_name") == fname or (ep.get("title") and ep["title"].lower() in fname.lower()) or any(np.search(fname) for np in num_patterns):
                            vr = validate_file(os.path.join(d_path, fname))
                            if vr.is_media and fsize >= 10240:
                                matched_file = (fname, fsize)
                                break
                    if matched_file:
                        ep["status"] = "completed"
                        ep["progress"] = 100.0
                        ep["file_name"] = matched_file[0]
                        ep["file_size_mb"] = round(matched_file[1] / (1024 * 1024), 1)
                        ep["error"] = None
                    raw_items.append({
                        "text": ep.get("title", f"Episode {ep_num}"),
                        "href": ep.get("url", ""),
                        "stream_url": ep.get("url", ""),
                        "episode_num": ep_num
                    })

                completed_count = sum(1 for ep in episodes if ep.get("status") == "completed")
                for ep in episodes:
                    if ep.get("status") in {"downloading", "resolving", "verifying"}:
                        ep["status"] = "failed"
                        ep["error"] = ep.get("error") or "Download interrupted"
                        ep["speed"] = None
                        ep["eta"] = None
                total_count = len(episodes) or data.get("total_episodes", 1)
                new_status = data.get("status", "completed")
                if total_count > 0:
                    if completed_count == total_count:
                        new_status = "completed"
                    elif completed_count > 0:
                        new_status = "partial"
                    else:
                        new_status = "failed"

                task = TaskProgress(
                    task_id=tid,
                    content_id=data.get("content_id", ""),
                    canonical_title=data.get("canonical_title", ""),
                    year=data.get("year"),
                    title=data.get("title", d),
                    folder=data.get("folder", d),
                    genre=data.get("genre", "Movie"),
                    status=new_status,
                    progress=round((completed_count / max(total_count, 1)) * 100.0, 1),
                    speed="0.0 MB/s",
                    eta="Done" if new_status == "completed" else "Partial" if new_status == "partial" else "--:--",
                    total_episodes=total_count,
                    completed_episodes=completed_count,
                    failed_episodes=total_count - completed_count,
                    episodes=episodes,
                    files=sorted(on_disk_files.keys()),
                    created_at=data.get("created_at", time.time()),
                    poster=data.get("poster"),
                    backdrop=data.get("backdrop"),
                    source_url=data.get("source_url"),
                    detail_url=data.get("detail_url")
                )
                self.tasks[tid] = task
                self._raw_items[tid] = raw_items
                self._cancel_flags[tid] = False
                persist_series_metadata(task, d_path)
            except Exception as e:
                print(f"[TaskRunner] Error restoring task from {d_path}: {e}")

    def get_task(self, task_id: Any) -> Optional[TaskProgress]:
        if isinstance(task_id, dict):
            task_id = task_id.get("task_id", "")
        return self.tasks.get(str(task_id))

    def get_all_tasks(self) -> List[Dict[str, Any]]:
        return [t.to_dict() for t in sorted(self.tasks.values(), key=lambda x: x.created_at, reverse=True)]

    def cancel_task(self, task_id: str) -> bool:
        if task_id in self.tasks:
            self._cancel_flags[task_id] = True
            self._pause_flags[task_id] = False
            task = self.tasks[task_id]
            task.status = "cancelled"
            task.speed = "0.0 MB/s"
            task.eta = "--:--"
            task.logs.append("Task was cancelled by user.")

            # Terminate active download process immediately
            proc = self._active_procs.get(task_id)
            if proc:
                try:
                    proc.kill()
                except Exception:
                    pass

            for ep in task.episodes:
                if ep.get("status") in {"downloading", "resolving", "verifying"}:
                    ep["status"] = "cancelled"
                    ep["speed"] = None
                    ep["eta"] = None

            persist_series_metadata(task, os.path.join(DOWNLOADS_BASE, task.folder))
            asyncio.create_task(ws_manager.broadcast({
                "type": "task_update",
                "task": task.to_dict()
            }))
            asyncio.create_task(ws_manager.broadcast({
                "type": "library_update",
                "folder": task.folder,
                "status": "cancelled"
            }))
            return True
        return False

    def pause_task(self, task_id: str) -> bool:
        """Pause an active download immediately: terminate running process, preserve partial download data, mark paused."""
        task = self.tasks.get(task_id)
        if not task:
            return False
        active_statuses = {"queued", "resolving", "downloading", "verifying"}
        if task.status not in active_statuses:
            return False

        self._pause_flags[task_id] = True
        self._cancel_flags[task_id] = False
        task.status = "paused"
        task.speed = "0.0 MB/s"
        task.eta = "Paused"
        task.logs.append("Download paused by user.")

        # Immediately terminate the running aria2c / ffmpeg process to halt download instantly
        proc = self._active_procs.get(task_id)
        if proc:
            try:
                proc.kill()
            except Exception:
                pass

        # Update episode status so it reflects 'paused' rather than 'downloading'
        for ep in task.episodes:
            if ep.get("status") in {"downloading", "resolving", "verifying"}:
                ep["status"] = "paused"
                ep["speed"] = None
                ep["eta"] = None

        persist_series_metadata(task, os.path.join(DOWNLOADS_BASE, task.folder))
        asyncio.create_task(ws_manager.broadcast({
            "type": "task_update",
            "task": task.to_dict()
        }))
        return True

    def resume_task(self, task_id: str) -> bool:
        """Resume a paused download by re-queuing all pending/failed/paused episodes with aria2c resume support."""
        task = self.tasks.get(task_id)
        raw_items = self._raw_items.get(task_id, [])
        if not task or task.status not in {"paused", "cancelled", "failed", "partial"}:
            return False

        # Find indices of episodes that still need to be downloaded
        resumable_indices = [
            i for i, ep in enumerate(task.episodes)
            if ep.get("status") in {"pending", "failed", "paused", "queued", "cancelled"}
        ]
        # If all episodes are done, nothing to resume
        if not resumable_indices:
            return False

        # Reset episode statuses to pending
        for i in resumable_indices:
            task.episodes[i]["status"] = "pending"
            task.episodes[i]["error"] = None

        task.status = "downloading"
        task.error = None
        task.logs.append("Download resumed by user.")
        self._pause_flags[task_id] = False
        self._cancel_flags[task_id] = False

        persist_series_metadata(task, os.path.join(DOWNLOADS_BASE, task.folder))
        asyncio.create_task(ws_manager.broadcast({
            "type": "task_update",
            "task": task.to_dict()
        }))

        # Re-run only the episodes that still need downloading
        asyncio.create_task(self._run_retry_pipeline(task, resumable_indices, raw_items))
        return True

    def dismiss_task(self, task_id: str) -> bool:
        """Remove a task from the Downloads list (dismisses from UI). Keeps downloaded files on disk."""
        task = self.tasks.get(task_id)
        if not task:
            return False
        # Do not allow dismissing actively running tasks
        active_statuses = {"queued", "resolving", "downloading", "verifying"}
        if task.status in active_statuses:
            return False

        # Terminate any leftover process
        proc = self._active_procs.get(task_id)
        if proc:
            try:
                proc.kill()
            except Exception:
                pass

        # Remove metadata file so it won't be restored on next restart
        meta_path = os.path.join(DOWNLOADS_BASE, task.folder, ".series_metadata.json")
        try:
            if os.path.isfile(meta_path):
                os.remove(meta_path)
        except Exception as e:
            print(f"[TaskRunner] Warning: could not remove metadata for {task_id}: {e}")

        # Remove from in-memory state
        self.tasks.pop(task_id, None)
        self._raw_items.pop(task_id, None)
        self._cancel_flags.pop(task_id, None)
        self._pause_flags.pop(task_id, None)
        self._active_procs.pop(task_id, None)

        # Broadcast removal so all connected clients update instantly
        asyncio.create_task(ws_manager.broadcast({
            "type": "task_removed",
            "task_id": task_id,
        }))
        return True

    async def emit_log(self, task: TaskProgress, message: str) -> None:
        task.logs.append(message)
        if len(task.logs) > 100:
            task.logs = task.logs[-100:]
        await ws_manager.broadcast({
            "type": "task_log",
            "task_id": task.task_id,
            "message": message,
            "task": task.to_dict(),
        })

    async def emit_update(self, task: TaskProgress) -> None:
        persist_series_metadata(task, os.path.join(DOWNLOADS_BASE, task.folder))
        await ws_manager.broadcast({
            "type": "task_update",
            "task": task.to_dict(),
        })
        await ws_manager.broadcast({
            "type": "library_update",
            "folder": task.folder,
            "status": task.status,
            "completed_episodes": task.completed_episodes,
            "total_episodes": task.total_episodes,
            "progress": task.progress,
        })

    def check_content_download_status(
        self,
        title: str,
        folder_name: str,
        episodes: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Inspect disk and active tasks to determine precise per-episode and overall download status."""
        from movie_agent.content_identity import normalize_movie_title, is_same_movie, get_canonical_content_id

        canonical_title, year = normalize_movie_title(title)
        canonical_id = get_canonical_content_id(title, year)
        safe_folder = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name.strip()) if folder_name else canonical_id
        if not safe_folder:
            safe_folder = canonical_id or "movie"

        # 1. Check physical disk: Look for any directory in DOWNLOADS_BASE that matches this movie
        output_dir = os.path.join(DOWNLOADS_BASE, safe_folder)
        existing_files: List[tuple[str, int]] = []
        matching_meta: Optional[Dict[str, Any]] = None

        candidate_dirs: List[str] = []
        if os.path.isdir(output_dir):
            candidate_dirs.append(output_dir)

        # Scan other folders in DOWNLOADS_BASE to find any directory matching this movie's identity
        if os.path.isdir(DOWNLOADS_BASE):
            for d in os.listdir(DOWNLOADS_BASE):
                d_path = os.path.join(DOWNLOADS_BASE, d)
                if os.path.isdir(d_path) and d_path not in candidate_dirs:
                    meta_path = os.path.join(d_path, ".series_metadata.json")
                    meta_data = None
                    if os.path.isfile(meta_path):
                        try:
                            with open(meta_path, "r", encoding="utf-8") as f:
                                meta_data = json.load(f)
                        except Exception:
                            meta_data = None

                    # Check metadata content_id, title or folder name
                    if meta_data:
                        m_cid = meta_data.get("content_id")
                        m_title = meta_data.get("title", "")
                        if (m_cid and m_cid == canonical_id) or is_same_movie(m_title, title):
                            candidate_dirs.append(d_path)
                            continue

                    # Fallback check on folder name itself
                    if is_same_movie(d, title) or is_same_movie(d, safe_folder):
                        candidate_dirs.append(d_path)

        # For each candidate directory, check for REAL, VALID physical media files
        for d_path in candidate_dirs:
            valid_in_dir: List[tuple[str, int]] = []
            for fname in os.listdir(d_path):
                fpath = os.path.join(d_path, fname)
                if os.path.isfile(fpath) and fname.lower().endswith(('.mp4', '.mkv', '.webm', '.avi')):
                    sz = os.path.getsize(fpath)
                    if sz >= 10240:  # Physical media >= 10KB
                        valid_in_dir.append((fname, sz))
            if valid_in_dir:
                output_dir = d_path
                safe_folder = os.path.basename(d_path)
                existing_files = valid_in_dir
                meta_p = os.path.join(d_path, ".series_metadata.json")
                if os.path.isfile(meta_p):
                    try:
                        with open(meta_p, "r", encoding="utf-8") as f:
                            matching_meta = json.load(f)
                    except Exception:
                        pass
                break

        # 2. Check active task in memory
        ACTIVE_STATUSES = {"queued", "preparing", "resolving", "downloading", "verifying", "pending"}
        active_task = None
        for t in self.tasks.values():
            if t.status in ACTIVE_STATUSES:
                if (getattr(t, "content_id", "") and getattr(t, "content_id", "") == canonical_id) or \
                   is_same_movie(t.title, title) or \
                   t.folder == safe_folder or \
                   is_same_movie(t.folder, safe_folder):
                    active_task = t
                    break

        is_single_movie = len(episodes) <= 1
        episodes_status = []
        downloadable_episodes = []

        for idx, ep in enumerate(episodes, 1):
            ep_num = ep.get("episode_num", idx)
            ep_text = ep.get("text", f"Episode {ep_num}")

            # Check if matching file exists on disk
            file_found = False
            matching_fname = None
            matching_size = 0

            if is_single_movie and existing_files:
                file_found = True
                matching_fname, matching_size = existing_files[0]
            else:
                from movie import extract_episode_num
                # First: Check using natural episode number extraction
                for fname, sz in existing_files:
                    if extract_episode_num(fname) == ep_num:
                        file_found = True
                        matching_fname = fname
                        matching_size = sz
                        break

                # Second: Search for episode-specific pattern (e.g. ep_01, episode 1, e1)
                if not file_found:
                    ep_pattern = re.compile(rf'(?:^|\D)(?:ep|e|episode|part)[0_\-]*0*{ep_num}(?:\D|$)', re.IGNORECASE)
                    for fname, sz in existing_files:
                        if ep_pattern.search(fname):
                            file_found = True
                            matching_fname = fname
                            matching_size = sz
                            break

            # Check if active in running task
            task_ep_status = None
            task_ep_progress = 0.0
            if active_task and active_task.episodes:
                for a_ep in active_task.episodes:
                    if a_ep.get("episode_num") == ep_num or a_ep.get("title") == ep_text:
                        task_ep_status = a_ep.get("status")
                        task_ep_progress = a_ep.get("progress", 0.0)
                        break

            if file_found:
                status = "completed"
                can_download = False
            elif task_ep_status in ACTIVE_STATUSES:
                status = task_ep_status
                can_download = False
            elif active_task and active_task.status in ACTIVE_STATUSES:
                status = active_task.status
                can_download = False
            else:
                status = "not_downloaded"
                can_download = True
                downloadable_episodes.append(ep)

            episodes_status.append({
                "episode_num": ep_num,
                "text": ep_text,
                "status": status,
                "progress": task_ep_progress,
                "file_name": matching_fname,
                "file_size_mb": round(matching_size / (1024 * 1024), 1) if matching_size else None,
                "file_exists": file_found,
                "can_download": can_download,
            })

        completed_count = sum(1 for e in episodes_status if e["status"] == "completed")
        total_count = len(episodes_status)
        all_completed = total_count > 0 and completed_count == total_count
        is_partially_downloaded = completed_count > 0 and completed_count < total_count
        any_active = any(e["status"] in ACTIVE_STATUSES for e in episodes_status) or bool(active_task and active_task.status in ACTIVE_STATUSES)

        return {
            "content_id": canonical_id,
            "title": title,
            "folder": safe_folder,
            "is_fully_downloaded": all_completed,
            "is_partially_downloaded": is_partially_downloaded,
            "completed_count": completed_count,
            "total_count": total_count,
            "is_active": any_active or (active_task is not None and active_task.status in ACTIVE_STATUSES),
            "status": "completed" if all_completed else ("partial" if is_partially_downloaded else (active_task.status if active_task else "not_downloaded")),
            "active_task_id": active_task.task_id if active_task else None,
            "episodes": episodes_status,
            "downloadable_episodes": downloadable_episodes,
        }

    def queue_download(
        self,
        title: str,
        folder_name: str,
        genre: str,
        episode_items: List[Dict[str, Any]],
        poster: Optional[str] = None,
        backdrop: Optional[str] = None,
        source_url: Optional[str] = None,
        detail_url: Optional[str] = None,
        year: Optional[str] = None,
        synopsis: Optional[str] = None,
    ) -> Dict[str, Any]:
        from movie_agent.content_identity import normalize_movie_title, is_same_movie, get_canonical_content_id

        canonical_title, extracted_year = normalize_movie_title(title)
        final_year = year or extracted_year
        canonical_id = get_canonical_content_id(title, final_year)
        safe_folder = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name.strip()) if folder_name else canonical_id
        if not safe_folder:
            safe_folder = canonical_id or "movie"

        status_check = self.check_content_download_status(title, safe_folder, episode_items)

        # 1. If already fully downloaded on disk
        if status_check.get("is_fully_downloaded"):
            return {
                "task_id": status_check.get("active_task_id") or "",
                "already_downloaded": True,
                "already_active": False,
                "queued_count": 0,
                "skipped_count": len(episode_items),
                "message": f"'{title}' has already been downloaded and verified on disk."
            }

        # 2. If already active in queue
        if status_check.get("is_active"):
            return {
                "task_id": status_check.get("active_task_id") or "",
                "already_downloaded": False,
                "already_active": True,
                "queued_count": 0,
                "skipped_count": len(episode_items),
                "message": f"'{title}' is already currently active in the download manager."
            }

        # Filter down strictly to episodes that actually need downloading
        downloadable = status_check.get("downloadable_episodes", [])
        if not downloadable:
            return {
                "task_id": "",
                "already_downloaded": status_check.get("is_fully_downloaded", False),
                "already_active": False,
                "queued_count": 0,
                "skipped_count": len(episode_items),
                "message": "All selected items are already downloaded or unavailable."
            }

        # Reuse existing folder on disk if one already has files or was identified by status_check
        matched_folder = status_check.get("folder") or safe_folder

        # Queue only the missing/needed episodes
        task_id = str(uuid.uuid4())[:8]
        initial_episodes = []
        is_series_content = (len(episode_items) > 1 or len(downloadable) > 1)
        for idx, item in enumerate(downloadable, 1):
            ep_num = item.get("episode_num", idx)
            raw_text = item.get("text") or ""
            ep_title = clean_episode_title(raw_text, ep_num, is_series=is_series_content)
            ep_task = EpisodeTask(
                episode_id=f"{task_id}_ep_{idx}",
                episode_num=ep_num,
                title=ep_title,
                status="pending",
                url=item.get("stream_url") or item.get("href", ""),
            )
            initial_episodes.append(ep_task.to_dict())

        task = TaskProgress(
            task_id=task_id,
            content_id=canonical_id,
            canonical_title=canonical_title,
            year=final_year,
            title=title,
            folder=matched_folder,
            genre=genre,
            status="queued",
            poster=poster,
            backdrop=backdrop,
            synopsis=synopsis,
            source_url=source_url,
            detail_url=detail_url,
            total_episodes=len(downloadable),
            completed_episodes=0,
            failed_episodes=0,
            episodes=initial_episodes,
        )
        self.tasks[task_id] = task
        self._raw_items[task_id] = downloadable
        self._cancel_flags[task_id] = False
        self._pause_flags[task_id] = False

        output_dir = os.path.join(DOWNLOADS_BASE, matched_folder)
        os.makedirs(output_dir, exist_ok=True)
        persist_series_metadata(task, output_dir)

        # Fire and forget async worker
        asyncio.create_task(self._run_download_pipeline(task, downloadable))
        return {
            "task_id": task_id,
            "already_downloaded": False,
            "already_active": False,
            "queued_count": len(downloadable),
            "skipped_count": len(episode_items) - len(downloadable),
            "message": f"Queued {len(downloadable)} item(s) for download."
        }

    def remove_or_reset_task_for_folder(self, folder: str) -> None:
        """Remove or reset tasks for a deleted folder so it can be re-downloaded immediately."""
        from movie_agent.content_identity import is_same_movie
        to_remove = []
        for tid, t in self.tasks.items():
            if t.folder == folder or is_same_movie(t.folder, folder) or is_same_movie(t.title, folder):
                to_remove.append(tid)
        for tid in to_remove:
            self.tasks.pop(tid, None)
            self._raw_items.pop(tid, None)
            self._cancel_flags.pop(tid, None)

    def retry_failed_episodes(self, task_id: str) -> bool:
        task = self.tasks.get(task_id)
        raw_items = self._raw_items.get(task_id, [])
        if not task or not raw_items:
            return False

        failed_indices = [
            i for i, ep in enumerate(task.episodes)
            if ep.get("status") == "failed"
        ]
        if not failed_indices:
            return False

        for i in failed_indices:
            task.episodes[i]["status"] = "pending"
            task.episodes[i]["error"] = None
        task.failed_episodes = max(0, task.failed_episodes - len(failed_indices))
        task.status = "downloading"
        task.error = None
        self._cancel_flags[task_id] = False

        asyncio.create_task(self._run_retry_pipeline(task, failed_indices, raw_items))
        return True

    async def _download_single_episode(
        self,
        task: TaskProgress,
        idx: int,
        item: Dict[str, Any],
        output_dir: str,
        valid_completed_files: List[str],
        total_eps: int,
    ) -> bool:
        import httpx
        from movie import extract_episode_num
        loop = asyncio.get_running_loop()

        # Determine target episode number
        target_ep_num = item.get("episode_num")
        if not target_ep_num or not isinstance(target_ep_num, int):
            target_ep_num = extract_episode_num(item.get("href", "") or item.get("url", ""), item.get("text", "") or "")
        if not target_ep_num:
            target_ep_num = idx

        is_series_item = total_eps > 1 or (task.total_episodes > 1)
        ep_title = clean_episode_title(item.get("text"), target_ep_num, is_series=is_series_item)
        task.current_episode = ep_title
        if idx - 1 < len(task.episodes):
            task.episodes[idx - 1]["title"] = ep_title

        # Pre-check: If a valid matching media file already exists in output_dir, validate and complete immediately!
        num_patterns = [
            re.compile(rf'(?:^|\D)(?:ep|e|episode|part)[0_\-]*0*{target_ep_num}(?:\D|$)', re.IGNORECASE),
            re.compile(rf'(?:^|\D)s\d+e0*{target_ep_num}(?:\D|$)', re.IGNORECASE),
            re.compile(rf'(?:^|\D)0*{target_ep_num}(?:\D|$)', re.IGNORECASE),
        ]
        for p in Path(output_dir).iterdir():
            if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi"):
                fname = p.name
                matches_ep = any(np.search(fname) for np in num_patterns)
                matches_title = ep_title and (ep_title.lower() in fname.lower() or fname.lower() in ep_title.lower())
                if matches_ep or matches_title:
                    vr = validate_file(p)
                    if vr.is_media and p.stat().st_size >= 10240:
                        if fname not in valid_completed_files:
                            valid_completed_files.append(fname)
                        f_size_mb = round(p.stat().st_size / (1024 * 1024), 1)
                        if idx - 1 < len(task.episodes):
                            task.episodes[idx - 1]["status"] = "completed"
                            task.episodes[idx - 1]["progress"] = 100.0
                            task.episodes[idx - 1]["file_name"] = fname
                            task.episodes[idx - 1]["file_size_mb"] = f_size_mb
                            task.episodes[idx - 1]["speed"] = None
                            task.episodes[idx - 1]["eta"] = None
                            task.episodes[idx - 1]["error"] = None
                        task.completed_episodes = len([e for e in task.episodes if e.get("status") == "completed"])
                        task.progress = round((task.completed_episodes / max(total_eps, 1)) * 100.0, 1)
                        task.files = sorted(valid_completed_files)
                        await self.emit_log(task, f"  [VALIDATED EXISTING] {fname} ({f_size_mb} MB) is already verified on disk.")
                        await self.emit_update(task)
                        return True

        if idx - 1 < len(task.episodes):
            task.episodes[idx - 1]["status"] = "resolving"
            task.episodes[idx - 1]["progress"] = 0.0
            task.episodes[idx - 1]["error"] = None
        await self.emit_log(task, f"--------------------------------------------------")
        await self.emit_log(task, f"[{idx}/{total_eps}] Resolving media for '{ep_title}' (Ep {target_ep_num})...")
        await self.emit_update(task)

        MAX_ATTEMPTS = 2
        ep_validated = False
        last_error: Optional[str] = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self._cancel_flags.get(task.task_id):
                break

            if attempt > 1:
                await self.emit_log(task, f"  [RETRY] Attempt {attempt}/{MAX_ATTEMPTS} for '{ep_title}'...")
                await asyncio.sleep(0.5)

            # 1. Resolve direct media URL for this specific episode
            resolved_url: Optional[str] = None
            raw_href = (item.get("href") or "").strip()
            stream_url = (item.get("stream_url") or "").strip()

            # Prefer real external download URLs over relative stream endpoints
            if raw_href.startswith("http://") or raw_href.startswith("https://"):
                if not ("127.0.0.1" in raw_href or "localhost" in raw_href):
                    page_url = raw_href
                else:
                    page_url = stream_url or raw_href
            elif raw_href:
                page_url = raw_href
            else:
                page_url = stream_url

            if page_url.startswith("/"):
                page_url = f"http://127.0.0.1:8000{page_url}"

            lower_u = page_url.lower()

            if (lower_u.endswith(".mp4") or lower_u.endswith(".mkv")) and not lower_u.endswith(".html"):
                resolved_url = page_url
                await self.emit_log(task, f"  [+] Direct media URL detected: {page_url[:65]}...")
            elif "ratedwap.com" in page_url:
                await self.emit_log(task, f"  Resolving ratedwap multi-hop stream for {ep_title} (attempt {attempt})...")
                try:
                    from movie import resolve_ratedwap_media
                    rw_media, rw_gate = await resolve_ratedwap_media(page_url)
                    if rw_media:
                        resolved_url = rw_media
                        await self.emit_log(task, f"  [+] Direct stream resolved: {rw_media[:70]}...")
                    else:
                        resolved_url = await asyncio.to_thread(_resolve_single_landing_sync, page_url, ep_title)
                except Exception as e:
                    await self.emit_log(task, f"  [!] Ratedwap error: {e}")
                    resolved_url = await asyncio.to_thread(_resolve_single_landing_sync, page_url, ep_title)
            else:
                await self.emit_log(task, f"  Resolving host download landing page ({page_url[:50]})...")
                resolved_url = await asyncio.to_thread(_resolve_single_landing_sync, page_url, ep_title)

            if not resolved_url:
                last_error = f"Failed to resolve media URL on attempt {attempt}"
                await self.emit_log(task, f"  [-] {last_error}.")
                continue

            from urllib.parse import urlparse
            p_res = urlparse(resolved_url)
            p_orig = urlparse(item.get("href") or item.get("url") or "")
            referer_domain = f"{p_orig.scheme}://{p_orig.netloc}/" if p_orig.netloc else f"{p_res.scheme}://{p_res.netloc}/"

            # 2. Fast reachability & Pre-validation of candidate URL
            import socket
            h_net = p_res.netloc or "host"
            storage_host = h_net.split(":")[0]
            port = p_res.port or (443 if p_res.scheme == "https" else 80)

            dead_hosts = getattr(task, "_dead_hosts", None)
            if dead_hosts is None:
                dead_hosts = set()
                setattr(task, "_dead_hosts", dead_hosts)

            if storage_host in dead_hosts:
                last_error = f"Host storage server offline ({storage_host} unreachable)"
                await self.emit_log(task, f"  [!] {last_error}")
                continue

            # Fast socket reachability test: determine if storage server is truly offline (e.g. fsmc02, nkweta1)
            host_is_reachable = True
            try:
                with socket.create_connection((storage_host, port), timeout=2.5):
                    pass
            except Exception:
                host_is_reachable = False

            if not host_is_reachable:
                dead_hosts.add(storage_host)
                last_error = f"Host storage server offline ({storage_host} unreachable)"
                await self.emit_log(task, f"  [!] {last_error}")
                continue

            # Host is online: probe media stream
            is_valid_candidate = True
            try:
                async with httpx.AsyncClient(verify=False, timeout=8.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0", "Referer": referer_domain}) as client:
                    if ".m3u8" in resolved_url.lower():
                        r_m3u8 = await client.get(resolved_url, headers={"Referer": referer_domain})
                        if not ("#EXTM3U" in r_m3u8.text or "mpegurl" in r_m3u8.headers.get("content-type", "").lower()):
                            is_valid_candidate = False
                            last_error = "Invalid HLS stream playlist"
                    else:
                        r_head = await client.head(resolved_url)
                        if r_head.status_code in (404, 410):
                            is_valid_candidate = False
                            last_error = f"Media file not found on host (HTTP {r_head.status_code} - dead or expired link)"
                        elif "text/html" in r_head.headers.get("content-type", "").lower():
                            is_valid_candidate = False
                            last_error = "Host returned HTML error page instead of media stream"
            except Exception:
                # If HEAD is restricted, throttled, or slow but host is verified reachable, proceed to aria2c
                pass

            if not is_valid_candidate:
                last_error = last_error or f"Candidate rejected on attempt {attempt}"
                await self.emit_log(task, f"  [-] {last_error}.")
                continue

            # 3. Download THIS episode via aria2c (or ffmpeg for HLS)
            if idx - 1 < len(task.episodes):
                task.episodes[idx - 1]["status"] = "downloading"
                task.episodes[idx - 1]["url"] = resolved_url
            await self.emit_log(task, f"  Starting download of '{ep_title}' into '{task.folder}'...")
            await self.emit_update(task)

            before_files = set(p.name for p in Path(output_dir).iterdir() if p.is_file())
            dl_start_time = time.time()

            def _on_start(p):
                self._active_procs[task.task_id] = p

            def _on_end():
                self._active_procs.pop(task.task_id, None)

            def _is_stopped():
                return self._cancel_flags.get(task.task_id, False) or self._pause_flags.get(task.task_id, False)

            if ".m3u8" in resolved_url.lower():
                ffmpeg_bin = shutil.which("ffmpeg")
                if not ffmpeg_bin:
                    last_error = "FFmpeg not available for HLS stream"
                    await self.emit_log(task, f"  [-] {last_error}.")
                    continue
                ep_target = os.path.join(output_dir, f"Episode_{target_ep_num:02d}.mp4")
                cmd = [
                    ffmpeg_bin, "-y",
                    "-headers", f"Referer: {referer_domain}\r\nUser-Agent: Mozilla/5.0\r\n",
                    "-reconnect", "1", "-reconnect_at_eof", "1", "-reconnect_streamed", "1",
                    "-rw_timeout", "15000000",
                    "-i", resolved_url,
                    "-c", "copy",
                    ep_target
                ]
                exit_code = await asyncio.to_thread(_run_cmd_sync, cmd, lambda l: None, _is_stopped, _on_start, _on_end)
            else:
                list_file = os.path.join(output_dir, f"ep_{idx}.txt")
                with open(list_file, "w") as f:
                    f.write(f"{resolved_url}\n")
                cmd = [
                    ARIA2C_PATH, "-i", list_file, "-d", output_dir,
                    "-c",
                    "--max-connection-per-server=4",
                    "-j", "2", "-x", "4", "-s", "4",
                    "--min-split-size=1M",
                    "--connect-timeout=15",
                    "--timeout=25",
                    "--max-tries=2",
                    "--retry-wait=2",
                    "--max-file-not-found=2",
                    "--check-certificate=false",
                    "--auto-file-renaming=true",
                    "--allow-overwrite=false",
                    "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                    f"--referer={referer_domain}",
                    f"--header=Referer: {referer_domain}",
                ]

                last_emit_time = [0.0]

                def on_aria_line(line_str: str) -> None:
                    m_dl = re.search(r'DL:([0-9\.]+[A-Za-z]+)', line_str)
                    m_eta = re.search(r'ETA:([0-9A-Za-z]+)', line_str)
                    m_pct = re.search(r'\((\d+)%\)', line_str)
                    m_bytes = re.search(r'([0-9\.]+[A-Za-z]+)/([0-9\.]+[A-Za-z]+)', line_str)

                    updated = False
                    if m_dl:
                        task.speed = m_dl.group(1)
                        updated = True
                    if m_eta:
                        task.eta = m_eta.group(1)
                        updated = True

                    if idx - 1 < len(task.episodes):
                        ep = task.episodes[idx - 1]
                        ep["status"] = "downloading"
                        if m_pct:
                            ep["progress"] = float(m_pct.group(1))
                            updated = True
                        if m_bytes:
                            ep["bytes_downloaded"] = m_bytes.group(1)
                            ep["total_bytes"] = m_bytes.group(2)
                            updated = True
                        if m_dl:
                            ep["speed"] = m_dl.group(1)
                        if m_eta:
                            ep["eta"] = m_eta.group(1)

                        # Dynamically calculate blended overall progress
                        ep_progress = ep.get("progress") or 0.0
                        task.progress = round(((task.completed_episodes + (ep_progress / 100.0)) / max(total_eps, 1)) * 100.0, 1)

                    if "ERROR" in line_str or "Exception" in line_str or "errorCode=" in line_str or "aborted" in line_str.lower():
                        task.logs.append(f"    [aria2c] {line_str}")
                        updated = True
                        nonlocal last_error
                        if "Failed to connect" in line_str or "errorCode=1" in line_str or "Name or service not known" in line_str or "Connection refused" in line_str:
                            last_error = "Connection failed: host server unreachable"
                        elif "errorCode=3" in line_str or "file not found" in line_str.lower():
                            last_error = "Remote media file not found on host"
                        elif "errorCode=19" in line_str or "timed out" in line_str.lower() or "timeout" in line_str.lower():
                            last_error = "Download connection timed out from host"

                    now = time.time()
                    if updated and (now - last_emit_time[0] >= 0.25 or "ERROR" in line_str):
                        last_emit_time[0] = now
                        loop.call_soon_threadsafe(asyncio.create_task, self.emit_update(task))

                exit_code = await asyncio.to_thread(_run_cmd_sync, cmd, on_aria_line, _is_stopped, _on_start, _on_end)
                try:
                    os.remove(list_file)
                except Exception:
                    pass

            if self._pause_flags.get(task.task_id):
                if idx - 1 < len(task.episodes):
                    task.episodes[idx - 1]["status"] = "paused"
                    task.episodes[idx - 1]["speed"] = None
                    task.episodes[idx - 1]["eta"] = None
                return False

            if self._cancel_flags.get(task.task_id):
                if idx - 1 < len(task.episodes):
                    task.episodes[idx - 1]["status"] = "cancelled"
                    task.episodes[idx - 1]["speed"] = None
                    task.episodes[idx - 1]["eta"] = None
                return False

            # 4. Immediate post-validation of newly downloaded file
            if idx - 1 < len(task.episodes):
                task.episodes[idx - 1]["status"] = "verifying"
                task.episodes[idx - 1]["progress"] = 100.0
            await self.emit_update(task)

            after_files = [p for p in Path(output_dir).iterdir() if p.is_file() and not p.name.startswith("ep_") and p.name != "episodes.txt" and p.suffix != ".aria2"]

            # Candidate prioritization: newly created/modified files first, then files matching episode pattern
            candidate_files = [p for p in after_files if p.name not in before_files or p.stat().st_mtime >= dl_start_time - 3.0]
            if not candidate_files:
                candidate_files = [p for p in after_files if p.name not in valid_completed_files]

            def _candidate_rank(p: Path) -> int:
                fn = p.name.lower()
                r = 0
                if any(np.search(fn) for np in num_patterns):
                    r += 20
                if ep_title and (ep_title.lower() in fn or fn in ep_title.lower()):
                    r += 10
                if p.name not in before_files:
                    r += 5
                return r

            candidate_files.sort(key=_candidate_rank, reverse=True)

            for f in candidate_files:
                if f.name not in valid_completed_files or f.name not in before_files:
                    vr = validate_file(f)
                    if vr.is_media:
                        if f.name not in valid_completed_files:
                            valid_completed_files.append(f.name)
                        ep_validated = True
                        f_size_mb = round(f.stat().st_size / (1024 * 1024), 1)
                        if idx - 1 < len(task.episodes):
                            task.episodes[idx - 1]["status"] = "completed"
                            task.episodes[idx - 1]["progress"] = 100.0
                            task.episodes[idx - 1]["file_name"] = f.name
                            task.episodes[idx - 1]["file_size_mb"] = f_size_mb
                            task.episodes[idx - 1]["speed"] = None
                            task.episodes[idx - 1]["eta"] = None
                            task.episodes[idx - 1]["error"] = None
                        await self.emit_log(task, f"  [VALIDATED] {f.name} ({f_size_mb} MB)")
                        break
                    else:
                        await self.emit_log(task, f"  [REJECT] Deleting invalid file: {f.name} ({vr.rejection_reason})")
                        try:
                            f.unlink()
                        except Exception:
                            pass

            if ep_validated:
                break
            else:
                if not last_error:
                    last_error = "Downloaded file failed media validation or was not created"

        if ep_validated:
            task.completed_episodes = len([e for e in task.episodes if e.get("status") == "completed"])
            await self.emit_log(task, f"[+] Successfully verified [{task.completed_episodes}/{total_eps}] '{ep_title}'!")
        else:
            if idx - 1 < len(task.episodes):
                task.episodes[idx - 1]["status"] = "failed"
                task.episodes[idx - 1]["speed"] = None
                task.episodes[idx - 1]["eta"] = None
                task.episodes[idx - 1]["error"] = last_error or "Failed media validation"
            task.failed_episodes = len([e for e in task.episodes if e.get("status") == "failed"])
            await self.emit_log(task, f"[-] Error: '{ep_title}' produced no valid media file ({last_error or 'validation failed'}).")

        task.progress = round((task.completed_episodes / max(total_eps, 1)) * 100.0, 1)
        task.files = sorted(valid_completed_files)
        await self.emit_update(task)
        return ep_validated

    async def _run_download_pipeline(
        self,
        task: TaskProgress,
        episode_items: List[Dict[str, Any]],
    ) -> None:
        total_eps = len(episode_items)
        task.total_episodes = total_eps
        task.completed_episodes = 0
        task.failed_episodes = 0
        task.status = "downloading"
        await self.emit_log(task, f"Starting download pipeline for '{task.title}' ({total_eps} episode(s) selected)...")
        await self.emit_update(task)

        output_dir = os.path.join(DOWNLOADS_BASE, task.folder)
        os.makedirs(output_dir, exist_ok=True)

        valid_completed_files: List[str] = []
        for p in Path(output_dir).iterdir():
            if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi"):
                vr = validate_file(p)
                if vr.is_media and p.stat().st_size >= 10240:
                    valid_completed_files.append(p.name)

        for idx, item in enumerate(episode_items, 1):
            if self._pause_flags.get(task.task_id):
                task.status = "paused"
                task.speed = "0.0 MB/s"
                task.eta = "Paused"
                await self.emit_log(task, "Download paused by user.")
                await self.emit_update(task)
                return

            if self._cancel_flags.get(task.task_id):
                task.status = "cancelled"
                task.speed = "0.0 MB/s"
                task.eta = "--:--"
                await self.emit_log(task, "Task cancelled by user.")
                await self.emit_update(task)
                return

            ep_validated = await self._download_single_episode(
                task=task,
                idx=idx,
                item=item,
                output_dir=output_dir,
                valid_completed_files=valid_completed_files,
                total_eps=total_eps,
            )

            if self._pause_flags.get(task.task_id):
                task.status = "paused"
                task.speed = "0.0 MB/s"
                task.eta = "Paused"
                await self.emit_update(task)
                return

            if self._cancel_flags.get(task.task_id):
                task.status = "cancelled"
                task.speed = "0.0 MB/s"
                task.eta = "--:--"
                await self.emit_update(task)
                return

        # Final Wrap-Up: STRICT TRUTHFUL STATE DERIVED FROM VERIFIED ON-DISK FILES
        task.speed = "0.0 MB/s"
        if task.completed_episodes == total_eps:
            task.status = "completed"
            task.progress = 100.0
            task.eta = "Done"
            await self.emit_log(task, f"Download complete! All {total_eps} episode(s) successfully verified and ready in '{task.folder}'.")
        elif task.completed_episodes > 0:
            task.status = "partial"
            task.progress = round((task.completed_episodes / total_eps) * 100.0, 1)
            task.eta = "Partial"
            task.error = f"Partial download: {task.completed_episodes}/{total_eps} episodes completed, {task.failed_episodes} failed."
            await self.emit_log(task, f"Download completed partially: {task.completed_episodes} of {total_eps} episode(s) verified in '{task.folder}'. {task.failed_episodes} episode(s) failed.")
        else:
            task.status = "failed"
            task.progress = 0.0
            task.eta = "Failed"
            dead_hosts = getattr(task, "_dead_hosts", set())
            if dead_hosts:
                dh_str = ", ".join(sorted(dead_hosts))
                task.error = f"Storage server offline ({dh_str}). The hosting provider has taken these files down."
            else:
                task.error = "All downloaded episodes failed media validation."
            await self.emit_log(task, f"[-] Error: {task.error}")

        await self.emit_update(task)

    async def _run_retry_pipeline(
        self,
        task: TaskProgress,
        failed_indices: List[int],
        raw_items: List[Dict[str, Any]],
    ) -> None:
        total_eps = task.total_episodes
        output_dir = os.path.join(DOWNLOADS_BASE, task.folder)
        os.makedirs(output_dir, exist_ok=True)
        valid_completed_files = list(task.files)
        for p in Path(output_dir).iterdir():
            if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi"):
                vr = validate_file(p)
                if vr.is_media and p.stat().st_size >= 10240 and p.name not in valid_completed_files:
                    valid_completed_files.append(p.name)

        await self.emit_log(task, f"Retrying/resuming {len(failed_indices)} episode(s) for '{task.title}'...")
        await self.emit_update(task)

        for ep_idx in failed_indices:
            if self._pause_flags.get(task.task_id):
                task.status = "paused"
                task.speed = "0.0 MB/s"
                task.eta = "Paused"
                await self.emit_log(task, "Download paused by user.")
                await self.emit_update(task)
                return

            if self._cancel_flags.get(task.task_id):
                task.status = "cancelled"
                task.speed = "0.0 MB/s"
                task.eta = "--:--"
                await self.emit_update(task)
                return

            item = raw_items[ep_idx]
            ep_validated = await self._download_single_episode(
                task=task,
                idx=ep_idx + 1,
                item=item,
                output_dir=output_dir,
                valid_completed_files=valid_completed_files,
                total_eps=total_eps,
            )

            if self._pause_flags.get(task.task_id):
                task.status = "paused"
                task.speed = "0.0 MB/s"
                task.eta = "Paused"
                await self.emit_update(task)
                return

            if self._cancel_flags.get(task.task_id):
                task.status = "cancelled"
                task.speed = "0.0 MB/s"
                task.eta = "--:--"
                await self.emit_update(task)
                return

        # Final Wrap-Up after retry
        task.speed = "0.0 MB/s"
        if task.completed_episodes == total_eps:
            task.status = "completed"
            task.progress = 100.0
            task.eta = "Done"
            task.error = None
            await self.emit_log(task, f"Retry successful! All {total_eps} episode(s) verified and ready in '{task.folder}'.")
        elif task.completed_episodes > 0:
            task.status = "partial"
            task.progress = round((task.completed_episodes / total_eps) * 100.0, 1)
            task.eta = "Partial"
            task.error = f"Partial download: {task.completed_episodes}/{total_eps} episodes completed, {task.failed_episodes} failed."
            await self.emit_log(task, f"Retry finished with partial results: {task.completed_episodes} of {total_eps} verified.")
        else:
            task.status = "failed"
            task.progress = 0.0
            task.eta = "Failed"
            dead_hosts = getattr(task, "_dead_hosts", set())
            if dead_hosts:
                dh_str = ", ".join(sorted(dead_hosts))
                task.error = f"Storage server offline ({dh_str}). The hosting provider has taken these files down."
            else:
                task.error = "All retried episodes failed media validation."
            await self.emit_log(task, f"[-] Error: {task.error}")

        await self.emit_update(task)


def _run_cmd_sync(cmd: list[str], on_line_cb, cancel_check, on_proc_start=None, on_proc_end=None) -> int:
    """Run process synchronously in worker thread with line-by-line streaming."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            encoding="utf-8",
            errors="replace",
        )
        if on_proc_start:
            on_proc_start(proc)
    except Exception as e:
        on_line_cb(f"Process spawn error: {e}")
        return -1

    try:
        while True:
            if cancel_check():
                try:
                    proc.kill()
                except Exception:
                    pass
                return -1
            line = proc.stdout.readline() if proc.stdout else ""
            if not line and proc.poll() is not None:
                break
            if line:
                on_line_cb(line.strip())

        proc.wait()
        return proc.returncode
    finally:
        if on_proc_end:
            on_proc_end()


def _resolve_single_landing_sync(page_url: str, ep_title: str) -> Optional[str]:
    """Resolve a single host landing page with fast HTTP probe, form POST support & dead-link detection, falling back to Playwright."""
    import re
    from urllib.parse import urljoin
    from bs4 import BeautifulSoup
    import httpx

    if (page_url.endswith(".mp4") or page_url.endswith(".mkv")) and not page_url.endswith(".html"):
        return page_url

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": page_url,
    }

    # 1. Fast HTTP Pre-check & Form Submission (0.3s - 1.5s, eliminates Playwright hangs/crashes on XFileSharing sites)
    try:
        with httpx.Client(
            verify=False,
            timeout=10.0,
            follow_redirects=True,
            headers=headers
        ) as client:
            resp = client.get(page_url)
            text_low = resp.text.lower()

            # Immediate dead-link signatures
            if resp.status_code in (404, 410) or any(dead in text_low for dead in (
                "no such file", "file not found", "file was deleted", "file has been removed", "404 not found"
            )):
                return None

            final_url = str(resp.url)
            final_low = final_url.lower()
            if (final_low.endswith((".mp4", ".mkv", ".webm", ".avi"))) and not final_low.endswith(".html"):
                return final_url

            # Direct link extraction from HTML
            direct_matches = re.findall(r'href=[\'"]([^\'"]+\.(?:mp4|mkv))[\'"]', resp.text, re.IGNORECASE)
            for dm in direct_matches:
                if not dm.lower().endswith(".html"):
                    return urljoin(final_url, dm)

            # Check for XFileSharing / host download form (DownloadWella, WetaFiles, LoadedFiles, etc.)
            soup = BeautifulSoup(resp.text, "html.parser")
            form = soup.find("form", attrs={"name": "F1"}) or soup.find("form", action=re.compile(r"download|\.html", re.I))
            if form:
                form_data = {}
                for inp in form.find_all("input"):
                    n = inp.get("name")
                    if n:
                        form_data[n] = inp.get("value", "")
                raw_act = form.get("action", "")
                post_action = urljoin(final_url, raw_act) if raw_act else final_url
                # XFileSharing-style hosts generate a fresh, time/IP-bound link on
                # every POST. A link from a previous POST can look valid but time
                # out when probed, so re-submit and actually validate each candidate.
                for attempt in range(3):
                    resp_post = client.post(post_action, data=form_data, headers={"Referer": final_url})
                    if resp_post.status_code != 200:
                        time.sleep(0.4 * (attempt + 1))
                        continue
                    soup_post = BeautifulSoup(resp_post.text, "html.parser")
                    candidates = []
                    for a in soup_post.find_all("a", href=True):
                        h = a["href"].strip()
                        low_h = h.lower()
                        if low_h.endswith(".html") or low_h.endswith("/"):
                            continue
                        if any(bad in low_h for bad in ("faq", "terms", "tos", "check_files", "change_lang", "make_money", "report_file")):
                            continue
                        if low_h.endswith((".mp4", ".mkv", ".webm", ".avi")) or \
                           any(seg in low_h for seg in ("/d/", "/dwbe", "/fsmc", "hubcloud", "vcloud", "gdtot", "filepress", "gdflix")):
                            candidates.append(urljoin(str(resp_post.url), h))

                    for direct_target in candidates:
                        try:
                            with client.stream(
                                "GET",
                                direct_target,
                                headers={"Range": "bytes=0-255", "Referer": str(resp_post.url)},
                                timeout=8.0,
                            ) as probe:
                                ct = (probe.headers.get("content-type") or "").lower()
                                if probe.status_code in (200, 206) and not ct.startswith("text/html"):
                                    return direct_target
                        except Exception:
                            continue
                    time.sleep(0.4 * (attempt + 1))
    except Exception:
        pass

    # 2. Dynamic Playwright resolution for interactive forms / JavaScript-heavy hosts
    from playwright.sync_api import sync_playwright
    from movie_agent.config import is_ad_url
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS_BROWSER)
        context = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        context.on("page", lambda new_p: new_p.close())  # Auto-close popups
        page = context.new_page()

        # Abort ad/tracker traffic
        try:
            page.route("**/*", lambda route: route.abort() if is_ad_url(route.request.url) else route.continue_())
        except Exception:
            pass

        captured_media_streams: list[str] = []

        def _on_res(res: Any) -> None:
            ru = res.url.lower()
            rct = res.headers.get("content-type", "").lower()
            if (any(k in ru for k in (".m3u8", ".mp4", ".mkv")) or "video/" in rct or "mpegurl" in rct):
                if not any(b in ru for b in ("ad.", "google", "doubleclick", "analytics", "banner")):
                    captured_media_streams.append(res.url)

        page.on("response", _on_res)

        try:
            page.goto(page_url, wait_until="domcontentloaded", timeout=15000)
            body_text = page.inner_text("body").lower() if page.is_visible("body") else ""
            if any(dead in body_text for dead in ("no such file", "file not found", "file was deleted", "file has been removed")):
                return None

            page.wait_for_timeout(500)

            # Trigger download button / form submit with navigation protection
            try:
                with page.expect_navigation(timeout=8000):
                    page.evaluate(r"""() => {
                        const freeInput = document.querySelector("input[name='method_free'], button[name='method_free'], input[value*='Free']");
                        if (freeInput) freeInput.click();
                        const btn = document.querySelector("#downloadbtn, input[type='submit'], button[type='submit']");
                        if (btn) btn.click();
                        else {
                            const form = document.querySelector("form[name='F1'], form[action*='download']");
                            if (form) form.submit();
                        }
                    }""")
            except Exception:
                pass

            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass

            direct_link = page.evaluate(r"""() => {
                const links = Array.from(document.querySelectorAll('a[href]'));
                const fileLink = links.find(a => {
                    const href = a.href.toLowerCase();
                    const path = (a.pathname || "").toLowerCase();
                    if (href.endsWith('.html') || href.endsWith('/')) return false;
                    if (href.includes('faq') || href.includes('terms') || href.includes('/tos') || href.includes('check_files')) return false;
                    return href.endsWith('.mkv') || href.endsWith('.mp4') ||
                           href.includes('/dwbe') || href.includes('/fsmc') ||
                           href.includes('vcloud') || href.includes('gdtot') ||
                           href.includes('filepress') || href.includes('gdflix') ||
                           path.startsWith('/d/');
                });
                return fileLink ? fileLink.href : null;
            }""")

            if not direct_link and captured_media_streams:
                master_m3u8 = next((s for s in captured_media_streams if "master.m3u8" in s), None)
                direct_link = master_m3u8 or captured_media_streams[0]

            return direct_link
        except Exception:
            return None
        finally:
            try:
                page.close()
                browser.close()
            except Exception:
                pass


task_runner = TaskRunner()
# The web app no longer stores media on the server. Restoring legacy tasks would
# rewrite .series_metadata.json inside downloads/, so it only runs when the
# operator explicitly enables legacy server-side storage.
from movie_agent.config import ALLOW_LEGACY_SERVER_DOWNLOADS as _ALLOW_LEGACY

if _ALLOW_LEGACY:
    task_runner.restore_persisted_tasks()
