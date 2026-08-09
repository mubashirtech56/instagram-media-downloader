"""Duplicate detection for media items.

Two layers:
  * exact identity — the same Instagram media id (and story id) is never
    re-downloaded unless the user forces a redownload;
  * content identity — files are checksummed with the native C++ module so a
    byte-identical item (e.g. a repost of the same file with a different id)
    is collapsed to a single stored copy.

A media item is considered "already downloaded" only when its DB row is
``completed`` AND the local file still exists and matches the recorded hash.
"""

from __future__ import annotations

from app.native import exists, hash_file_xxh64, file_size
from app.database.db import Store


def local_file_ok(path: str, expected_size: int | None) -> bool:
    """True when the file exists and (optionally) matches the recorded size."""
    if not path or not exists(path):
        return False
    if expected_size is not None:
        return file_size(path) == expected_size
    return True


class Deduplicator:
    def __init__(self, store: Store) -> None:
        self.store = store

    def already_downloaded(self, username: str, media_id: str,
                           kind: str = "post") -> bool:
        if kind == "story":
            return self.store.is_story_downloaded(username, media_id)
        return self.store.is_media_downloaded(username, media_id)

    def planned_but_incomplete(self, username: str, media_id: str,
                               kind: str = "post") -> bool:
        """A row exists but is not completed (interrupted / pending)."""
        from app.database.db import sqlite3  # noqa
        if kind == "story":
            rows = self.store.db.query(
                "SELECT 1 FROM stories WHERE username=? AND story_id=? AND status!='completed'",
                (username, media_id))
            return bool(rows)
        rows = self.store.db.query(
            "SELECT 1 FROM media WHERE username=? AND media_id=? AND status!='completed'",
            (username, media_id))
        return bool(rows)

    def same_content_on_disk(self, checksum: str) -> str | None:
        """Return the local path of a completed media item with this checksum."""
        row = self.store.media_by_checksum(checksum)
        if not row:
            return None
        if exists(row["local_path"] or ""):
            return row["local_path"]
        return None

    def record(self, *, username: str, media_id: str, local_path: str,
               size: int, checksum: str, kind: str = "post") -> None:
        if kind == "story":
            self.store.mark_story_downloaded(username, media_id, local_path, size, checksum)
        else:
            from app.database.db import now_iso
            self.store.mark_media_downloaded(
                username, media_id, local_path, size, checksum,
                downloaded_at=now_iso())

    def hash_file(self, path: str) -> str:
        return hash_file_xxh64(path) or ""