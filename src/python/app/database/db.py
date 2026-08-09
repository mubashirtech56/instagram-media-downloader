"""SQLite persistence layer.

Connections are created per-thread (SQLite connections are not thread-safe)
with WAL mode for concurrent readers plus a talkative writer lock. All table
access goes through this module.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

SCHEMA_VERSION = 1

_COLUMN_MIGRATIONS = [
    ("downloads", "updated_at", "TEXT"),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id             INTEGER PRIMARY KEY,
    pk             TEXT,
    username       TEXT NOT NULL UNIQUE,
    display_name   TEXT,
    biography      TEXT,
    followers      INTEGER,
    following      INTEGER,
    post_count     INTEGER,
    is_private     INTEGER NOT NULL DEFAULT 0,
    is_verified    INTEGER NOT NULL DEFAULT 0,
    external_url   TEXT,
    profile_pic_url TEXT,
    fetched_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_profiles_username ON profiles(username);

CREATE TABLE IF NOT EXISTS media (
    id          INTEGER PRIMARY KEY,
    media_id    TEXT NOT NULL,
    username    TEXT NOT NULL,
    media_type  INTEGER NOT NULL,          -- 1 image, 2 video, 8 album
    product_type TEXT,
    local_path  TEXT,
    remote_url  TEXT,
    thumbnail_url TEXT,
    taken_at    TEXT,                      -- ISO datetime
    size        INTEGER,
    checksum    TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending/downloading/completed/failed/skipped
    downloaded_at TEXT,
    error       TEXT,
    UNIQUE(username, media_id)
);
CREATE INDEX IF NOT EXISTS idx_media_username ON media(username, taken_at DESC);
CREATE INDEX IF NOT EXISTS idx_media_status   ON media(status);
CREATE INDEX IF NOT EXISTS idx_media_checksum ON media(checksum);
CREATE INDEX IF NOT EXISTS idx_media_remote   ON media(remote_url);

CREATE TABLE IF NOT EXISTS stories (
    id          INTEGER PRIMARY KEY,
    story_id    TEXT NOT NULL,
    username    TEXT NOT NULL,
    media_type  INTEGER NOT NULL,
    local_path  TEXT,
    remote_url  TEXT,
    thumbnail_url TEXT,
    taken_at    TEXT,
    size        INTEGER,
    checksum    TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',
    downloaded_at TEXT,
    error       TEXT,
    UNIQUE(username, story_id)
);
CREATE INDEX IF NOT EXISTS idx_stories_username ON stories(username, taken_at DESC);
CREATE INDEX IF NOT EXISTS idx_stories_status   ON stories(status);

CREATE TABLE IF NOT EXISTS downloads (
    id          INTEGER PRIMARY KEY,
    task_ref    TEXT NOT NULL UNIQUE,      -- uuid of the in-memory task
    username    TEXT,
    kind        TEXT NOT NULL,             -- post/story/profile_picture
    media_id    TEXT,
    url         TEXT,
    local_path  TEXT,
    status      TEXT NOT NULL DEFAULT 'queued',
    progress    REAL NOT NULL DEFAULT 0,
    size        INTEGER,
    checksum    TEXT,
    retries     INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    created_at  TEXT,
    updated_at  TEXT,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status);
CREATE INDEX IF NOT EXISTS idx_downloads_ref ON downloads(task_ref);

CREATE TABLE IF NOT EXISTS auth_sessions (
    id         INTEGER PRIMARY KEY,
    username   TEXT UNIQUE,
    state      TEXT NOT NULL DEFAULT 'unknown',  -- active/expired/logged_out
    created_at TEXT,
    updated_at TEXT,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    """Owns the schema and dishes out thread-local connections."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._local = threading.local()
        self._cls_lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

    def migrate(self) -> None:
        with self._cls_lock:
            conn = self._connect()
            try:
                conn.executescript(_SCHEMA)
                # Lightweight column migrations for databases created before
                # a field was introduced.
                for table, column, decl in _COLUMN_MIGRATIONS:
                    cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
                    if not any(c[1] == column for c in cols):
                        conn.execute(
                            f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(SCHEMA_VERSION),),
                )
                conn.commit()
            finally:
                conn.close()

    # ---- low-level helpers ------------------------------------------------
    def execute(self, sql: str, params: Sequence = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, params)

    def executemany(self, sql: str, rows: Iterable[Sequence]) -> None:
        conn = self.conn()
        with conn:
            conn.executemany(sql, rows)
            conn.commit()

    def query(self, sql: str, params: Sequence = ()) -> list[sqlite3.Row]:
        return list(self.conn().execute(sql, params))


class Store:
    """High-level domain operations on top of :class:`Database`."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- profiles ----------------------------------------------------------
    def upsert_profile(self, *, username: str, pk: Optional[str] = None,
                       display_name: str = "", biography: str = "",
                       followers: Optional[int] = None,
                       following: Optional[int] = None,
                       post_count: Optional[int] = None,
                       is_private: bool = False, is_verified: bool = False,
                       external_url: str = "", profile_pic_url: str = "",
                       fetched_at: Optional[str] = None) -> None:
        self.db.execute(
            """
            INSERT INTO profiles(username, pk, display_name, biography,
                followers, following, post_count, is_private, is_verified,
                external_url, profile_pic_url, fetched_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(username) DO UPDATE SET
                pk=excluded.pk, display_name=excluded.display_name,
                biography=excluded.biography, followers=excluded.followers,
                following=excluded.following, post_count=excluded.post_count,
                is_private=excluded.is_private, is_verified=excluded.is_verified,
                external_url=excluded.external_url,
                profile_pic_url=excluded.profile_pic_url,
                fetched_at=excluded.fetched_at
            """,
            (username, pk, display_name, biography, followers, following,
             post_count, int(is_private), int(is_verified), external_url,
             profile_pic_url, fetched_at),
        )
        self.db.conn().commit()

    def get_profile(self, username: str) -> Optional[sqlite3.Row]:
        rows = self.db.query("SELECT * FROM profiles WHERE username=?", (username,))
        return rows[0] if rows else None

    def touched_profiles(self) -> list[str]:
        rows = self.db.query(
            "SELECT DISTINCT username FROM media UNION "
            "SELECT DISTINCT username FROM stories")
        return [r["username"] for r in rows]

    # ---- media (posts) ------------------------------------------------------
    def upsert_media(self, *, username: str, media_id: str, media_type: int,
                     product_type: str = "", local_path: str = "",
                     remote_url: str = "", thumbnail_url: str = "",
                     taken_at: Optional[str] = None, status: str = "pending") -> None:
        self.db.execute(
            """
            INSERT INTO media(media_id, username, media_type, product_type,
                local_path, remote_url, thumbnail_url, taken_at, status)
            VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(username, media_id) DO UPDATE SET
                media_type=excluded.media_type, product_type=excluded.product_type,
                local_path=excluded.local_path, remote_url=excluded.remote_url,
                thumbnail_url=excluded.thumbnail_url, taken_at=excluded.taken_at,
                status=CASE WHEN media.status='completed'
                            THEN media.status ELSE excluded.status END
            """,
            (media_id, username, media_type, product_type, local_path,
             remote_url, thumbnail_url, taken_at, status),
        )
        self.db.conn().commit()

    def media_exists(self, username: str, media_id: str) -> bool:
        rows = self.db.query(
            "SELECT 1 FROM media WHERE username=? AND media_id=?",
            (username, media_id))
        return bool(rows)

    def is_media_downloaded(self, username: str, media_id: str) -> bool:
        rows = self.db.query(
            "SELECT 1 FROM media WHERE username=? AND media_id=? AND status='completed'",
            (username, media_id))
        return bool(rows)

    def get_media(self, username: str, media_filter: str = "all",
                  limit: Optional[int] = None, offset: int = 0) -> list[sqlite3.Row]:
        sql = "SELECT * FROM media WHERE username=?"
        params: list = [username]
        if media_filter in ("pictures", "images"):
            sql += " AND media_type IN (1, 8)"
        elif media_filter in ("videos",):
            sql += " AND media_type IN (2, 8)"
        sql += " ORDER BY taken_at DESC, media_id DESC"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params += [limit, offset]
        return self.db.query(sql, params)

    def count_media(self, username: str, media_filter: str = "all") -> int:
        sql = "SELECT COUNT(*) AS n FROM media WHERE username=?"
        params: list = [username]
        if media_filter in ("pictures", "images"):
            sql += " AND media_type IN (1, 8)"
        elif media_filter in ("videos",):
            sql += " AND media_type IN (2, 8)"
        row = self.db.query(sql, params)[0]
        return int(row["n"])

    def mark_media_downloaded(self, username: str, media_id: str, local_path: str,
                              size: int, checksum: str,
                              downloaded_at: Optional[str] = None,
                              status: str = "completed") -> None:
        dt = downloaded_at or _now_iso()
        self.db.execute(
            """
            INSERT INTO media(username, media_id, media_type, local_path,
                size, checksum, status, downloaded_at)
            VALUES(?, ?, COALESCE(
                (SELECT media_type FROM media m2
                  WHERE m2.username=? AND m2.media_id=?), 1),
                ?, ?, ?, ?, ?)
            ON CONFLICT(username, media_id) DO UPDATE SET
                local_path=excluded.local_path, size=excluded.size,
                checksum=excluded.checksum, status=excluded.status,
                downloaded_at=excluded.downloaded_at, error=NULL
            """,
            (username, media_id, username, media_id, local_path, size,
             checksum, status, dt))
        self.db.conn().commit()

    def mark_media_failed(self, username: str, media_id: str, error: str) -> None:
        self.db.execute(
            "UPDATE media SET status='failed', error=? WHERE username=? AND media_id=?",
            (error[:500], username, media_id))
        self.db.conn().commit()

    def media_by_checksum(self, checksum: str) -> Optional[sqlite3.Row]:
        rows = self.db.query(
            "SELECT * FROM media WHERE checksum=? AND status='completed' LIMIT 1",
            (checksum,))
        return rows[0] if rows else None

    def pending_media(self, username: str) -> list[sqlite3.Row]:
        return self.db.query(
            "SELECT * FROM media WHERE username=? AND status!='completed' "
            "ORDER BY taken_at DESC, media_id DESC",
            (username,))

    # ---- stories ------------------------------------------------------------
    def upsert_story(self, *, username: str, story_id: str, media_type: int,
                     local_path: str = "", remote_url: str = "",
                     thumbnail_url: str = "", taken_at: Optional[str] = None,
                     status: str = "pending") -> None:
        self.db.execute(
            """
            INSERT INTO stories(story_id, username, media_type, local_path,
                remote_url, thumbnail_url, taken_at, status)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(username, story_id) DO UPDATE SET
                media_type=excluded.media_type, local_path=excluded.local_path,
                remote_url=excluded.remote_url,
                thumbnail_url=excluded.thumbnail_url, taken_at=excluded.taken_at,
                status=CASE WHEN stories.status='completed'
                            THEN stories.status ELSE excluded.status END
            """,
            (story_id, username, media_type, local_path, remote_url,
             thumbnail_url, taken_at, status),
        )
        self.db.conn().commit()

    def is_story_downloaded(self, username: str, story_id: str) -> bool:
        rows = self.db.query(
            "SELECT 1 FROM stories WHERE username=? AND story_id=? AND status='completed'",
            (username, story_id))
        return bool(rows)

    def get_stories(self, username: str, media_filter: str = "all"
                    ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM stories WHERE username=?"
        params: list = [username]
        if media_filter in ("pictures",):
            sql += " AND media_type IN (1, 8)"
        elif media_filter in ("videos",):
            sql += " AND media_type IN (2, 8)"
        sql += " ORDER BY taken_at DESC, story_id DESC"
        return self.db.query(sql, params)

    def count_stories(self, username: str, media_filter: str = "all") -> int:
        sql = "SELECT COUNT(*) AS n FROM stories WHERE username=?"
        params: list = [username]
        if media_filter in ("pictures",):
            sql += " AND media_type IN (1, 8)"
        elif media_filter in ("videos",):
            sql += " AND media_type IN (2, 8)"
        return int(self.db.query(sql, params)[0]["n"])

    def mark_story_downloaded(self, username: str, story_id: str, local_path: str,
                              size: int, checksum: str) -> None:
        self.db.execute(
            """
            INSERT INTO stories(story_id, username, media_type, local_path,
                size, checksum, status, downloaded_at)
            VALUES(?, ?, COALESCE(
                (SELECT media_type FROM stories s2
                  WHERE s2.username=? AND s2.story_id=?), 1),
                ?, ?, ?, 'completed', ?)
            ON CONFLICT(username, story_id) DO UPDATE SET
                media_type=excluded.media_type, local_path=excluded.local_path,
                size=excluded.size, checksum=excluded.checksum,
                status=excluded.status, downloaded_at=excluded.downloaded_at,
                error=NULL
            """,
            (story_id, username, username, story_id, local_path, size,
             checksum, _now_iso()))
        self.db.conn().commit()

    def mark_story_failed(self, username: str, story_id: str, error: str) -> None:
        self.db.execute(
            "UPDATE stories SET status='failed', error=? WHERE username=? AND story_id=?",
            (error[:500], username, story_id))
        self.db.conn().commit()

    # ---- downloads ledger ---------------------------------------------------
    def ledger_add(self, *, task_ref: str, username: str, kind: str, media_id: str,
                   url: str, local_path: str) -> None:
        self.db.execute(
            "INSERT INTO downloads(task_ref, username, kind, media_id, url, "
            "local_path, status, created_at) VALUES(?,?,?,?,?,?, 'queued', ?)",
            (task_ref, username, kind, media_id, url, local_path, _now_iso()))
        self.db.conn().commit()

    def ledger_update(self, task_ref: str, *, status: Optional[str] = None,
                      progress: Optional[float] = None, size: Optional[int] = None,
                      checksum: Optional[str] = None, retries: Optional[int] = None,
                      error: Optional[str] = None) -> None:
        sets, params = ["updated_at=?"], [_now_iso()]
        if status is not None:
            sets.append("status=?")
            params.append(status)
        if progress is not None:
            sets.append("progress=?")
            params.append(progress)
        if size is not None:
            sets.append("size=?")
            params.append(size)
        if checksum is not None:
            sets.append("checksum=?")
            params.append(checksum)
        if retries is not None:
            sets.append("retries=?")
            params.append(retries)
        if error is not None:
            sets.append("error=?")
            params.append(error[:500])
        if status == "completed":
            sets.append("completed_at=?")
            params.append(_now_iso())
        params.append(task_ref)
        self.db.execute(
            f"UPDATE downloads SET {', '.join(sets)} WHERE task_ref=?", params)
        self.db.conn().commit()

    def get_ledger(self, limit: int = 500) -> list[sqlite3.Row]:
        return self.db.query(
            "SELECT * FROM downloads ORDER BY id DESC LIMIT ?", (limit,))

    def retryable_failures(self, username: Optional[str] = None
                           ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM downloads WHERE status='failed'"
        params: list = []
        if username:
            sql += " AND username=?"
            params.append(username)
        sql += " ORDER BY id DESC"
        return self.db.query(sql, params)

    # ---- auth sessions (metadata only; the session json lives in a .session.txt file) --
    def session_state(self, username: str) -> Optional[str]:
        rows = self.db.query(
            "SELECT state FROM auth_sessions WHERE username=?", (username,))
        return rows[0]["state"] if rows else None

    def set_session_state(self, username: str, state: str, note: str = "") -> None:
        self.db.execute(
            """
            INSERT INTO auth_sessions(username, state, created_at, updated_at, note)
            VALUES(?,?,?,?,?)
            ON CONFLICT(username) DO UPDATE SET state=excluded.state,
                updated_at=excluded.updated_at, note=excluded.note
            """,
            (username, state, _now_iso(), _now_iso(), note))
        self.db.conn().commit()

    def active_session_username(self) -> Optional[str]:
        rows = self.db.query(
            "SELECT username FROM auth_sessions WHERE state='active' "
            "ORDER BY updated_at DESC LIMIT 1")
        return rows[0]["username"] if rows else None

    # ---- misc ----------------------------------------------------------------
    def clear_download_history(self) -> None:
        self.db.execute("DELETE FROM downloads")
        self.db.conn().commit()


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat()

def now_iso() -> str:
    return _now_iso()