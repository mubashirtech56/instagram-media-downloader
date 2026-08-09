"""User-configurable settings persisted as JSON.

Sensitive values (passwords, session data) never appear here.
"""

from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path

logger = logging.getLogger(__name__)

MEDIA_FILTERS = ("all", "pictures", "videos")


@dataclass
class Settings:
    download_dir: str = ""
    create_username_folders: bool = True
    max_concurrent_downloads: int = 3
    media_filter: str = MEDIA_FILTERS[0]
    filename_template: str = "{date}_{seq}_{kind}.{ext}"
    theme: str = "dark"
    cookies_file: str = ""

    def normalize(self) -> None:
        if self.media_filter not in MEDIA_FILTERS:
            self.media_filter = MEDIA_FILTERS[0]
        if not 1 <= self.max_concurrent_downloads <= 16:
            self.max_concurrent_downloads = 3
        if self.theme not in ("dark", "light"):
            self.theme = "dark"
        if not self.filename_template.strip():
            self.filename_template = "{date}_{seq}_{kind}.{ext}"

    def clone(self) -> "Settings":
        return Settings(**{f.name: getattr(self, f.name) for f in fields(self)})


class SettingsStore:
    """Load/save :class:`Settings` to a JSON file (atomic write)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> Settings:
        if not self.path.exists():
            return Settings()
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            known = {f.name for f in fields(Settings)}
            values = {k: v for k, v in data.items() if k in known}
            settings = Settings(**values)
            settings.normalize()
            return settings
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Could not read settings: %s", exc)
            return Settings()

    def save(self, settings: Settings) -> None:
        settings.normalize()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="settings-", dir=self.path.parent)
        try:
            with open(fd, "w", encoding="utf-8") as fh:
                json.dump(asdict(settings), fh, indent=2)
            import os as _os
            _os.replace(tmp, self.path)
        except OSError as exc:
            logger.error("Could not write settings: %s", exc)
            try:
                Path(tmp).unlink(missing_ok=True)
            except OSError:
                pass