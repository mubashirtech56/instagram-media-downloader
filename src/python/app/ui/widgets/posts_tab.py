"""POSTS tab: media grid with filters and download controls."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
    QWidget,
)

from app.config.logging_setup import get_logger
from app.database.db import Store
from app.services.thumbnail import ThumbnailService
from app.ui.widgets.media_grid import MediaGridView, MediaListModel

logger = get_logger("ui.posts")

FILTER_LABELS = {
    "all": "Pictures + Videos",
    "pictures": "Pictures Only",
    "videos": "Videos Only",
}


class PostsTab(QWidget):
    def __init__(self, store: Store, thumbnails: ThumbnailService, parent=None):
        super().__init__(parent)
        self.store = store
        self.thumbnails = thumbnails
        self.username: str | None = None
        self.model = MediaListModel(thumbnails, kind="post")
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

        self.btn_pause = QPushButton("Pause")
        self.btn_pause.setObjectName("secondary")
        self.btn_resume = QPushButton("Resume")
        self.btn_resume.setObjectName("secondary")
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("danger")
        self.btn_all = QPushButton("Download All")
        self.btn_new = QPushButton("Download New")
        self.btn_all.setStyleSheet("padding: 6px 18px;")
        self.btn_all.setProperty("class", "primary")

        controls.addWidget(self.filter_combo)
        controls.addWidget(self.summary_label, 1)
        controls.addWidget(self.btn_pause)
        controls.addWidget(self.btn_resume)
        controls.addWidget(self.btn_cancel)
        controls.addWidget(self.btn_new)
        controls.addWidget(self.btn_all)
        layout.addLayout(controls)
        layout.addWidget(self.grid, 1)

        self.status_label = QLabel("No profile loaded. Fetch a profile from the HOME tab.")
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        self.filter_combo.currentIndexChanged.connect(self._on_filter)

    # ---- external API ---------------------------------------------------------------
    def set_username(self, username: str | None, auto_load: bool = True) -> None:
        self.username = username
        self.model.username = username or ""
        self.refresh()
        if username and auto_load:
            self.status_label.setText(f"Waiting for media list for @{username}…")

    def auto_populate(self, username: str) -> None:
        if self.username == username:
            self.refresh()

    def refresh(self) -> None:
        if not self.username:
            self.model.clear()
            self._update_summary()
            return
        rows = self.store.get_media(self.username, self.model.filter())
        self.model.set_rows([dict(r) for r in rows])
        self._update_summary()

    def _update_summary(self) -> None:
        if not self.username:
            self.summary_label.setText("—")
            return
        ft = self._current_filter_db()
        total = self.store.count_media(self.username, ft)
        self.summary_label.setText(f"@{self.username} · {total} media")

    def _current_filter_db(self) -> str:
        return self.model.filter()

    def _on_filter(self, index: int) -> None:
        key = self.filter_combo.itemData(index)
        self.model.set_filter(key)
        self.refresh()

    def set_media_dispatched(self, result_list: list[dict]) -> None:
        if not self.username:
            return
        self.status_label.setText(f"@ {self.username}: media list ready.")
        self.refresh()

    def on_download_task(self, snapshot: dict) -> None:
        media_id = str(snapshot.get("media_id") or "")
        if not media_id:
            return
        self.model.update_status(media_id, snapshot.get("status", ""),
                                 snapshot.get("filename", ""))
        self._update_summary()

    def on_result_error(self, message: str) -> None:
        QMessageBox.warning(self, "Posts", message)

    def selected_media_ids(self) -> list[str]:
        return [self.grid.model().media_id_at(i)
                for i in self.grid.selectionModel().selectedIndexes()]

    def current_filter(self) -> str:
        return self.filter_combo.currentData()

    def clear(self) -> None:
        self.username = None
        self.model.clear()
        self._update_summary()