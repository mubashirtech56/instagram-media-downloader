"""Username / profile-URL parsing and validation."""

from __future__ import annotations

import re

from app.native import sanitize_username
from app.services.errors import InvalidProfileURL, InvalidUsername

_PROFILE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:instagram\.com|(?:m|mobile)\.instagram\.com)"
    r"/?(?P<username>[\w.]+)/?"
, re.IGNORECASE)

_DIRECT_USERNAME = re.compile(r"^[\w.]{1,30}$")


def parse_username_or_url(value: str) -> str:
    """Return the normalized username from a username or profile URL."""
    raw = value.strip()
    if not raw:
        raise InvalidUsername("Please enter an Instagram username or profile URL.")
    if "instagram.com" in raw.lower():
        match = _PROFILE_RE.search(raw)
        if not match:
            raise InvalidProfileURL(
                "That does not look like a valid Instagram profile URL.",
                hint="Expected something like https://www.instagram.com/username/")
        return sanitize_username(match.group("username"))
    if "@" in raw:
        raw = raw.lstrip("@")
    if not _DIRECT_USERNAME.fullmatch(raw):
        raise InvalidUsername(
            "That does not look like an Instagram username.",
            hint="Usernames contain letters, digits, dots and underscores.")
    return sanitize_username(raw)


def extract_thumbnail_or_cover_url(thumbnail_url: str = "",
                                   video_url: str = "",
                                   image_versions: object = None,
                                   resources: list | None = None,
                                   media_type: int = 1) -> str:
    """Best-effort thumbnail URL extraction for a Media/Story payload."""
    if thumbnail_url:
        return str(thumbnail_url)
    if image_versions is not None:
        versions = getattr(image_versions, "candidates", None)
        if not versions and isinstance(image_versions, dict):
            versions = image_versions.get("candidates")
        if versions:
            best = max(versions, key=lambda v: v.get("width", 0) * v.get("height", 0))
            return str(best.get("url", ""))
    if resources:
        largest = None
        for res in resources:
            w, h = getattr(res, "width", 0), getattr(res, "height", 0)
            if largest is None or w * h > largest[0] * largest[1]:
                largest = res
        if largest is not None:
            url = getattr(largest, "url", "") or ""
            if url:
                return str(url)
    return ""


def media_ext_for(media_type: int, video_url: str = "", url: str = "") -> str:
    """Choose the file extension for a media payload."""
    import os
    if media_type in (2,):
        use = video_url or url
    else:
        use = url
    if not use:
        return ".jpg"
    path = str(use).split("?", 1)[0].split("#", 1)[0]
    ext = os.path.splitext(path)[1].lower()
    if not ext or len(ext) > 8:
        return ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".gif", ".heic", ".avif"}:
        return ".jpg"
    return ext