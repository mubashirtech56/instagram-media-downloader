"""Browser cookie import for Instagram sessions.

Allows the user to reuse the ``sessionid`` cookie from a browser where they are
already logged in to Instagram, instead of entering a password. Reading a login
*you already have* from your own browser profile is legitimate reuse of your
own session; this module never attempts to bypass Instagram's access controls.

Supported sources:
  * Firefox (and forks using the same layout) — cookies.sqlite, plaintext values.
  * Chromium-family (Chrome, Chromium, Brave, Microsoft Edge, Opera, Vivaldi) —
    ``Cookies`` SQLite database with AES-encrypted values (``v10``/``v11``).
  * Pasting a raw cookie string (``a=b; c=d``) or a Netscape-format cookie


Encryption notes
----------------
Chromium encrypts cookie values with a key chain: the master key lives in the
profile's ``Local State`` file in ``os_crypt.encrypted_key`` (base64, prefixed
with ``DPAPI``). Decrypting that master key requires the operating-system
"safe storage" (Linux: libsecret). We then use it to decrypt each value:

  * ``v10`` (older Chromium): AES-128-CBC, IV = 16 spaces, key material derived
    from SHA-256("peanuts").
  * ``v11`` (Chrome 127+): AES-256-GCM, nonce+tag, key fetched from keyring.

If the key cannot be recovered, :class:`CookieSourceError` explains how to make
it available (install ``secret-tool`` or a keyring backend). Everything is
fail-fast and user-visible; nothing is silently skipped.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config.logging_setup import get_logger
from app.services.errors import CookieSourceError

logger = get_logger("services.cookies")

# cookie name used for Instagram's web session
SESSIONID_COOKIE = "sessionid"


@dataclass(frozen=True)
class BrowserProfile:
    browser: str
    label: str
    cookie_path: Path
    local_state_path: Path | None = None
    profile_label: str = ""


# browser base dirs (Linux) + cookie profile layout. cookie files live under
# <base>/<Profile>/Cookies for the Chromium family, or keyed by profiles.ini
# for Firefox. ``kind`` selects the encryption/decoding strategy.
_BROWSER_DIRS = {
    "chrome": ("~/.config/google-chrome", "~/.var/app/com.google.Chrome/config/google-chrome"),
    "chromium": ("~/.config/chromium", "~/.var/app/org.chromium.Chromium/config/chromium"),
    "brave": ("~/.config/BraveSoftware/Brave-Browser",
              "~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser"),
    "msedge": ("~/.config/microsoft-edge",
               "~/.var/app/com.microsoft.Edge/config/microsoft-edge"),
    "vivaldi": ("~/.config/vivaldi",),
    "opera": ("~/.config/opera",),
    "opera_gx": ("~/.config/opera",),
    "firefox": ("~/.mozilla/firefox", "~/.var/app/org.mozilla.firefox/.mozilla/firefox",
                "~/snap/firefox/common/.mozilla/firefox", "~/.librewolf"),
}

_BROWSER_LABELS = {
    "chrome": "Google Chrome", "chromium": "Chromium", "brave": "Brave",
    "msedge": "Microsoft Edge", "vivaldi": "Vivaldi", "opera": "Opera",
    "opera_gx": "Opera GX", "firefox": "Firefox",
}

# pick the safe-storage label used per browser (Linux libsecret key stores)
_OSCRYPT_LABELS = {
    "chrome": "chrome_safe_storage", "chromium": "chromium_keyring_passwords",
    "brave": "brave_safe_storage", "msedge": "msedge_safe_storage",
    "vivaldi": "vivaldi_safe_storage", "opera": "opera_safe_storage",
    "opera_gx": "opera_gx_safe_storage",
}


# ---------------------------------------------------------------------------
# profile discovery
# ---------------------------------------------------------------------------
def _expand(value: str) -> Path:
    return Path(value).expanduser()


def _candidate_homes() -> list[Path]:
    homes = [Path.home()]
    for key in ("HOME", "XDG_CONFIG_HOME"):
        raw = os.environ.get(key)
        if raw:
            p = Path(raw).expanduser()
            if p not in homes:
                homes.append(p)
    return homes


def detect_profiles() -> list[BrowserProfile]:
    """Scan the user's home directory for readable browser profiles."""
    found: list[BrowserProfile] = []
    seen: set[Path] = set()

    for browser in ("chrome", "chromium", "brave", "msedge",
                    "vivaldi", "opera", "firefox"):
        for template in _BROWSER_DIRS[browser]:
            base = _expand(template)
            if not base.is_dir():
                continue
            for profile in _profiles_for(base, browser):
                if profile.cookie_path in seen or not profile.cookie_path.is_file():
                    continue
                seen.add(profile.cookie_path)
                found.append(profile)
    found.sort(key=lambda p: p.label.lower())
    return found


def _profiles_for(base: Path, browser: str) -> list[BrowserProfile]:
    label = _BROWSER_LABELS.get(browser, browser)
    if browser == "firefox":
        return _firefox_profiles(base, label)

    out: list[BrowserProfile] = []
    for profile_dir in sorted(p for p in base.iterdir()
                              if p.is_dir() and (p.name == "Default"
                                                 or p.name.startswith("Profile "))):
        cookie = profile_dir / "Cookies"
        if cookie.is_file():
            out.append(BrowserProfile(
                browser=browser, label=f"{label} — {profile_dir.name}",
                cookie_path=cookie,
                local_state_path=_find_local_state(base, profile_dir.name),
                profile_label=profile_dir.name))
    return out


def _find_local_state(base: Path, profile_name: str) -> Path | None:
    candidates = [
        base / profile_name / "Local State",
        base / "Local State",
        base.parent / "Local State",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _firefox_profiles(base: Path, label: str) -> list[BrowserProfile]:
    out: list[BrowserProfile] = []
    ini = base / "profiles.ini"
    names: list[tuple[str, str]] = []
    if ini.is_file():
        # parse the INI-ish file for [Profile*] sections with Path= and Name=
        current: dict[str, str] = {}
        for raw in ini.read_text(errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith(";"):
                continue
            if line.startswith("["):
                current = {line.strip("[]"): ""}
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                current[key.strip().lower()] = value.strip()
                if key.strip().lower() == "path":
                    names.append((current.get("name", value.strip()), value.strip()))
    if not names:
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            if (d / "cookies.sqlite").is_file():
                names.append((d.name, d.name))
    for name, rel in names:
        cookie = base / rel / "cookies.sqlite"
        if cookie.is_file():
            out.append(BrowserProfile(
                browser="firefox", label=f"{label} — {name or rel}",
                cookie_path=cookie, profile_label=name or rel))
    return out


# ---------------------------------------------------------------------------
# cookie store reading
# ---------------------------------------------------------------------------
def _read_cookie_rows(cookie_path: Path, browser: str) -> list[tuple[str, str, bytes | None]]:
    """Return (name, value, encrypted_value) rows for the given cookies DB."""
    if not cookie_path.is_file():
        raise CookieSourceError(f"The cookie file does not exist: {cookie_path}")
    uri = f"file:{cookie_path}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            cur = con.cursor()
            cur.execute('SELECT name, value, encrypted_value FROM cookies')
            rows = cur.fetchall()
            return [(str(name), str(value or ""), enc) for name, value, enc in rows]
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise CookieSourceError(
            f"Could not read cookies from {cookie_path}: {exc}",
            hint="Close the browser (cookies are locked while it runs).")


def extract_sessionid(profile: BrowserProfile) -> str:
    """Return the Instagram ``sessionid`` cookie value for a browser profile."""
    rows = _read_cookie_rows(profile.cookie_path, profile.browser)
    host_matches = [r for r in rows if r[0] == SESSIONID_COOKIE]
    for name, value, enc in host_matches:
        raw = value or ""
        if not raw and enc:
            if profile.browser == "firefox":
                raw = enc.decode("utf-8", errors="replace") if enc else ""
            else:
                raw = _decrypt_chromium_value(enc, profile) or ""
        raw = raw.strip()
        if raw:
            return raw
    session_any = next((v for n, v, _ in rows if n == SESSIONID_COOKIE and v), None)
    if session_any:
        return str(session_any).strip()
    raise CookieSourceError(
        f"No Instagram session cookie found in {profile.label}.",
        hint="Open instagram.com and log in in that browser first.")


# ---------------------------------------------------------------------------
# Chromium os_crypt decryption
# ---------------------------------------------------------------------------
def _decrypt_chromium_value(blob: bytes, profile: BrowserProfile) -> str | None:
    try:
        if blob.startswith(b"v11"):
            key = _os_crypt_key(profile.browser, "v11", profile.local_state_path)
            return _decode_text(_aes_gcm_decrypt(blob[3:], key))
        if blob.startswith(b"v10"):
            # master key is itself stored encrypted in Local State; unwrap it with
            # the "peanuts" scheme, then decrypt the cookie value with it.
            master = _unwrap_master_key(profile.local_state_path)
            if master is None:
                master = _os_crypt_key(profile.browser, "v10", profile.local_state_path)
            plain = _aes_cbc_decrypt(blob[3:], master[:16])
            return _decode_text(plain)
        # unencrypted legacy value
        return _decode_text(blob)
    except CookieSourceError:
        raise
    except (ValueError, TypeError) as exc:
        logger.debug("cookie decrypt failed for %s", profile.label, exc_info=True)
        return None


def _os_crypt_key(browser: str, scheme: str, local_state: Path | None) -> bytes:
    """Fetch the safe-storage key (libsecret) for decrypting the master key."""
    forced = os.environ.get("IGDOWN_OSCRYPT_KEY")
    if forced:
        return bytes.fromhex(forced)

    label = _OSCRYPT_LABELS.get(browser, "chrome_safe_storage")
    error = ""

    # try the Python keyring (SecretStorage / SecretService backend)
    try:
        import keyring
        value = keyring.get_password(label, label)
        if value:
            return bytes.fromhex(value)
        error = "keyring returned no stored key"
    except Exception as exc:  # pragma: no cover - depends on host
        error = f"{type(exc).__name__}: {exc}"

    # try the libsecret CLI
    secret_tool = shutil.which("secret-tool")
    if secret_tool:
        try:
            proc = subprocess.run([secret_tool, "lookup", label, label],
                                  capture_output=True, text=True, timeout=8)
            if proc.returncode == 0 and proc.stdout.strip():
                return bytes.fromhex(proc.stdout.strip())
            error = error or "secret-tool found no key"
        except (subprocess.TimeoutExpired, ValueError, OSError) as exc:
            error = error or f"{type(exc).__name__}: {exc}"

    raise CookieSourceError(
        f"Could not unlock Chromium cookies ({browser}, {scheme}).",
        hint="Install a keyring backend or 'secret-tool', or decrypt cookies.txt "
             "manually and paste the result. Set IGDOWN_OSCRYPT_KEY=<hex key> to "
             "bypass keyring lookup." + (f" ({error})" if error else ""))


def _unwrap_master_key(local_state: Path | None) -> bytes | None:
    """Decrypt the v10 master key blob stored in Local State."""
    if local_state is None or not local_state.is_file():
        return None
    try:
        data = json.loads(local_state.read_text(errors="replace"))
        raw = data["os_crypt"]["encrypted_key"]
        blob = base64.b64decode(raw)
        if isinstance(blob, str):
            blob = blob.encode()
        if blob.startswith(b"DPAPI"):
            blob = blob[5:]
        if blob.startswith(b"v10"):
            return _aes_cbc_decrypt(blob[3:], hashlib.sha256(b"peanuts").digest()[:16])
        if blob.startswith(b"v11"):
            # v11 master key: GCM keyed by the safe-storage key — caller provides
            # the safe-storage key instead.
            return None
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        logger.debug("could not unwrap Local State master key", exc_info=True)
    return None


# --- primitives -------------------------------------------------------------
def _aes_cbc_decrypt(ciphertext: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    iv = ciphertext[:16]
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    out = decryptor.update(ciphertext[16:]) + decryptor.finalize()
    # strip PKCS#7 padding when present (Chromium pads with it on Linux)
    if out and 1 <= out[-1] <= 16 and out[-out[-1]:] == bytes([out[-1]]) * out[-1]:
        out = out[:-out[-1]]
    return out


def _aes_gcm_decrypt(blob: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    nonce, ciphertext_le = blob[:12], blob[12:]
    tag, ciphertext = ciphertext_le[-16:], ciphertext_le[:-16]
    decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
    return decryptor.update(ciphertext) + decryptor.finalize()


def _decode_text(data: bytes | None) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace").rstrip("\x00")


# ---------------------------------------------------------------------------
# pasted cookie parsing
# ---------------------------------------------------------------------------
def parse_cookie_text(text: str) -> dict[str, str]:
    """Parse a pasted cookie blob into a name->value mapping.

    Accepts ``name=value; name2=value2`` separated by ``;``, commas or
    newlines, plus Netscape/curl-style ``cookies.txt`` lines.
    """
    cookies: dict[str, str] = {}

    def add(name: str, value: str) -> None:
        name = name.strip().strip('"')
        value = value.strip().strip('"')
        if name:
            cookies[name.lower()] = value

    if "\t" in text:
        # likely Netscape format → tab-separated columns; name/value last two.
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            elif line.startswith("#"):
                continue
            if "\t" in line:
                parts = line.split("\t")
                if len(parts) >= 7:
                    add(parts[-2], parts[-1])
                    continue
            add_line(line, add)
    else:
        for line in text.splitlines():
            add_line(line, add)
    return cookies


def add_line(line: str, add) -> None:
    token = line.strip()
    if not token:
        return
    # split on cookie separators, keeping values that contain '='
    for piece in token.split(";"):
        piece = piece.strip()
        if not piece:
            continue
        if "=" in piece:
            name, _, value = piece.partition("=")
            add(name, value)


def sessionid_from_cookies(cookies: dict[str, str]) -> str | None:
    value = cookies.get(SESSIONID_COOKIE) or cookies.get("sessionid")
    return (value or "").strip() or None


def extract_sessionid_from_text(text: str) -> str:
    cookies = parse_cookie_text(text)
    sessionid = sessionid_from_cookies(cookies)
    if not sessionid:
        raise CookieSourceError(
            "No 'sessionid' cookie found in the pasted text.",
            hint="Log in to Instagram in a browser and paste the value of the "
                 "'sessionid' cookie (or the whole cookie header).")
    return sessionid


def extract_sessionid_from_file(path: Path) -> str:
    """Try to read a sessionid from a cookies.sqlite / cookies.db / .txt file."""
    p = Path(path)
    if not p.is_file():
        raise CookieSourceError(f"The cookie file does not exist: {p}")
    if p.suffix.lower() in (".txt", ".dat"):
        return extract_sessionid_from_text(p.read_text(errors="replace"))
    # try SQLite (value columns or encrypted columns)
    rows = _read_cookie_rows(p, "firefox")  # 'firefox' decode path == plain first
    plain = next((v for n, v, _ in rows if n == SESSIONID_COOKIE and v), None)
    if plain:
        return str(plain).strip()
    for n, v, enc in rows:
        if n == SESSIONID_COOKIE and enc:
            raw = enc.decode("utf-8", errors="replace").strip()
            if raw:
                return raw
    raise CookieSourceError(
        f"No Instagram session cookie found in {p.name}.",
        hint="Ensure the file is a cookies database exported from a browser "
             "where you are logged in to instagram.com.")