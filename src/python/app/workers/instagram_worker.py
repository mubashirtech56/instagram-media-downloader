"""Dedicated background thread that owns the instagrapi Client.

instagrapi is not thread-safe, so every authenticated/public request the
application makes is serialized here. Results are marshalled back to the GUI
thread through Qt queued signals.
"""

from __future__ import annotations

import queue
import threading
import uuid
from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal

from app.auth.session_manager import SessionManager
from app.auth.credentials import CredentialStore
from app.config.logging_setup import get_logger
from app.database.db import Store
from app.services.errors import AppError, classify_error
from app.services.instagram_service import InstagramService

logger = get_logger("workers.instagram")


class RequestError:
    """Serializable error payload delivered to the GUI thread."""

    def __init__(self, message: str, category: str = "error"):
        self.message = message
        self.category = category

    def __str__(self) -> str:
        return self.message


class InstagramWorker(QThread):
    requestFinished = Signal(int, object)      # token, result
    requestFailed = Signal(int, object)        # token, RequestError
    authStateChanged = Signal(object)          # dict {username, logged_in, status}
    authFailed = Signal(str)                   # user-safe auth/cookie error
    statusChanged = Signal(str)

    def __init__(self, sessions: SessionManager, store: Store,
                 credentials: CredentialStore, parent=None):
        super().__init__(parent)
        self._sessions = sessions
        self._store = store
        self._credentials = credentials
        self.service = InstagramService(sessions)
        self._queue: "queue.Queue" = queue.Queue()
        self._stop = threading.Event()
        self._token_lock = threading.Lock()
        self._token = 0
        self.auth_state: dict = {}

    # ---- public API (GUI thread calls these) --------------------------------
    def _next_token(self) -> int:
        with self._token_lock:
            self._token += 1
            return self._token

    def _auth_dispatch(self, job: Callable[[], object]) -> int:
        """Dispatch an auth job, surfacing failures on the authFailed signal."""
        def wrapped() -> object:
            try:
                return job()
            except AppError as exc:
                self.authFailed.emit(exc.user_message)
                raise
        return self._dispatch(wrapped)

    def fetch_profile(self, value: str) -> int:
        return self._dispatch(lambda: self.service.fetch_profile(value))

    def fetch_media(self, value: str, amount: Optional[int] = None) -> int:
        return self._dispatch(lambda: self.service.fetch_media(value, amount))

    def fetch_stories(self, value: str) -> int:
        return self._dispatch(lambda: self.service.fetch_stories(value))

    def fetch_profile_picture(self, value: str) -> int:
        return self._dispatch(lambda: self.service.fetch_profile_picture(value))

    def _do_sessionid_login(self, sessionid: str) -> dict:
        state = self._sessions.login_with_sessionid(sessionid)
        self.auth_state = state._asdict()
        self.authStateChanged.emit(self.auth_state)
        return self.auth_state

    def login_with_sessionid(self, sessionid: str) -> int:
        """Authenticate with a sessionid cookie (cookies-only auth)."""
        return self._auth_dispatch(lambda: self._do_sessionid_login(sessionid))

    def login_from_browser(self, profile) -> int:
        """Import the sessionid cookie from a detected browser profile and log in."""
        def job() -> dict:
            from app.services import browser_cookies
            sessionid = browser_cookies.extract_sessionid(profile)
            return self._do_sessionid_login(sessionid)
        return self._auth_dispatch(job)

    def login_with_pasted_cookies(self, cookie_text: str) -> int:
        def job() -> dict:
            from app.services import browser_cookies
            sessionid = browser_cookies.extract_sessionid_from_text(cookie_text)
            return self._do_sessionid_login(sessionid)
        return self._auth_dispatch(job)

    def logout(self) -> int:
        def job() -> dict:
            self._sessions.logout()
            self.auth_state = {"username": None, "logged_in": False, "status": "logged_out"}
            self.authStateChanged.emit(self.auth_state)
            return self.auth_state
        return self._auth_dispatch(job)

    def clear_session(self, username: Optional[str] = None) -> int:
        def job() -> dict:
            self._sessions.clear_session(username)
            self.auth_state = {"username": None, "logged_in": False, "status": "logged_out"}
            self.authStateChanged.emit(self.auth_state)
            return self.auth_state
        return self._auth_dispatch(job)

    def validate_session(self) -> int:
        return self._auth_dispatch(self._do_validate)

    def init_session(self) -> int:
        """Restore the saved session file and validate it in the background."""
        return self._dispatch(self._do_init)

    def _do_init(self) -> dict:
        self.loaded_username = self._sessions.load_saved_session()
        return self._do_validate()

    def _do_validate(self) -> dict:
        state = self._sessions.validate_session()
        self.auth_state = state._asdict()
        self.authStateChanged.emit(self.auth_state)
        return self.auth_state

    def shutdown(self) -> None:
        self._stop.set()
        # Drain any pending work so run() can exit promptly.
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        self._queue.put(None)
        self.wait(10_000)

    def dispatch(self, token: int, fn: Callable, *args, **kwargs) -> None:
        """Queue an already-tokenized callable for the worker thread."""
        self._queue.put((token, lambda: fn(*args, **kwargs)))

    # ---- internals -------------------------------------------------------------
    def _dispatch(self, fn: Callable[[], object]) -> int:
        token = self._next_token()
        self._queue.put((token, fn))
        return token

    def run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._stop.is_set():
                    break
                continue
            if item is None:
                break
            token, fn = item
            try:
                result = fn()
                self.requestFinished.emit(token, result)
            except AppError as exc:
                logger.debug("Instagram request %s failed: %s", token, exc, exc_info=True)
                self.requestFailed.emit(token, RequestError(exc.user_message, type(exc).__name__))
            except Exception as exc:  # unexpected
                app_error = classify_error(exc)
                logger.debug("Instagram request %s error: %s", token, app_error, exc_info=True)
                self.requestFailed.emit(token, RequestError(app_error.user_message,
                                                            type(app_error).__name__))