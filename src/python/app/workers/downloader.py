"""Bounded, concurrent, resumable media downloader.

Runs entirely in background worker threads. Each consumer thread owns a
reusable requests.Session (connection reuse). Downloads stream in chunks,
support HTTP Range resume, report speed/ETA/progress and never touch the GUI
thread directly — state is delivered via Qt queued signals.
"""

from __future__ import annotations

import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests
from PySide6.QtCore import QObject, QThread, Signal

from app.config.logging_setup import get_logger
from app.config.paths import Paths
from app.database.db import Store
from app.services.chronology import (
    date_prefix,
    deduplicate_name,
    next_daily_seq,
    timestamp_name,
    year_of,
)
from app.services.dedup import Deduplicator
from app.services.errors import (
    DiskFullError,
    MediaUnavailable,
    NetworkError,
    PermissionDeniedError,
    RateLimited,
)
from app.native import (
    ensure_parent,
    exists,
    file_size,
    hash_file_xxh64,
    move_file,
    remove_file,
)

logger = get_logger("workers.download")

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MAX_RETRIES = 3
CHUNK = 256 * 1024
_IDLE_TIMEOUT = 90.0
_MAX_QUEUED = 20000
_STATUS_TRANSIENT = {"pending", "queued", "downloading", "paused"}


@dataclass
class DownloadRequest:
    username: str
    kind: str                     # post | story | profile_picture
    media_id: str
    url: str
    thumbnail_url: str = ""
    taken_at: Optional[datetime] = None
    ext: str = ".jpg"
    force: bool = False
    username_folders: bool = True

    def has_remote_reference(self) -> bool:
        return bool(self.url)


@dataclass
class DownloadTask:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    username: str = ""
    kind: str = ""
    media_id: str = ""
    url: str = ""
    thumbnail_url: str = ""
    taken_at: Optional[datetime] = None
    ext: str = ".jpg"
    force: bool = False
    seq: int = 0
    username_folders: bool = True
    status: str = "queued"
    progress: float = 0.0
    bytes_done: int = 0
    total_bytes: int = 0
    speed: float = 0.0
    eta: Optional[float] = None
    filename: str = ""
    final_path: str = ""
    partial_path: str = ""
    error: str = ""
    retries: int = 0
    queued_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "id": self.id, "username": self.username, "kind": self.kind,
                "media_id": self.media_id, "status": self.status,
                "progress": round(self.progress, 4), "bytes_done": self.bytes_done,
                "total_bytes": self.total_bytes, "speed": round(self.speed, 2),
                "eta": round(self.eta, 1) if self.eta else None,
                "filename": self.filename or self.url.split("/")[-1],
                "final_path": self.final_path, "error": self.error,
                "retries": self.retries, "force": self.force,
                "thumbnail_url": self.thumbnail_url,
                "started_at": self.started_at, "finished_at": self.finished_at,
            }


class DownloadManager(QObject):
    taskAdded = Signal(object)
    taskUpdated = Signal(object)
    allFinished = Signal()
    pausedAll = Signal(bool)
    message = Signal(str, str)  # level, message

    def __init__(self, paths: Paths, store: Store, dedup: Deduplicator,
                 max_concurrent: int = 3, parent=None):
        super().__init__(parent)
        self.paths = paths
        self.store = store
        self.dedup = dedup
        self.max_concurrent = max_concurrent

        self._tasks: dict[str, DownloadTask] = {}
        self._lock = threading.Lock()
        self._pending: "queue.Queue[str]" = queue.Queue()
        self._global_pause = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._active_count = 0
        self._active_lock = threading.Lock()
        self._session_local = threading.local()
        self._name_locks: dict[tuple[str, str], threading.Lock] = {}
        self._name_locks_guard = threading.Lock()
        self.filename_template = "{date}_{seq}_{kind}.{ext}"
        self._start_consumers()

    # ---- lifecycle ------------------------------------------------------------
    def _start_consumers(self) -> None:
        for _ in range(max(1, self.max_concurrent)):
            t = threading.Thread(target=self._consume, daemon=True,
                                 name=f"igdown-dl-{len(self._threads)}")
            self._threads.append(t)
            t.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._global_pause.clear()
        with self._lock:
            for task in self._tasks.values():
                task.cancel_event.set()
        for t in self._threads:
            t.join(timeout=3)

    def reconfigure(self, max_concurrent: int) -> None:
        # Consumers are cheap to rebalance: add threads on increase only.
        self.max_concurrent = max(1, max_concurrent)
        added = max(0, self.max_concurrent - len(self._threads))
        for _ in range(added):
            t = threading.Thread(target=self._consume, daemon=True,
                                 name=f"igdown-dl-{len(self._threads)}")
            self._threads.append(t)
            t.start()

    @property
    def active_count(self) -> int:
        with self._active_lock:
            return self._active_count

    @property
    def queued_count(self) -> int:
        return sum(1 for t in self._tasks.values() if t.snapshot()["status"] in _STATUS_TRANSIENT)

    # ---- submission --------------------------------------------------------------
    def submit(self, requests_: list[DownloadRequest]) -> None:
        """Enqueue a batch (bounded), skipping items already downloaded."""
        queued_here = 0
        for req in requests_:
            if self._stop.is_set():
                break
            if not req.has_remote_reference():
                self.message.emit("warn", f"Skipping {req.media_id}: no media URL available.")
                continue
            dedup_key = req.media_id
            if self.dedup.already_downloaded(req.username, dedup_key, req.kind) and not req.force:
                continue
            with self._lock:
                if self.queued_count >= _MAX_QUEUED:
                    self.message.emit("warn",
                                      "Download queue is full; remaining media left pending.")
                    break
                task = DownloadTask(
                    username=req.username, kind=req.kind, media_id=req.media_id,
                    url=req.url, thumbnail_url=req.thumbnail_url,
                    taken_at=req.taken_at, ext=req.ext, force=req.force,
                    username_folders=req.username_folders)
                self._tasks[task.id] = task
            try:
                self.store.ledger_add(
                    task_ref=task.id, username=task.username, kind=task.kind,
                    media_id=task.media_id, url=task.url, local_path="")
            except Exception:
                logger.debug("ledger add failed", exc_info=True)
            self.taskAdded.emit(task.snapshot())
            self._pending.put(task.id)
            queued_here += 1

    def pending_tasks(self) -> list[dict]:
        with self._lock:
            return [t.snapshot() for t in self._tasks.values()
                    if t.snapshot()["status"] in _STATUS_TRANSIENT]

    def all_tasks(self) -> list[dict]:
        with self._lock:
            return [t.snapshot() for t in self._tasks.values()]

    # ---- controls -------------------------------------------------------------------
    def pause_all(self) -> None:
        self._global_pause.set()
        self.pausedAll.emit(True)

    def resume_all(self) -> None:
        self._global_pause.clear()
        self.pausedAll.emit(False)

    def pause(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if not task:
            return
        task.pause_event.set()
        with task._lock:
            task.status = "paused"
        self._emit_task(task)

    def resume(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if not task:
            return
        task.pause_event.clear()
        with task._lock:
            if task.status == "paused":
                task.status = "queued"
                task.cancel_event.clear()
        self._pending.put(task.id)
        self._emit_task(task)

    def cancel(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if not task:
            return
        task.cancel_event.set()
        task.pause_event.clear()
        with task._lock:
            task.status = "cancelled"
        remove_file(task.partial_path)
        self._store_final(task, status="cancelled", progress=0)
        self._emit_task(task)

    def cancel_all(self) -> None:
        with self._lock:
            ids = [t.id for t in self._tasks.values()
                   if t.snapshot()["status"] in _STATUS_TRANSIENT]
        for task_id in ids:
            self.cancel(task_id)

    def retry(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if not task:
            return
        with task._lock:
            task.status = "queued"
            task.error = ""
            task.retries = 0
            task.progress = 0.0
            task.bytes_done = 0
            task.cancel_event.clear()
            task.pause_event.clear()
        remove_file(task.partial_path)
        self.store.ledger_update(task.id, status="queued", progress=0, error=None, retries=0)
        self._pending.put(task.id)
        self._emit_task(task)

    def retry_failed(self, username: Optional[str] = None) -> None:
        rows = self.store.retryable_failures(username)
        for row in rows:
            task_id = row["task_ref"]
            if task_id in self._tasks:
                self.retry(task_id)

    # ---- consumer loop --------------------------------------------------------------
    def _consume(self) -> None:
        while not self._stop.is_set():
            try:
                task_id = self._pending.get(timeout=0.5)
            except queue.Empty:
                continue
            task = self._tasks.get(task_id)
            if not task:
                continue
            if task.cancel_event.is_set():
                continue
            # Global pause barrier + individuial pause barrier.
            while (self._global_pause.is_set() or task.pause_event.is_set()) and not self._stop.is_set():
                time.sleep(0.1)
            if task.cancel_event.is_set() or self._stop.is_set():
                continue
            with self._active_lock:
                self._active_count += 1
            try:
                self._run_task(task)
            finally:
                with self._active_lock:
                    self._active_count -= 1
                released = getattr(task, "_name_reserved", None)
                if released is not None:
                    released.release()
                    task._name_reserved = None
            if self._idle():
                self.allFinished.emit()

    def _idle(self) -> bool:
        if self.active_count:
            return False
        with self._lock:
            for task in self._tasks.values():
                if task.snapshot()["status"] in _STATUS_TRANSIENT:
                    return False
                if not self._pending.empty():
                    return False
        return self._pending.empty()

    # ---- execution --------------------------------------------------------------------
    def _run_task(self, task: DownloadTask) -> None:
        with task._lock:
            task.started_at = task.started_at or time.time()
            task.status = "downloading"
        self.store.ledger_update(task.id, status="downloading")
        self._emit_task(task)
        try:
            self._prepare_paths(task)
            self._download(task)
        except DiskFullError as exc:
            self._fail(task, exc.user_message, retryable=False)
        except PermissionDeniedError as exc:
            self._fail(task, exc.user_message, retryable=False)
        except RateLimited as exc:
            self._retry_or_fail(task, exc, backoff=45)
        except NetworkError as exc:
            self._retry_or_fail(task, exc, backoff=3)
        except requests.RequestException as exc:
            self._retry_or_fail(task, NetworkError(f"Network failure: {exc}"), backoff=3)
        except Exception as exc:  # defensive
            logger.exception("Unexpected download failure for %s", task.id)
            self._fail(task, f"Unexpected error: {exc}", retryable=True)

    def _retry_or_fail(self, task: DownloadTask, exc: NetworkError, backoff: int) -> None:
        with task._lock:
            tries = task.retries
        if tries < MAX_RETRIES:
            task.retries = tries + 1
            # Range resume keeps partial progress across retries.
            with task._lock:
                task.status = "queued"
            self.store.ledger_update(task.id, status="queued",
                                     retries=task.retries,
                                     error=f"{exc.user_message} (retry {task.retries})")
            time.sleep(backoff)
            if not task.cancel_event.is_set():
                self._pending.put(task.id)
                self._emit_task(task)
            return
        self._fail(task, exc.user_message, retryable=True)

    def _fail(self, task: DownloadTask, message: str, retryable: bool) -> None:
        task.error = message
        remove_file(task.partial_path)
        dedup_key = task.media_id
        try:
            if task.kind == "story":
                self.store.mark_story_failed(task.username, dedup_key, message)
            else:
                self.store.mark_media_failed(task.username, dedup_key.split("_")[0], message)
        except Exception:
            logger.debug("DB failure-mark error", exc_info=True)
        self._store_final(task, status="failed", progress=0)
        self._emit_task(task)
        logger.info("Download failed task=%s reason=%s", task.id, message[:160])

    def _name_lock(self, username: str, day: str) -> threading.Lock:
        with self._name_locks_guard:
            return self._name_locks.setdefault((username, day), threading.Lock())

    # ---- paths & naming ------------------------------------------------------------
    def _prepare_paths(self, task: DownloadTask) -> None:
        username = task.username
        prefix = self.paths.downloads_root if not task.username_folders else self.paths.profile_root(username)
        if task.kind == "post":
            year = year_of(task.taken_at)
            dest_dir = self.paths.posts_year_dir(username, year) if task.username_folders \
                else Path(self.paths.downloads_root) / "posts" / year
            base = str(dest_dir)
        elif task.kind == "story":
            dest_dir = self.paths.stories_dir(username) if task.username_folders \
                else Path(self.paths.downloads_root) / "stories"
            base = str(dest_dir)
        else:  # profile_picture
            dest_dir = self.paths.profile_pictures_dir(username) if task.username_folders \
                else Path(self.paths.downloads_root) / "profile_picture"
            base = str(dest_dir)
        if not ensure_parent(str(Path(base) / "x")):
            raise PermissionDeniedError("Unable to create the download folder.",
                                        hint=str(base))
        # Reserve the chosen name so concurrent same-day downloads cannot collide.
        lock = self._name_lock(task.username, date_prefix(task.taken_at))
        lock.acquire()
        task._name_reserved = lock
        existing = self._existing_for_force(task) if task.force else None
        name = Path(existing).name if existing else self._final_name(task, dest_dir)
        task.final_path = str(dest_dir / name)
        task.partial_path = str(dest_dir / f"{name}.part")

    def _existing_for_force(self, task: DownloadTask) -> str | None:
        """Reuse the recorded filename when force-redownloading a completed item."""
        try:
            if task.kind == "story":
                rows = self.store.db.query(
                    "SELECT local_path FROM stories WHERE username=? AND story_id=? "
                    "AND status='completed'", (task.username, task.media_id))
            else:
                rows = self.store.db.query(
                    "SELECT local_path FROM media WHERE username=? AND media_id=? "
                    "AND status='completed'", (task.username, task.media_id))
            if not rows:
                return None
            local_path = rows[0]["local_path"]
            if local_path and exists(local_path):
                return local_path
        except Exception:
            logger.debug("existing-for-force lookup failed", exc_info=True)
        return None

    def _final_name(self, task: DownloadTask, dest_dir: Path) -> str:
        day = date_prefix(task.taken_at)
        seq = next_daily_seq(dest_dir, day)
        name = timestamp_name(task.taken_at)
        template = self.filename_template
        had_ext = "{ext}" in template
        rendered = template.replace("{date}", day)
        rendered = rendered.replace("{seq}", f"{seq:03d}")
        rendered = rendered.replace("{kind}", task.kind.replace("_", ""))
        rendered = rendered.replace("{media_id}", task.media_id)
        rendered = rendered.replace("{ext}", task.ext.lstrip("."))
        rendered = rendered.replace("{username}", task.username)
        if "{ts}" in rendered:
            rendered = rendered.replace("{ts}", name)
        if "{timestamp}" in rendered:
            rendered = rendered.replace("{timestamp}", name)
        if not had_ext:
            rendered = f"{rendered}{task.ext}"
        # sanitize via native C++ path
        from app.native import sanitize_filename, truncate_filename
        safe = truncate_filename(sanitize_filename(rendered), 200)
        if not safe.endswith(task.ext) and len(task.ext) <= 8:
            safe = truncate_filename(f"{safe}{task.ext}", 200)
        return deduplicate_name(dest_dir, safe)

    # ---- streaming download -----------------------------------------------------------
    def _session(self) -> requests.Session:
        s = getattr(self._session_local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers["User-Agent"] = DEFAULT_UA
            self._session_local.session = s
        return s

    def _download(self, task: DownloadTask) -> None:
        # Refuse redownload when already stored unless forced.
        if not task.force:
            if self.dedup.already_downloaded(task.username, task.media_id, task.kind):
                self._complete_stored(task, already=True)
                return
        partial = task.partial_path
        start = 0
        if task.force:
            remove_file(partial)
        if file_size(partial) > 0:
            start = file_size(partial)
            task.bytes_done = start

        headers = {}
        if start > 0:
            headers["Range"] = f"bytes={start}-"
        try:
            resp = self._session().get(
                task.url, stream=True, headers=headers, timeout=(15, _IDLE_TIMEOUT),
                allow_redirects=True)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise NetworkError(f"Failed to connect: {exc.__class__.__name__}")
        except requests.RequestException as exc:
            raise NetworkError(str(exc))

        if resp.status_code == 429:
            resp.close()
            raise RateLimited("Instagram rate-limited the download.")
        if resp.status_code in (403, 404, 410):
            resp.close()
            raise MediaUnavailable("This media is no longer publicly available.")
        if resp.status_code == 416:
            resp.close()
            # Range ask exceeded the file: treat as complete if nonzero.
            if file_size(partial) > 0:
                self._complete(task)
                return
            raise NetworkError("Server rejected the resume range.")

        resumed = resp.status_code == 206 and start > 0
        content_length = int(resp.headers.get("Content-Length") or 0)
        total = content_length + (start if resumed else 0)
        if not resumed:
            # Server ignored Range: restart from zero.
            start = 0
            task.bytes_done = 0
            if file_size(partial) > 0:
                remove_file(partial)

        mode = "ab" if resumed else "wb"
        try:
            with open(partial, mode) as fh:
                bytes_since = 0
                window_start = time.time()
                last_emit = 0.0
                speed_window = 0.0
                for chunk in resp.iter_content(chunk_size=CHUNK):
                    if task.cancel_event.is_set():
                        self.store.ledger_update(task.id, status="cancelled")
                        return
                    while task.pause_event.is_set() or self._global_pause.is_set():
                        if task.cancel_event.is_set():
                            self.store.ledger_update(task.id, status="cancelled")
                            resp.close()
                            return
                        with task._lock:
                            task.status = "paused"
                        self._emit_task(task)
                        time.sleep(0.2)
                    if not chunk:
                        continue
                    try:
                        fh.write(chunk)
                    except OSError as exc:
                        resp.close()
                        from app.services.errors import classify_error
                        raise classify_error(exc)
                    task.bytes_done += len(chunk)
                    bytes_since += len(chunk)
                    now = time.time()
                    if now - window_start >= 1.0:
                        speed_window = bytes_since / (now - window_start)
                        bytes_since = 0
                        window_start = now
                        task.speed = speed_window
                    if total:
                        task.progress = min(1.0, task.bytes_done / total)
                        if task.speed > 0:
                            task.eta = (total - task.bytes_done) / task.speed
                    if now - last_emit >= 0.1:
                        last_emit = now
                        self._emit_task(task)
                        self.store.ledger_update(
                            task.id, progress=task.progress,
                            size=task.total_bytes or None)
        except OSError as exc:
            resp.close()
            from app.services.errors import classify_error
            raise classify_error(exc)
        finally:
            resp.close()

        if task.cancel_event.is_set():
            self.store.ledger_update(task.id, status="cancelled")
            return
        with task._lock:
            task.total_bytes = task.bytes_done
            task.progress = 1.0
            task.eta = 0.0

        self._complete(task)

    def _complete(self, task: DownloadTask) -> None:
        partial = task.partial_path
        # Verify size when known after a Range resume.
        if task.total_bytes and file_size(partial) != task.total_bytes:
            self._fail(task, "Downloaded file size does not match the source.",
                       retryable=True)
            return
        # Native C++ hashing, then finalize.
        checksum = hash_file_xxh64(partial) or ""
        if not move_file(partial, task.final_path, mkdir_dest_parent=True):
            remove_file(partial)
            self._fail(task, "Could not move the downloaded file into place.",
                       retryable=True)
            return
        size = file_size(task.final_path)
        try:
            self.dedup.record(
                username=task.username, media_id=task.media_id,
                local_path=task.final_path, size=size, checksum=checksum,
                kind=task.kind)
        except Exception:
            logger.debug("dedup record failed", exc_info=True)
        self._store_final(task, status="completed", progress=1.0, size=size,
                          checksum=checksum)
        self._emit_task(task)
        logger.info("Saved %s (%d bytes)", task.final_path, size)

    def _complete_stored(self, task: DownloadTask, already: bool) -> None:
        self._store_final(task, status="skipped", progress=1.0)
        self._emit_task(task)

    def _store_final(self, task: DownloadTask, *, status: str, progress: float,
                     size: int = 0, checksum: str = "") -> None:
        try:
            self.store.ledger_update(task.id, status=status, progress=progress,
                                     size=size, checksum=checksum,
                                     error=None if status in ("completed", "skipped") else task.error)
        except Exception:
            logger.debug("ledger update failed", exc_info=True)
        with task._lock:
            task.status = status
            task.progress = progress
            task.finished_at = task.finished_at or time.time()
            task.speed = 0.0
            task.eta = None

    def _emit_task(self, task: DownloadTask) -> None:
        self.taskUpdated.emit(task.snapshot())