"""STORIES tab: available stories for the loaded profile."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
    QWidget,
)

from app.config.logging_setup import get_logger
from app.database.db import Store
from app.services.thumbnail import ThumbnailService
from app.ui.widgets.media_grid import MediaGridView, MediaListModel

logger = get_logger("ui.stories")

FILTER_LABELS = {
    "all": "Pictures + Videos",
    "pictures": "Pictures Only",
    "videos": "Videos Only",
}


class StoriesTab(QWidget):
    def __init__(self, store: Store, thumbnails: ThumbnailService, parent=None):
        super().__init__(parent)
        self.store = store
        self.thumbnails = thumbnails
        self.username: str | None = None
        self.model = MediaListModel(thumbnails, kind="story")
        self._build()
        self.grid.setModel(self.model)

    def set_theme(self, dark: bool) -> None:
        self.grid.delegate.setTheme(dark)
        self.grid.viewport().update()

    def _build(self) -> None:
        self.grid = MediaGridView(self.model)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        controls = QHBoxLayout()
        self.filter_combo = QComboBox()
        for key, label in FILTER_LABELS.items():
            self.filter_combo.addItem(label, key)
        self.filter_combo.setCurrentIndex(0)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        self.download_btn = QPushButton("Download All")

        controls.addWidget(self.filter_combo)
        controls.addWidget(self.summary_label, 1)
        controls.addWidget(self.download_btn)
        layout.addLayout(controls)
        layout.addWidget(self.grid, 1)

        self.status_label = QLabel("Stories are only shown for profiles your authenticated "
                                   "account is legitimately allowed to view.")
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        self.filter_combo.currentIndexChanged.connect(self._on_filter)

    # ---- external API ---------------------------------------------------------------
    def set_username(self, username: str | None, auto_scan: bool = True) -> None:
        self.username = username
        self.model.username = username or ""
        self.refresh()
        if username and auto_scan:
            self.status_label.setText(f"Scanning stories for @{username}…")

    def refresh(self) -> None:
        if not self.username:
            self.model.clear()
            self._update_summary()
            return
        rows = self.store.get_stories(self.username, self.model.filter())
        self.model.set_rows([dict(r) for r in rows])
        self._update_summary()

    def _update_summary(self) -> None:
        if not self.username:
            self.summary_label.setText("—")
            return
        count = self.store.count_stories(self.username, self.model.filter())
        self.summary_label.setText(f"@{self.username} · {count} stories")

    def _on_filter(self, index: int) -> None:
        key = self.filter_combo.itemData(index)
        self.model.set_filter(key)
        self.refresh()

    def set_stories_dispatched(self, result_count: int) -> None:
        if not self.username:
            return
        self.status_label.setText(f"Story scan complete ({result_count} stories).")
        self.refresh()

    def on_download_task(self, snapshot: dict) -> None:
        media_id = str(snapshot.get("media_id") or "")
        if not media_id:
            return
        self.model.update_status(media_id, snapshot.get("status", ""),
                                 snapshot.get("filename", ""))
        self._update_summary()

    def current_filter(self) -> str:
        return self.filter_combo.currentData()

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, "Stories", message)

    def clear(self) -> None:
        self.username = None
        self.model.clear()
        self._update_summary()