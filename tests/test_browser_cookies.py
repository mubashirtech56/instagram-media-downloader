"""Tests for browser cookie import: parsing, detection and decryption.

The Chromium path is exercised against fixture cookie databases encrypted with
the same ``os_crypt`` schemes the module decrypts (v10 AES-CBC / v11 AES-GCM),
so the tests are hermetic — no real keyring or browser is required.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from app.config.paths import paths as _unused_paths  # noqa: F401
from app.services import browser_cookies
from app.services.errors import CookieSourceError

# ---------------------------------------------------------------------------
# pasted-cookie parsing
# ---------------------------------------------------------------------------
PASTE_SEMICOLON = (
    'sessionid=abc.123DEF; csrftoken=xyz; ds_user_id=999; '
    'ig_did=00000000-0000-0000-0000-000000000000'
)
PASTE_NEWLINES = """sessionid=abc123
csrftoken=xyz
ds_user_id=999;
"""
NETSCAPE = """# Netscape HTTP Cookie File
.instagram.com\tTRUE\t/\tTRUE\t1939929600\tsessionid\tAbC.DEf123
.instagram.com\tTRUE\t/\tFALSE\t0\tcsrftoken\tqwerty
#HttpOnly_instagram.com\tTRUE\t/\tTRUE\t0\tds_user_id\t42
"""


def test_parse_semicolon():
    cookies = browser_cookies.parse_cookie_text(PASTE_SEMICOLON)
    assert cookies["sessionid"] == "abc.123DEF"
    assert cookies["csrftoken"] == "xyz"
    assert cookies["ds_user_id"] == "999"


def test_parse_newlines_and_messy_whitespace():
    text = "  sessionid=abc123 ;  csrftoken=xyz\n\n  mid=abc== ; something=else"
    cookies = browser_cookies.parse_cookie_text(text)
    assert cookies["sessionid"] == "abc123"
    assert cookies["csrftoken"] == "xyz"
    assert cookies["mid"] == "abc=="  # value containing '=' is preserved


def test_parse_netscape_format():
    cookies = browser_cookies.parse_cookie_text(NETSCAPE)
    assert cookies["sessionid"] == "AbC.DEf123"
    assert cookies["csrftoken"] == "qwerty"
    assert cookies["ds_user_id"] == "42"


def test_sessionid_from_cookies_case_insensitive():
    cookies = browser_cookies.parse_cookie_text(NETSCAPE)
    assert browser_cookies.sessionid_from_cookies(cookies) == "AbC.DEf123"
    assert browser_cookies.sessionid_from_cookies({}) is None


def test_extract_sessionid_from_text_raises_when_missing():
    with pytest.raises(CookieSourceError):
        browser_cookies.extract_sessionid_from_text("csrftoken=abc; ds_user_id=1")


def test_extract_sessionid_from_text_ok():
    assert browser_cookies.extract_sessionid_from_text(PASTE_SEMICOLON) == "abc.123DEF"


# ---------------------------------------------------------------------------
# browser profile detection
# ---------------------------------------------------------------------------
def _make_firefox_profile(home: Path) -> Path:
    moz = home / ".mozilla" / "firefox"
    profile = moz / "abc.default-release"
    profile.mkdir(parents=True, exist_ok=True)
    _write_cookie_plain(profile / "cookies.sqlite", "sessionid", "FIREFOX_SID_1")
    (moz / "profiles.ini").write_text(
        "[Profile0]\nName=default-release\nIsRelative=1\nPath=abc.default-release\n")
    return profile


def _make_chrome_profile(home: Path, browser: str = "chrome", scheme: str = "v10",
                         profile_name: str = "Default") -> tuple[Path, bytes | None]:
    base = {
        "chrome": home / ".config" / "google-chrome",
        "chromium": home / ".config" / "chromium",
        "brave": home / ".config" / "BraveSoftware" / "Brave-Browser",
    }[browser]
    profile_dir = base / profile_name
    profile_dir.mkdir(parents=True, exist_ok=True)

    if scheme == "v10":
        import os
        key = os.urandom(16)
        peanuts = hashlib.sha256(b"peanuts").digest()[:16]
        iv = b" " * 16
        blob = b"v10" + iv + _aes_cbc(b"CHROME_SID_1", key, iv)
        # the master key in Local State is wrapped with the peanuts-derived key
        master_blob = b"v10" + iv + _aes_cbc(key, peanuts, iv)
        (base / "Local State").write_text(json.dumps({
            "os_crypt": {"encrypted_key":
                         base64.b64encode(b"DPAPI" + master_blob).decode()}}))
        safe_key = None
    else:  # v11
        import os
        safe_key_saved = os.urandom(32)
        nonce = os.urandom(12)
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(safe_key_saved), modes.GCM(nonce)).encryptor()
        ct = enc.update(b"CHROME_SID_1") + enc.finalize()
        blob = b"v11" + nonce + ct + enc.tag
        safe_key = safe_key_saved
        (base / "Local State").write_text(json.dumps({"os_crypt": {}}))

    _write_cookie_encrypted(profile_dir / "Cookies", "sessionid", blob)
    return profile_dir, safe_key


def _write_cookie_plain(path: Path, name: str, value: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("DROP TABLE IF EXISTS cookies")
        con.execute("""CREATE TABLE cookies (host_key TEXT NOT NULL,
            name TEXT NOT NULL, value TEXT, path TEXT, expires_utc INTEGER,
            is_secure INTEGER, is_httponly INTEGER, last_access_utc INTEGER,
            has_expires INTEGER, is_persistent INTEGER, priority INTEGER,
            encrypted_value BLOB, samesite INTEGER, source_scheme INTEGER,
            source_port INTEGER, is_same_party INTEGER)""")
        con.execute("INSERT INTO cookies (host_key, name, value, path, encrypted_value) "
                    "VALUES (?, ?, ?, ?, NULL)",
                    (".instagram.com", name, value, "/"))
        con.commit()
    finally:
        con.close()


def _write_cookie_encrypted(path: Path, name: str, blob: bytes):
    con = sqlite3.connect(path)
    try:
        con.execute("DROP TABLE IF EXISTS cookies")
        con.execute("""CREATE TABLE cookies (host_key TEXT NOT NULL,
            name TEXT NOT NULL, value TEXT, path TEXT, expires_utc INTEGER,
            is_secure INTEGER, is_httponly INTEGER, last_access_utc INTEGER,
            has_expires INTEGER, is_persistent INTEGER, priority INTEGER,
            encrypted_value BLOB, samesite INTEGER, source_scheme INTEGER,
            source_port INTEGER, is_same_party INTEGER)""")
        con.execute("INSERT INTO cookies (host_key, name, value, path, encrypted_value) "
                    "VALUES (?, ?, '', ?, ?)",
                    (".instagram.com", name, "/", blob))
        con.commit()
    finally:
        con.close()


def _aes_cbc(data: bytes, key: bytes, iv: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    pad = 16 - len(data) % 16
    data = data + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return enc.update(data) + enc.finalize()


def test_detect_firefox_profile(monkeypatch, tmp_path):
    _make_firefox_profile(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    profiles = browser_cookies.detect_profiles()
    fxs = [p for p in profiles if p.browser == "firefox"]
    assert len(fxs) >= 1
    assert fxs[0].label.startswith("Firefox")
    assert fxs[0].cookie_path.is_file()
    assert browser_cookies.extract_sessionid(fxs[0]) == "FIREFOX_SID_1"


@pytest.mark.parametrize("browser", ["chrome", "chromium", "brave"])
def test_detect_chromium_and_decrypt_v10(monkeypatch, tmp_path, browser):
    _make_chrome_profile(tmp_path, browser=browser, scheme="v10")
    monkeypatch.setenv("HOME", str(tmp_path))
    profiles = browser_cookies.detect_profiles()
    hits = [p for p in profiles if p.browser == browser]
    assert len(hits) >= 1
    assert browser_cookies.extract_sessionid(hits[0]) == "CHROME_SID_1"


def test_chromium_v11_decrypt_uses_safe_storage_key(monkeypatch, tmp_path):
    _profile_dir, safe_key = _make_chrome_profile(tmp_path, browser="chrome", scheme="v11")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert safe_key is not None, "v11 fixture must carry its own key"
    monkeypatch.setenv("IGDOWN_OSCRYPT_KEY", safe_key.hex())
    profiles = browser_cookies.detect_profiles()
    hit = next(p for p in profiles if p.browser == "chrome")
    assert browser_cookies.extract_sessionid(hit) == "CHROME_SID_1"


def test_no_cookie_raises_friendly_error(monkeypatch, tmp_path):
    _make_firefox_profile(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    profile_dir = tmp_path / ".mozilla" / "firefox" / "abc.default-release"
    plain = sqlite3.connect(profile_dir / "cookies.sqlite")
    try:
        # wipe the sessionid row
        plain.execute("DELETE FROM cookies WHERE name='sessionid'")
        plain.commit()
    finally:
        plain.close()
    hits = [p for p in browser_cookies.detect_profiles() if p.browser == "firefox"]
    with pytest.raises(CookieSourceError) as exc:
        browser_cookies.extract_sessionid(hits[0])
    assert "No Instagram session cookie" in str(exc.value)


def test_encrypted_locked_db_raises(monkeypatch, tmp_path):
    moz = tmp_path / ".mozilla" / "firefox"
    profile = moz / "abc.default-release"
    profile.mkdir(parents=True)
    (profile / "cookies.sqlite").write_bytes(b"not a database at all")
    monkeypatch.setenv("HOME", str(tmp_path))
    hits = [p for p in browser_cookies.detect_profiles() if p.browser == "firefox"]
    with pytest.raises(CookieSourceError):
        browser_cookies.extract_sessionid(hits[0])


def test_extract_sessionid_from_file_txt(tmp_path):
    f = tmp_path / "cookies.txt"
    f.write_text("# Netscape HTTP Cookie File\n"
                 ".instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tFROMFILE\n")
    assert browser_cookies.extract_sessionid_from_file(f) == "FROMFILE"


# ---------------------------------------------------------------------------
# session manager integration (sessionid login)
# ---------------------------------------------------------------------------
def test_login_with_sessionid_accepts_cookie(store, monkeypatch):
    from app.auth.session_manager import SessionManager
    mgr = SessionManager(store, _fake_credentials())

    monkeypatch.setattr(mgr.client, "login_by_sessionid",
                        lambda sid: setattr(mgr.client, "_sid", sid) or True)
    monkeypatch.setattr(mgr.client, "account_info", lambda: None)
    monkeypatch.setattr(mgr.client, "username", "alex")

    state = mgr.login_with_sessionid("  sid123  ")
    assert state.logged_in is True
    assert state.username == "alex"
    assert getattr(mgr.client, "_sid", None) == "sid123"


def test_login_with_sessionid_rejects_after_validate(store, monkeypatch):
    from app.auth.session_manager import SessionManager
    import instagrapi.exceptions as igx
    from app.services.errors import AuthenticationError
    mgr = SessionManager(store, _fake_credentials())
    monkeypatch.setattr(mgr.client, "login_by_sessionid", lambda sid: True)

    def boom():
        raise igx.LoginRequired("expired")

    monkeypatch.setattr(mgr.client, "account_info", boom)
    with pytest.raises(AuthenticationError):
        mgr.login_with_sessionid("stale-sid")


def test_login_with_sessionid_requires_value(store):
    from app.auth.session_manager import SessionManager
    from app.services.errors import AuthenticationError
    mgr = SessionManager(store, _fake_credentials())
    with pytest.raises(AuthenticationError):
        mgr.login_with_sessionid("   ")


class _fake_credentials:
    def store_session(self, username, session):  # no-op keyring substitute
        pass

    def load_session(self, username):  # type: ignore[override]
        return None

    def delete_session(self, username):  # no-op
        pass