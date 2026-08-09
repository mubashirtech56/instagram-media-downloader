"""Facade for the native C++ performance module.

Prefers the compiled ``_igdown_core`` binding and falls back to pure-Python
implementations when the extension is not built (e.g. on machines without a
compiler). The Python fallbacks intentionally mirror the C++ behaviour so the
two are interchangeable.
"""

from __future__ import annotations

import logging
import pathlib
import re
import sys

logger = logging.getLogger(__name__)

_primitives: object = None
NATIVE_AVAILABLE = False
NATIVE_AVAILABLE = False

_native_dir = pathlib.Path(__file__).resolve().parent / "native"
if str(_native_dir) not in sys.path:
    sys.path.insert(0, str(_native_dir))

try:
    from _igdown_core import (  # type: ignore
        count_files,
        ensure_parent,
        exists,
        file_size,
        hash_bytes,
        hash_file_xxh64,
        list_files,
        mkdirs,
        move_file,
        remove_file,
        sanitize_filename,
        sanitize_username,
        truncate_filename,
    )

    _primitives = "cpp"
    NATIVE_AVAILABLE = True
    logger.debug("Using native C++ primitives (%s)", pathlib.Path(_native_dir))
except Exception:  # pragma: no cover - fallback path
    logger.debug("Native module unavailable; using Python fallbacks")
    _primitives = "python"

    def sanitize_filename(name: str) -> str:  # noqa: F811
        cleaned = []
        pending_space = False
        for ch in name:
            c = ord(ch)
            illegal = c < 0x20 or ch in '<>:"/\\|?*'
            replacement = ch in ' \t\r\n\f\v'
            if illegal:
                cleaned.append('_')
                pending_space = False
            elif replacement:
                pending_space = True
            else:
                if pending_space:
                    cleaned.append(' ')
                    pending_space = False
                cleaned.append(ch)
        if pending_space:
            cleaned.append(' ')
        text = ''.join(cleaned).strip(' .')
        if not text:
            text = "unnamed"
        if text in ('.', '..'):
            text = '_' + text
        base = text.split('.', 1)[0]
        reserved = {"CON", "PRN", "AUX", "NUL"} | {
            f"COM{i}" for i in range(1, 10)
        } | {f"LPT{i}" for i in range(1, 10)}
        if base.upper() in reserved:
            text = '_' + text
        return text

    def sanitize_username(username: str) -> str:  # noqa: F811
        out = re.sub(r'[^a-zA-Z0-9._]', '', username)
        out = re.sub(r'\.\.+', '.', out).strip('.')
        return out.lower() if out else "unknown"

    def truncate_filename(name: str, max_bytes: int = 255) -> str:  # noqa: F811
        if len(name) <= max_bytes:
            return name
        dot = name.rfind('.')
        if dot > 0 and 1 < len(name) - dot <= 8:
            ext = name[dot:]
            stem = name[:dot]
        else:
            ext = ''
            stem = name
        return stem[: max_bytes - len(ext)] + ext

    def mkdirs(path: str) -> bool:  # noqa: F811
        try:
            pathlib.Path(path).mkdir(parents=True, exist_ok=True)
            return pathlib.Path(path).is_dir()
        except OSError:
            return False

    def ensure_parent(file_path: str) -> bool:  # noqa: F811
        parent = pathlib.Path(file_path).parent
        if not str(parent):
            return True
        try:
            parent.mkdir(parents=True, exist_ok=True)
            return True
        except OSError:
            return False

    def file_size(path: str) -> int:  # noqa: F811
        try:
            return pathlib.Path(path).stat().st_size
        except OSError:
            return -1

    def exists(path: str) -> bool:  # noqa: F811
        return pathlib.Path(path).exists()

    def remove_file(path: str) -> bool:  # noqa: F811
        try:
            pathlib.Path(path).unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def move_file(src: str, dst: str, mkdir_dest_parent: bool = True) -> bool:  # noqa: F811
        s = pathlib.Path(src)
        d = pathlib.Path(dst)
        try:
            if mkdir_dest_parent:
                d.parent.mkdir(parents=True, exist_ok=True)
            s.replace(d)
            return True
        except OSError:
            return False

    def list_files(directory: str) -> tuple:  # noqa: F811
        try:
            names = [p.name for p in pathlib.Path(directory).iterdir()
                     if p.is_file()]
            return True, names
        except OSError:
            return False, []

    def count_files(directory: str) -> int:  # noqa: F811
        try:
            return sum(1 for p in pathlib.Path(directory).iterdir() if p.is_file())
        except OSError:
            return -1

    def hash_bytes(data: str) -> str:  # noqa: F811
        h = 0x811C9DC5
        for b in data.encode("utf-8", "surrogatepass"):
            h ^= b
            h = (h * 0x01000193) & 0xFFFFFFFFFFFFFFFF
        return f"{h:016x}"

    def hash_file_xxh64(path: str) -> str:  # noqa: F811
        try:
            with open(path, "rb") as fh:
                return hash_bytes(fh.read())
        except OSError:
            return ""


def available() -> str:
    """Return 'cpp' when native bindings are in use, else 'python'."""
    return _primitives


__all__ = [
    "available", "NATIVE_AVAILABLE",
    "sanitize_filename", "sanitize_username", "truncate_filename",
    "mkdirs", "ensure_parent", "exists", "file_size", "remove_file",
    "move_file", "list_files", "count_files", "hash_bytes", "hash_file_xxh64",
]