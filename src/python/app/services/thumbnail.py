"""Thumbnail generation and disk cache.

Thumbnails are fetched and resized off the GUI thread and delivered as
QImage objects (safe to transfer across threads); conversion to QPixmap
happens on the GUI thread. In-flight requests are tracked so a media item is
never fetched twice concurrently.
"""

from __future__ import annotations

import hashlib
import io
import threading
from pathlib import Path

import requests
from PySide6.QtCore import QObject, QThreadPool, QRunnable, Signal

from app.config.logging_setup import get_logger
from app.native import mkdirs

logger = get_logger("thumbnail")

THUMB_SIZE = 320


def _safe_key(username: str, media_id: str | int) -> str:
    return hashlib.sha1(f"{username}:{media_id}".encode("utf-8")).hexdigest()[:16]


class _ThumbJob(QRunnable):
    def __init__(self, service, username: str, key: str, url: str,
                 size: int = THUMB_SIZE):
        super().__init__()
        self.service = service
        self.username = username
        self.key = key
        self.url = url
        self.size = size

    def run(self) -> None:
        try:
            image = self.service._fetch(self.username, self.key, self.url, self.size)
            if image is not None:
                self.service.thumbnailReady.emit(self.username, self.key, image)
        except Exception:
            logger.debug("Thumbnail fetch failed for %s", self.key, exc_info=True)
        finally:
            with self.service._inflight_lock:
                self.service._inflight.discard((self.username, self.key, self.url))


class ThumbnailService(QObject):
    thumbnailReady = Signal(str, str, object)  # username, key, QImage

    def __init__(self, thumbnail_dir: Path, max_workers: int = 4,
                 timeout: float = 15.0):
        super().__init__()
        self.thumbnail_dir = Path(thumbnail_dir)
        self.timeout = timeout
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max_workers)
        self._pool.setExpiryTimeout(30_000)
        self._inflight_lock = threading.Lock()
        self._inflight: set[tuple[str, str, str]] = set()

    # ---- GUI-thread API -----------------------------------------------------
    @staticmethod
    def cache_key(username: str, media_id: str | int) -> str:
        return _safe_key(username, media_id)

    def cached_image(self, username: str, media_id: str | int,
                     url: str = "") -> object | None:
        """Return a QImage when a cached thumbnail exists, else None."""
        path = self._cache_path(username, media_id)
        if path is None or not path.exists():
            return None
        try:
            from PySide6.QtGui import QImage
            image = QImage(str(path))
            return image if not image.isNull() else None
        except Exception:
            return None

    def request(self, username: str, media_id: str | int, url: str,
                size: int = THUMB_SIZE) -> bool:
        """Ensure a thumbnail exists, fetching it in the background.

        Returns True when a cache hit means the UI can draw immediately.
        """
        path = self._cache_path(username, media_id)
        if path is not None and path.exists():
            return True
        if not url:
            return False
        key = (username, _safe_key(username, media_id), url)
        with self._inflight_lock:
            if key in self._inflight:
                return False
            self._inflight.add(key)
        self._pool.start(_ThumbJob(self, username, key[1], url, size))
        return False

    # ---- worker-thread API ----------------------------------------------------
    def _cache_path(self, username: str, media_id: str | int) -> Path | None:
        key = _safe_key(username, media_id)
        path = self.thumbnail_dir / username / f"{key}.jpg"
        return path

    def _fetch(self, username: str, key: str, url: str, size: int):
        path = self.thumbnail_dir / username
        if not mkdirs(str(path)):
            return None
        data = self._download(url)
        if data is None:
            return None
        image = self._resize(data, size)
        if image is None:
            return None
        full = path / f"{key}.jpg"
        try:
            image.save(str(full))
        except Exception:
            logger.debug("Could not write thumbnail cache %s", full, exc_info=True)
        return image

    def _download(self, url: str) -> bytes | None:
        try:
            resp = requests.get(url, timeout=self.timeout, stream=True)
            resp.raise_for_status()
            chunks = bytearray()
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                chunks += chunk
                if len(chunks) > 8 * 1024 * 1024:
                    return None
            return bytes(chunks)
        except (requests.RequestException, OSError):
            logger.debug("Thumbnail download error", exc_info=True)
            return None

    def _resize(self, data: bytes, size: int) -> object | None:
        try:
            from PIL import Image as PILImage
            pil = PILImage.open(io.BytesIO(data))
            pil = pil.convert("RGB")
            width, height = pil.size
            side = min(width, height)
            left = (width - side) / 2
            top = (height - side) / 2
            pil = pil.crop((left, top, left + side, top + side))
            pil = pil.resize((size, size), PILImage.LANCZOS)
            bio = io.BytesIO()
            pil.save(bio, format="JPEG", quality=85)
            from PySide6.QtGui import QImage
            image = QImage.fromData(bio.getvalue(), "JPEG")
            return image if not image.isNull() else None
        except Exception:
            logger.debug("Thumbnail resize error", exc_info=True)
            return None

    def clear_cache(self) -> None:
        import shutil
        try:
            shutil.rmtree(self.thumbnail_dir, ignore_errors=True)
        except OSError:
            pass
        mkdirs(str(self.thumbnail_dir))