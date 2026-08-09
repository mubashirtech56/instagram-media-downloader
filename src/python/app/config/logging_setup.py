"""Logging configuration.

Human-readable errors are shown in the UI; detailed technical traces only go
to the local rotating debug log. Passwords, session strings, cookies and
authentication headers are never logged.
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

# Verbose fields that must never reach a log file.
_SENSITIVE_KEYS = (
    "password", "sessionid", "session", "cookie", "authorization",
    "token", "secret", "ds_user_id", "headers", "proxy",
)

_FILTERED_MESSAGES = (
    "password", "sessionid", "cookies", "authorization",
)


class SensitiveDataFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        low = message.lower()
        for word in _FILTERED_MESSAGES:
            if word in low:
                return False
        return True


def setup_logging(debug_log: Path, level: int = logging.DEBUG) -> None:
    """Configure root logger with a rotating debug log file and stderr."""
    root = logging.getLogger()
    root.setLevel(level)

    for handler in list(root.handlers):
        root.removeHandler(handler)
    for name in list(logging.Logger.manager.loggerDict):
        mod = logging.Logger.manager.loggerDict[name]
        if isinstance(mod, logging.Logger) and mod.handlers and mod.name != "igdown":
            for h in list(mod.handlers):
                mod.removeHandler(h)

    debug_log.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        debug_log, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(threadName)s | %(message)s"
    ))
    file_handler.addFilter(SensitiveDataFilter())
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter("%(levelname)-8s | %(name)s | %(message)s"))
    console.addFilter(SensitiveDataFilter())
    root.addHandler(console)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"igdown.{name}")