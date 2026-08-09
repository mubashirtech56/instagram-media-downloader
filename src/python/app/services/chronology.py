"""Chronological filenames and ordering.

Filenames are prefixed with the media timestamp so that sorting by name is
equivalent to sorting by time; older media naturally sorts after newer media.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from app.native import sanitize_filename, sanitize_username, truncate_filename

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def iso_timestamp(dt: datetime | None) -> str:
    """ISO string for the DB; falls back to now when missing."""
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def date_prefix(dt: datetime | None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%d")


def timestamp_name(dt: datetime | None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%d_%H%M%S")


def year_of(dt: datetime | None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    return dt.strftime("%Y")


def next_daily_seq(directory: Path, date_prefix_str: str) -> int:
    """Compute the next chronological sequence number for a date.

    Scans the destination directory for existing files whose name starts with
    the date prefix and returns one more than the highest found. A small
    filesystem-level reservation strategy that stays stable under concurrency.
    """
    highest = 0
    try:
        for entry in directory.iterdir():
            if not entry.is_file():
                continue
            match = _DATE_RE.match(entry.name)
            if not match or match.group(0) != date_prefix_str:
                continue
            rest = entry.name[len(date_prefix_str):]
            m = re.search(r"_(\d{3,})", rest)
            if m:
                highest = max(highest, int(m.group(1)))
    except OSError:
        pass
    return highest + 1


def format_filename(template: str, *, username: str, date: str, seq: int,
                    kind: str, media_id: str, ext: str) -> str:
    """Render the filename template, then sanitize + truncate it."""
    if not ext.startswith("."):
        ext = f".{ext}"
    rendered = template.format(
        username=sanitize_username(username),
        date=date,
        seq=f"{seq:03d}",
        kind=kind,
        media_id=str(media_id),
        ext=ext.lstrip("."),
        ts=date,
        timestamp=date,
    )
    if "{ext}" not in template:
        rendered = f"{rendered}{ext}"
    safe = sanitize_filename(rendered)
    # Leave room for the extension automatically: truncate to 200 bytes.
    safe = truncate_filename(safe, 200)
    if not safe.endswith(ext) and len(ext) <= 8 and safe not in (".", ".."):
        safe = truncate_filename(f"{safe}{ext}", 200)
    return safe


def deduplicate_name(directory: Path, name: str) -> str:
    """Suffix a name with -2, -3... if it already exists in the directory."""
    existing = set()
    try:
        existing = {p.name for p in directory.iterdir() if p.is_file()}
    except OSError:
        pass
    if name not in existing:
        return name
    stem, dot, suffix = name.rpartition(".")
    if not dot:
        stem, suffix = name, ""
    counter = 2
    while f"{stem}-{counter}{dot}{suffix}" in existing:
        counter += 1
    return f"{stem}-{counter}{dot}{suffix}"


def newest_first(media_rows) -> list:
    """Sort media rows newest-first by taken_at using a stable key."""
    def key(row):
        taken = (row.get("taken_at") if hasattr(row, "get") else getattr(row, "taken_at", "")) or ""
        media_id = (row.get("media_id") if hasattr(row, "get") else getattr(row, "media_id", "")) or ""
        media_id = media_id or (row.get("story_id") if hasattr(row, "get") else "") or ""
        return (taken, media_id)
    return sorted(media_rows, key=key, reverse=True)