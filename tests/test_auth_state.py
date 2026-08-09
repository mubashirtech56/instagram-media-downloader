"""Authentication state handling: login persistence, validation, logout.

Uses an in-memory credential store and a fake instagrapi client so no network
or real credentials are ever touched. Verifies the security-critical invariants:
  * no plaintext password is ever stored (passwords are not a concept);
  * session data lives only as an opaque session blob in the credential store;
  * logout + clear-session wipe all traces.
"""

import instagrapi.exceptions as igx
import pytest

from app.auth.credentials import MemoryCredentialStore
from app.auth.session_manager import SessionManager
from app.services.errors import RateLimited


class FakeClient:
    def __init__(self):
        self.user_id = None
        self.username = None
        self._settings = {}
        self._logout_called = False
        self.invalid_session = False

    def get_settings(self):
        return self._settings

    def set_settings(self, data):
        self._settings = data

    def account_info(self):
        if self.invalid_session or not self.user_id:
            raise igx.LoginRequired("Login required")
        return {"pk": self.user_id}

    def logout(self):
        self._logout_called = True
        self.user_id = None


@pytest.fixture()
def sessions(store):
    creds = MemoryCredentialStore()
    sm = SessionManager(store, creds)
    sm.client = FakeClient()
    return sm


def _fake_logged_in(sessions):
    sessions.client.user_id = 99
    sessions.client.username = "alex"
    sessions.client._settings = {"cookies": {"sessionid": "secret123"},
                                 "uuids": {"uuid": "abc"}}


def test_login_persists_session_without_password(sessions):
    _fake_logged_in(sessions)
    sessions.username = "alex"
    sessions._persist_session()
    stored = sessions.credentials.load_session("alex")
    assert stored is not None
    assert "password" not in stored.lower()
    assert "secret123" in stored  # opaque session json lives in keyring
    assert sessions.store.session_state("alex") == "active"


def test_load_saved_session_roundtrip(sessions, store):
    store.set_session_state("bob", "active")
    sessions.credentials.store_session("bob", '{"cookies":{"sessionid":"zz"}}')
    ok = sessions.load_saved_session()
    assert ok is True
    assert sessions.username == "bob"
    # Simulate the imported settings providing a user identity.
    sessions.client.user_id = 123
    state = sessions.validate_session()
    assert state.logged_in is True
    assert state.status == "active"
    assert "sessionid" in sessions.credentials.load_session("bob")


def test_validate_marks_expired(sessions, store):
    store.set_session_state("alex", "active")
    sessions.username = "alex"
    sessions.client.user_id = 1  # session loaded, but Instagram rejects it
    sessions.client.invalid_session = True
    state = sessions.validate_session()
    assert state.logged_in is False
    assert state.status == "expired"
    assert store.session_state("alex") == "expired"


def test_validate_missing_when_no_session(sessions):
    state = sessions.validate_session()
    assert state.logged_in is False
    assert state.status == "missing"


def test_validate_rate_limit_raises(sessions):
    sessions.client.user_id = 1

    class _Throttled(FakeClient):
        def account_info(self):
            raise igx.PleaseWaitFewMinutes("too fast")

    sessions.client = _Throttled()
    sessions.client.user_id = 1
    with pytest.raises(RateLimited):
        sessions.validate_session()


def test_current_state_reflects_login(sessions):
    state = sessions.current_state()
    assert state.logged_in is False
    _fake_logged_in(sessions)
    sessions.username = "alex"
    state = sessions.current_state()
    assert state.logged_in is True
    assert state.status == "active"


def test_logout_clears_everything(sessions, store):
    _fake_logged_in(sessions)
    sessions.username = "alex"
    sessions._persist_session()
    assert sessions.credentials.load_session("alex") is not None
    sessions.logout()
    assert sessions.credentials.load_session("alex") is None
    assert store.session_state("alex") == "logged_out"
    assert sessions.client.user_id is None


def test_clear_session_for_unrelated_username_keeps_current(sessions, store):
    store.set_session_state("carol", "active")
    sessions.username = "carol"
    sessions.clear_session("dave")
    assert store.session_state("carol") == "active"
    sessions.clear_session("carol")
    assert store.session_state("carol") == "logged_out"