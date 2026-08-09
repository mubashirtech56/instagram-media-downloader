"""DOWNLOADS tab: live queue with progress, speed, ETA and controls."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableView, QVBoxLayout,
    QWidget,
)

from app.config.logging_setup import get_logger
from app.workers.downloader import DownloadManager

logger = get_logger("ui.downloads")

HEADERS = ["Filename", "Type", "Status", "Progress", "Size", "Speed", "ETA", "Error"]

STATUS_BADGE = {
    "queued": QColor("#9aa0b4"),
    "pending": QColor("#9aa0b4"),
    "downloading": QColor("#5b8cff"),
    "paused": QColor("#e2b93c"),
    "completed": QColor("#4cbf6a"),
    "skipped": QColor("#8b8fa0"),
    "failed": QColor("#e05252"),
    "cancelled": QColor("#e05252"),
}


class DownloadTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._tasks: dict[str, dict] = {}
        self._order: list[str] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._order)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(HEADERS)

    def headerData(self, section: int, orientation, role: int = Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        task = self._tasks.get(self._order[index.row()])
        if not task:
            return None
        col = index.column()
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            values = [
                task.get("filename", ""), task.get("kind", ""),
                (task.get("status") or "").capitalize(),
                f"{task.get('progress', 0) * 100:.0f}%",
                _fmt_size(task.get("bytes_done", 0)) if task.get("total_bytes") else "",
                _fmt_speed(task.get("speed", 0)),
                _fmt_eta(task.get("eta")),
                task.get("error", ""),
            ]
            return values[col]
        if role == Qt.ForegroundRole:
            status = task.get("status", "")
            color = STATUS_BADGE.get(status)
            return QColor(color) if color else None
        if role == Qt.TextAlignmentRole:
            if col in (3, 4, 5, 6):
                return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def upsert(self, task: dict) -> None:
        task_id = task.get("id")
        if not task_id:
            return
        exists = task_id in self._tasks
        self._tasks[task_id] = task
        if not exists:
            self.beginInsertRows(QModelIndex(), self.rowCount(), self.rowCount())
            self._order.append(task_id)
            self.endInsertRows()
        else:
            row = self._order.index(task_id)
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(HEADERS) - 1), [])

    def tasks(self) -> list[dict]:
        return [self._tasks[t] for t in self._order]

    def clear(self) -> None:
        self.beginResetModel()
        self._tasks.clear()
        self._order.clear()
        self.endResetModel()


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _fmt_speed(speed: float) -> str:
    if speed <= 0:
        return "—"
    return f"{_fmt_size(speed)}/s"


def _fmt_eta(eta) -> str:
    if eta is None:
        return "—"
    eta = max(int(eta), 0)
    h, rem = divmod(eta, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    if m:
        return f"{m}:{s:02d}"
    return f"{s}s"


class DownloadsTab(QWidget):
    def __init__(self, manager: DownloadManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self._build()

    def _build(self) -> None:
        self.model = DownloadTableModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4, 5, 6):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableView.SelectRows)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.summary = QLabel("No active downloads")
        self.summary.setObjectName("muted")

        controls = QHBoxLayout()
        self.pause_all_btn = QPushButton("Pause All")
        self.pause_all_btn.setObjectName("secondary")
        self.resume_all_btn = QPushButton("Resume All")
        self.resume_all_btn.setObjectName("secondary")
        self.cancel_selected_btn = QPushButton("Cancel Selected")
        self.cancel_selected_btn.setObjectName("danger")
        self.retry_failed_btn = QPushButton("Retry Failed")
        self.retry_failed_btn.setObjectName("warning")
        self.clear_btn = QPushButton("Clear List")
        self.clear_btn.setObjectName("secondary")

        controls.addWidget(self.pause_all_btn)
        controls.addWidget(self.resume_all_btn)
        controls.addWidget(self.cancel_selected_btn)
        controls.addWidget(self.retry_failed_btn)
        controls.addStretch(1)
        controls.addWidget(self.clear_btn)
        layout.addLayout(controls)
        layout.addWidget(self.summary)
        layout.addWidget(self.table, 1)

        self.pause_all_btn.clicked.connect(self.manager.pause_all)
        self.resume_all_btn.clicked.connect(self.manager.resume_all)
        self.cancel_selected_btn.clicked.connect(self._cancel_selected)
        self.retry_failed_btn.clicked.connect(self.manager.retry_failed)
        self.clear_btn.clicked.connect(self._clear)

    # ---- task events --------------------------------------------------------------
    def on_task_added(self, snapshot: dict) -> None:
        self.model.upsert(snapshot)
        self._update_summary()

    def on_task_updated(self, snapshot: dict) -> None:
        self.model.upsert(snapshot)
        self._update_summary()

    def _update_summary(self) -> None:
        tasks = self.model.tasks()
        active = sum(1 for t in tasks if t.get("status") in ("downloading", "paused"))
        queued = sum(1 for t in tasks if t.get("status") in ("queued", "pending"))
        completed = sum(1 for t in tasks if t.get("status") == "completed")
        failed = sum(1 for t in tasks if t.get("status") == "failed")
        self.summary.setText(
            f"{len(tasks)} shown · {active} active · {queued} queued · "
            f"{completed} done · {failed} failed")

    def _cancel_selected(self) -> None:
        for index in self.table.selectionModel().selectedRows():
            task = self.model._tasks.get(self.model._order[index.row()])
            if task:
                self.manager.cancel(task["id"])

    def _clear(self) -> None:
        keep = [t for t in self.model.tasks()
                if t.get("status") not in ("completed", "cancelled", "skipped")]
        self.model.clear()
        for t in keep:
            self.model.upsert(t)