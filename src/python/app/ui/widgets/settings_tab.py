"""SETTINGS tab: preferences, authentication and dependency status."""

from __future__ import annotations

import shutil
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from app import native
from app.auth.credentials import CredentialStore
from app.auth.session_manager import SessionManager
from app.config.logging_setup import get_logger
from app.config.paths import Paths
from app.config.settings import MEDIA_FILTERS, Settings, SettingsStore
from app.services import browser_cookies
from app.services.errors import CookieSourceError
from app.services.thumbnail import ThumbnailService
from app.workers.downloader import DownloadManager
from app.workers.instagram_worker import InstagramWorker

logger = get_logger("ui.settings")

MEDIA_LABELS = {
    "all": "Pictures + Videos",
    "pictures": "Pictures Only",
    "videos": "Videos Only",
}
THEME_LABELS = {"system": "System", "dark": "Dark", "light": "Light"}


class SettingsTab(QWidget):
    def __init__(self, settings_store: SettingsStore, paths: Paths,
                 manager: DownloadManager, thumbnails: ThumbnailService,
                 sessions: SessionManager, credentials: CredentialStore,
                 insta_worker: InstagramWorker, parent=None):
        super().__init__(parent)
        self.settings_store = settings_store
        self.paths = paths
        self.manager = manager
        self.thumbnails = thumbnails
        self.sessions = sessions
        self.credentials = credentials
        self.insta_worker = insta_worker
        self.settings = settings_store.load()
        self._build()
        self._apply_settings_to_ui()
        self._refresh_dependencies()

    # ---- UI ---------------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(14)

        # ---- Cookie session group ----
        auth = QGroupBox("Instagram Session")
        auth_v = QVBoxLayout(auth)
        self.auth_status = QLabel("Checking session…")
        self.auth_status.setObjectName("muted")
        self.auth_status.setWordWrap(True)
        auth_v.addWidget(self.auth_status)

        file_row = QHBoxLayout()
        self.cookies_file_edit = QLineEdit()
        self.cookies_file_edit.setReadOnly(True)
        self.cookies_file_edit.setPlaceholderText("Pick your cookies .txt file (e.g. www.instagram.com_cookies.txt)")
        self.cookies_browse_btn = QPushButton("Open cookies file…")
        self.cookies_browse_btn.setObjectName("secondary")
        file_row.addWidget(self.cookies_file_edit, 1)
        file_row.addWidget(self.cookies_browse_btn)
        auth_v.addLayout(file_row)

        auth_row = QHBoxLayout()
        self.load_btn = QPushButton("Load Cookies & Validate")
        self.load_btn.setObjectName("primary")
        self.validate_btn = QPushButton("Validate Session Again")
        self.validate_btn.setObjectName("secondary")
        self.logout_btn = QPushButton("Clear Session & Log Out")
        self.logout_btn.setObjectName("danger")
        auth_row.addWidget(self.load_btn)
        auth_row.addWidget(self.validate_btn)
        auth_row.addWidget(self.logout_btn)
        auth_v.addLayout(auth_row)
        note = QLabel("Cookies only — the .txt file is read, the Instagram sessionid is taken from it "
                      "and validated immediately. On success the session is saved as a plain "
                      ".session.txt file beside the app; no password is ever involved.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        auth_v.addWidget(note)
        layout.addWidget(auth)

        # ---- Usage group ----
        usage = QGroupBox("Downloads")
        form = QFormLayout(usage)
        self.dir_edit = QLineEdit()
        self.dir_edit.setReadOnly(True)
        self.browse_btn = QPushButton("Browse…")
        dir_row = QHBoxLayout()
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(self.browse_btn)
        form.addRow("Download directory", dir_row)

        self.concurrent = QSpinBox()
        self.concurrent.setRange(1, 16)
        form.addRow("Maximum simultaneous downloads", self.concurrent)

        self.template_edit = QLineEdit()
        self.template_edit.setPlaceholderText("{date}_{seq}_{kind}.{ext}")
        form.addRow("Filename template", self.template_edit)
        hint = QLabel("Placeholders: {username} {date} {seq} {kind} {media_id} {ext}")
        hint.setObjectName("muted")
        form.addRow("", hint)

        self.username_folders = QCheckBox(
            "Create a folder per username (Posts/stories/picture subfolders)")
        self.username_folders.setChecked(True)
        form.addRow("", self.username_folders)

        self.filter_combo = QComboBox()
        for key, label in MEDIA_LABELS.items():
            self.filter_combo.addItem(label, key)
        form.addRow("Default media filter", self.filter_combo)
        layout.addWidget(usage)

        # ---- Appearance group ----
        app_theme = QGroupBox("Appearance")
        theme_form = QFormLayout(app_theme)
        self.theme_combo = QComboBox()
        for key, label in THEME_LABELS.items():
            self.theme_combo.addItem(label, key)
        theme_form.addRow("Theme", self.theme_combo)
        layout.addWidget(app_theme)

        # ---- Maintenance group ----
        maintenance = QGroupBox("Maintenance")
        maint = QHBoxLayout()
        state = QVBoxLayout()
        self.dep_label = QLabel("")
        self.dep_label.setObjectName("muted")
        self.dep_label.setWordWrap(True)
        self.dep_refresh_btn = QPushButton("Refresh Status")
        self.dep_refresh_btn.setObjectName("secondary")
        state.addWidget(self.dep_label)
        state.addWidget(self.dep_refresh_btn)
        maint.addLayout(state, 1)

        actions = QVBoxLayout()
        self.clear_cache_btn = QPushButton("Clear Thumbnail Cache")
        self.clear_cache_btn.setObjectName("secondary")
        self.clear_hist_btn = QPushButton("Clear Download History")
        self.clear_hist_btn.setObjectName("secondary")
        self.save_btn = QPushButton("Save Settings")
        actions.addWidget(self.save_btn)
        actions.addWidget(self.clear_cache_btn)
        actions.addWidget(self.clear_hist_btn)
        maint.addLayout(actions)
        layout.addWidget(maintenance)

        layout.addStretch(1)
        scroll.setWidget(container)
        root.addWidget(scroll)

        # ---- connections ----
        self.save_btn.clicked.connect(self.save_settings)
        self.browse_btn.clicked.connect(self._browse)
        self.validate_btn.clicked.connect(self._validate)
        self.logout_btn.clicked.connect(self._logout)
        self.cookies_browse_btn.clicked.connect(self._browse_cookies_file)
        self.load_btn.clicked.connect(self._load_cookies_and_validate)
        self.dep_refresh_btn.clicked.connect(self._refresh_dependencies)
        self.clear_cache_btn.clicked.connect(self._clear_cache)
        self.clear_hist_btn.clicked.connect(self._clear_history)
        self.insta_worker.authFailed.connect(self._on_auth_failed)

    def _apply_settings_to_ui(self) -> None:
        self.dir_edit.setText(str(self.paths.downloads_root))
        self.concurrent.setValue(self.settings.max_concurrent_downloads)
        self.template_edit.setText(self.settings.filename_template)
        self.username_folders.setChecked(self.settings.create_username_folders)
        if self.settings.cookies_file:
            self.cookies_file_edit.setText(self.settings.cookies_file)
        idx = self.filter_combo.findData(self.settings.media_filter)
        self.filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        theme = self.settings.theme
        tidx = self.theme_combo.findData(theme)
        self.theme_combo.setCurrentIndex(tidx if tidx >= 0 else 1)

    # ---- settings persistence ----------------------------------------------------------
    def save_settings(self) -> None:
        s = self.settings
        s.max_concurrent_downloads = self.concurrent.value()
        s.filename_template = self.template_edit.text().strip() or "{date}_{seq}_{kind}.{ext}"
        s.create_username_folders = self.username_folders.isChecked()
        s.media_filter = self.filter_combo.currentData()
        if self.theme_combo.currentData() in ("dark", "light"):
            s.theme = self.theme_combo.currentData()
        self.settings_store.save(s)
        self.paths.set_downloads_root(self.paths.downloads_root)
        self.manager.reconfigure(s.max_concurrent_downloads)
        self.manager.filename_template = s.filename_template
        self.dir_edit.setText(str(self.paths.downloads_root))
        QMessageBox.information(self, "Settings", "Settings saved.")

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose download directory",
                                                self.dir_edit.text())
        if path:
            self.paths.set_downloads_root(path)
            self.dir_edit.setText(path)
            self.settings.download_dir = path
            self.settings_store.save(self.settings)

    # ---- session management --------------------------------------------------------
    def _validate(self) -> None:
        self.auth_status.setText("Validating session…")
        self.insta_worker.validate_session()

    def _logout(self) -> None:
        self.insta_worker.logout()

    # ---- cookies .txt file login ----------------------------------------------------
    def _browse_cookies_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open cookies file", "",
            "Cookies (.txt) files (*.txt *.cookies.txt);;Cookie databases (*.sqlite *.db);;All files (*)")
        if not path:
            return
        self.cookies_file_edit.setText(path)
        self.settings.cookies_file = path
        self.settings_store.save(self.settings)

    def _load_cookies_and_validate(self) -> None:
        path = self.cookies_file_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Load cookies",
                                "Open a cookies .txt file first (Settings).")
            return
        self.load_btn.setEnabled(False)
        self.auth_status.setText("Reading cookies and validating session…")
        try:
            sessionid = browser_cookies.extract_sessionid_from_file(path)
        except CookieSourceError as exc:
            self.load_btn.setEnabled(True)
            QMessageBox.warning(self, "Load cookies", exc.user_message)
            self.auth_status.setText("Not logged in.")
            return
        self.insta_worker.login_with_sessionid(sessionid)

    def _on_auth_failed(self, message: str) -> None:
        self.auth_status.setText(message)
        self.load_btn.setEnabled(True)

    def on_auth_state(self, state: dict) -> None:
        status = state.get("status", "unknown")
        username = state.get("username")
        if status == "missing":
            text = "Not logged in."
        elif status == "active":
            text = f"Logged in as @{username} (session active)."
        elif status == "expired":
            text = f"Session for @{username} expired — load the cookies .txt file again."
        elif status == "challenge":
            text = "Security check required — complete it in the Instagram app, then log in."
        else:
            text = "Not logged in."
        self.auth_status.setText(text)
        self.load_btn.setEnabled(True)
        self._refresh_dependencies()

    # ---- maintenance -------------------------------------------------------------------
    def _clear_cache(self) -> None:
        self.thumbnails.clear_cache()
        QMessageBox.information(self, "Cache", "Thumbnail cache cleared.")

    def _clear_history(self) -> None:
        self.manager.store.clear_download_history()
        self.manager.cancel_all()
        QMessageBox.information(self, "History", "Download history cleared.")

    def _refresh_dependencies(self) -> None:
        native_status = "C++ module loaded" if native.NATIVE_AVAILABLE \
            else f"Python fallback (module not built) — primitives: {native.available()}"
        ffmpeg = _find_ffmpeg()
        ffmpeg_status = f"{ffmpeg}" if ffmpeg else "not found (optional, only used when remuxing is required)"
        instagrapi_status = "OK"
        try:
            import instagrapi  # noqa
        except ImportError:
            instagrapi_status = "MISSING — install instagrapi"
        sessions_dir = self.paths.data_dir / "sessions"
        self.dep_label.setText(
            f"Native module: {native_status}\n"
            f"instagrapi: {instagrapi_status}\n"
            f"FFmpeg: {ffmpeg_status}\n"
            f"Session files: {sessions_dir}\n"
            f"Data dir: {self.paths.data_dir}")


def _find_ffmpeg() -> str | None:
    path = shutil.which("ffmpeg")
    if not path:
        return None
    try:
        out = subprocess.run([path, "-version"], capture_output=True, timeout=5,
                             text=True)
        first = (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else ""
        return first[:80] if first else path
    except Exception:
        return path