"""Instagram session management — cookies only.

A single instagrapi :class:`Client` instance is owned by the Instagram worker
thread (instagrapi is not thread-safe) and is created/configured here.

Authentication uses only an Instagram ``sessionid`` cookie (imported from a
browser, a cookies ``.txt`` file, or pasted text). Security properties enforced
at this boundary:
  * passwords are not a concept here — nothing password-related exists;
  * the exported session is opaque and stored only as a ``.session.txt`` file
    (never logged);
  * logout/clear-session removes both the session file and DB metadata.
"""

from __future__ import annotations

import json
from collections import namedtuple
from typing import Optional

import instagrapi
import instagrapi.exceptions as igx

from app.auth.credentials import CredentialStore
from app.config.logging_setup import get_logger
from app.database.db import Store
from app.services.errors import (
    AppError,
    AuthenticationError,
    ChallengeRequired,
    RateLimited,
    SessionExpired,
)

logger = get_logger("auth.session")

AuthState = namedtuple("AuthState", ["username", "logged_in", "status"])


class SessionManager:
    """Owns an instagrapi client. Call from the Instagram worker thread only."""

    def __init__(self, store: Store, credentials: CredentialStore):
        self.store = store
        self.credentials = credentials
        self.client = instagrapi.Client(delay_range=[0.5, 1.5])
        self.username: str | None = None
        self.default_username: str | None = None

    # ---- session helpers ------------------------------------------------------
    @property
    def is_logged_in(self) -> bool:
        return bool(self.client.user_id)

    def export_session_json(self) -> str | None:
        try:
            if not self.is_logged_in:
                return None
            settings = self.client.get_settings()
            return json.dumps(settings)
        except Exception:
            logger.debug("Could not export session", exc_info=True)
            return None

    def import_session_json(self, session_json: str) -> bool:
        try:
            data = json.loads(session_json)
            self.client.set_settings(data)
            self.username = self.client.username or self.username
            return True
        except Exception:
            logger.debug("Could not import session", exc_info=True)
            return False

    def load_saved_session(self, username: str | None = None) -> bool:
        """Restore the most recent active session from its session file."""
        target = username or self.store.active_session_username()
        if not target:
            return False
        raw = self.credentials.load_session(target)
        if not raw:
            return False
        if self.import_session_json(raw):
            self.username = target
            self.default_username = target
            return True
        return False

    def _persist_session(self) -> None:
        raw = self.export_session_json()
        if raw and self.username:
            self.credentials.store_session(self.username, raw)
            self.store.set_session_state(self.username, "active")

    # ---- login (cookies only) ------------------------------------------------
    def login_with_sessionid(self, sessionid: str) -> AuthState:
        """Authenticate by reusing an existing ``sessionid`` cookie (from a
        browser or a cookies ``.txt`` file). The cookie is validated immediately
        with a lightweight authenticated request; the accepted session is stored
        as a ``.session.txt`` file only."""
        sessionid = (sessionid or "").strip()
        if not sessionid:
            raise AuthenticationError("The sessionid cookie is empty.")
        if self.is_logged_in:
            self.client = instagrapi.Client(delay_range=[0.5, 1.5])
        try:
            self.client.login_by_sessionid(sessionid)
            self.client.account_info()
        except igx.TwoFactorRequired:
            raise ChallengeRequired(
                "Instagram requires a security check for this session.",
                hint="Open instagram.com in the browser, complete the challenge, "
                     "then import the cookies again.")
        except igx.ChallengeRequired:
            raise ChallengeRequired(
                "Instagram requires a security check for this session.",
                hint="Complete the check from the Instagram app or website, then "
                     "import the fresh cookies again.")
        except (igx.BadCredentials, igx.BadPassword, igx.LoginRequired,
                igx.ClientUnauthorizedError):
            raise AuthenticationError(
                "The session cookie was rejected by Instagram.",
                hint="The session may have expired; log in again in the browser "
                     "and import fresh cookies.")
        except (igx.PleaseWaitFewMinutes, igx.ClientThrottledError):
            raise RateLimited("Instagram is rate-limiting authentication attempts.",
                              hint="Wait a few minutes before trying again.")
        except AppError:
            raise
        except Exception as exc:
            logger.debug("sessionid login failed", exc_info=True)
            raise AuthenticationError(
                f"The session cookie could not be used ({type(exc).__name__}).",
                hint="Log in to Instagram in a browser on this machine and try again.")
        self.username = self.client.username.strip() if self.client.username else "instagram"
        self.default_username = self.username
        self._persist_session()
        state = AuthState(self.username, True, "active")
        logger.info("Authenticated to Instagram via session cookie as '%s'", self.username)
        return state

    # ---- session validation ---------------------------------------------------
    def validate_session(self) -> AuthState:
        """Call a light authenticated endpoint to prove the session works."""
        username = self.username or self.client.username or (
            self.store.active_session_username() or "")
        if not self.is_logged_in:
            return AuthState(username or None, False, "missing")
        try:
            self.client.account_info()
            if self.username:
                self.store.set_session_state(self.username, "active")
            return AuthState(username, True, "active")
        except igx.LoginRequired:
            self._mark_expired()
            return AuthState(username, False, "expired")
        except igx.ChallengeRequired:
            self._mark_expired()
            return AuthState(username, False, "challenge")
        except (igx.PleaseWaitFewMinutes, igx.ClientThrottledError):
            raise RateLimited("Instagram is rate-limiting session validation.",
                              hint="Try again in a few minutes.")
        except Exception:
            logger.debug("Session validation error", exc_info=True)
            return AuthState(username, False, "expired")

    def _mark_expired(self) -> None:
        if self.username:
            self.store.set_session_state(self.username, "expired",
                                         "Session rejected by Instagram")

    def current_state(self) -> namedtuple:
        username = self.username or self.default_username
        if not self.is_logged_in:
            status = self.store.session_state(username) if username else "missing"
            logged = False
        else:
            status = "active"
            logged = True
        return AuthState(username, logged, status)

    # ---- logout ---------------------------------------------------------------
    def logout(self) -> None:
        try:
            if self.is_logged_in:
                self.client.logout()
        except Exception:
            logger.debug("instagram logout failed (continuing)", exc_info=True)
        if self.username:
            self.credentials.delete_session(self.username)
            self.store.set_session_state(self.username, "logged_out",
                                         "User logged out / session cleared")
        self.client = instagrapi.Client(delay_range=[0.5, 1.5])
        self.username = None

    def clear_session(self, username: str | None = None) -> None:
        if username:
            self.credentials.delete_session(username)
            self.store.set_session_state(username, "logged_out",
                                         "Session cleared by user")
            if self.username == username:
                self.client = instagrapi.Client(delay_range=[0.5, 1.5])
                self.username = None
            return
        self.logout()