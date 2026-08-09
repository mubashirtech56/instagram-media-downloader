"""Application bootstrap: wires paths, database, auth and UI together."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from app.auth.credentials import CredentialStore
from app.auth.session_manager import SessionManager
from app.config.logging_setup import setup_logging
from app.config.paths import paths
from app.config.settings import SettingsStore
from app.database.db import Database, Store
from app.ui.main_window import MainWindow


def build_application(argv: list[str] | None = None):
    """Create and configure the QApplication and main window."""
    setup_logging(paths.debug_log)
    paths.ensure()

    db = Database(paths.db_file)
    try:
        db.migrate()
    except Exception:
        pass

    store = Store(db)
    settings_store = SettingsStore(paths.settings_file)
    credentials = CredentialStore()
    sessions = SessionManager(store, credentials)

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Image Instagram Profile Downloader")
    app.setOrganizationName("igdown")

    window = MainWindow(app, paths, db, store, sessions, credentials,
                        settings_store)
    return app, window


def run(argv: list[str] | None = None) -> int:
    app, window = build_application(argv)
    window.show()
    window.startup()
    exit_code = app.exec()
    window.shutdown()
    return exit_code