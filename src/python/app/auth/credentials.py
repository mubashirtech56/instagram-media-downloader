"""Session storage — cookies only, plain files, no keyring, no passwords.

Authentication is exclusively cookie-based (``sessionid`` imported from a
browser or a cookies ``.txt`` file). The accepted Instagram session is exported
to an opaque ``.session.txt`` file under the app's data directory so the app can
restore it on the next launch. No password, no OAuth secret, and no keyring is
ever involved.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

SESSION_PREFIX = "session:"
SESSION_EXT = "session.txt"


class CredentialStore:
    """Stores/loads opaque Instagram session blobs as files under ``base_dir``."""

    def __init__(self, base_dir: str | Path | None = None):
        if base_dir is None:
            from app.config.paths import paths
            base_dir = paths.data_dir
        self.dir = Path(base_dir) / "sessions"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, username: str) -> Path:
        return self.dir / f"{_safe(username)}{SESSION_EXT}"

    def store_session(self, username: str, session_json: str) -> None:
        try:
            self._path(username).write_text(session_json, encoding="utf-8")
        except OSError as exc:
            logger.warning("Could not persist session for %s: %s", username, exc)

    def load_session(self, username: str) -> str | None:
        try:
            path = self._path(username)
            if not path.is_file():
                return None
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning("Could not read session for %s: %s", username, exc)
            return None

    def delete_session(self, username: str) -> None:
        try:
            self._path(username).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not delete session for %s: %s", username, exc)

    def list_usernames(self) -> list[str]:
        return [p.name.rsplit(".", 2)[0] for p in self.dir.glob(f"*.{SESSION_EXT}")]


def _safe(username: str) -> str:
    sanitized = "".join(c if c.isalnum() or c in "-_." else "_" for c in username)
    return sanitized or "unknown"


class MemoryCredentialStore(CredentialStore):
    """In-memory substitute used by tests and ephemeral environments."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def store_session(self, username: str, session_json: str) -> None:
        self._data[f"{SESSION_PREFIX}{username}"] = session_json

    def load_session(self, username: str) -> str | None:
        return self._data.get(f"{SESSION_PREFIX}{username}")

    def delete_session(self, username: str) -> None:
        self._data.pop(f"{SESSION_PREFIX}{username}", None)

    def list_usernames(self) -> list[str]:
        return [key.split(":", 1)[1] for key in self._data]