"""Filesystem paths for configuration, data and downloads.

Follows the XDG base-directory spec on Linux and uses conventional locations
on macOS/Windows. All directories stay inside the user profile so nothing is
committed to a repository.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "igdown"


def _config_base() -> Path:
    override = os.environ.get("IGDOWN_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def _data_base() -> Path:
    override = os.environ.get("IGDOWN_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA",
                                   Path.home() / "AppData/Local"))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))


def default_downloads_root() -> Path:
    override = os.environ.get("IGDOWN_DOWNLOADS_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("USERPROFILE", Path.home())) / "Downloads"
    elif sys.platform == "darwin":
        base = Path.home() / "Downloads"
    else:
        base = Path.home() / "Downloads"
    return base / "instagram"


class Paths:
    """Centralised, lazily-created path registry."""

    def __init__(self) -> None:
        self.config_dir = _config_base() / APP_NAME
        self.data_dir = _data_base() / APP_NAME
        self.settings_file = self.config_dir / "settings.json"
        self.logs_dir = self.data_dir / "logs"
        self.debug_log = self.logs_dir / "app.log"
        self.db_file = self.data_dir / "igdown.db"
        self.thumbnail_dir = self.data_dir / "thumbnails"
        self._downloads_root = None

    @property
    def downloads_root(self) -> Path:
        if self._downloads_root is None:
            self._downloads_root = default_downloads_root()
        return self._downloads_root

    def set_downloads_root(self, path: Path) -> None:
        self._downloads_root = Path(path)

    def ensure(self) -> None:
        for d in (self.config_dir, self.data_dir, self.logs_dir,
                  self.thumbnail_dir):
            d.mkdir(parents=True, exist_ok=True)

    def profile_root(self, username: str) -> Path:
        return self.downloads_root / username

    def profile_pictures_dir(self, username: str) -> Path:
        return self.profile_root(username) / "profile_picture"

    def posts_root(self, username: str) -> Path:
        return self.profile_root(username) / "posts"

    def posts_year_dir(self, username: str, year: str) -> Path:
        return self.posts_root(username) / str(year)

    def stories_dir(self, username: str) -> Path:
        return self.profile_root(username) / "stories"

    def thumbnail_for(self, username: str, key: str) -> Path:
        return self.thumbnail_dir / username / f"{key}.jpg"


paths = Paths()