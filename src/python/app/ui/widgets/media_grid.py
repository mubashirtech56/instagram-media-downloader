"""Virtualized media grid: Qt icon-mode QListView with lazy thumbnails.

Qt lays out items in batches (QListView.Batched) and only paints the viewport,
so very large profiles stay cheap in memory. Thumbnails are requested only
when a cell is actually painted and arrive via the ThumbnailService.thumbnailReady
signal (queued to the GUI thread).
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QAbstractListModel, QModelIndex, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QListView, QStyledItemDelegate, QStyle

from app.config.logging_setup import get_logger
from app.services.thumbnail import ThumbnailService

logger = get_logger("ui.grid")

CELL_W = 168
CELL_H = 214
THUMB_SIZE = 156

STATUS_COLORS = {
    "queued": "#9aa0b4",
    "pending": "#9aa0b4",
    "downloading": "#5b8cff",
    "paused": "#e2b93c",
    "completed": "#4cbf6a",
    "skipped": "#8b8fa0",
    "failed": "#e05252",
    "cancelled": "#e05252",
}
TT_COLORS = {
    "queued": QColor("#9aa0b4"),
    "pending": QColor("#9aa0b4"),
    "downloading": QColor("#5b8cff"),
    "paused": QColor("#e2b93c"),
    "completed": QColor("#4cbf6a"),
    "skipped": QColor("#8b8fa0"),
    "failed": QColor("#e05252"),
    "cancelled": QColor("#e05252"),
}

MediaId = str | int


class MediaListModel(QAbstractListModel):
    def __init__(self, thumbnails: ThumbnailService, username: str = "",
                 kind: str = "post", parent=None):
        super().__init__(parent)
        self.thumbnails = thumbnails
        self.username = username
        self.kind = kind
        self._rows: list[dict] = []
        self._visible: list[dict] = []
        self._filter = "all"
        self._pixmap_cache: dict[tuple[str, str], QPixmap] = {}
        self._placeholder: QPixmap | None = None
        self._placeholders: dict[tuple[str, str], str] = {}

    # ---- data plumbing ----------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._visible)

    def media_id_at(self, index: QModelIndex) -> str | None:
        row = self._row_at(index)
        return (row or {}).get("media_id") or (row or {}).get("story_id")

    def row_at(self, index: QModelIndex) -> dict | None:
        return self._row_at(index)

    def _row_at(self, index: QModelIndex) -> dict | None:
        if not index.isValid():
            return None
        pos = index.row()
        if 0 <= pos < len(self._visible):
            return self._visible[pos]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        row = self._row_at(index)
        if not row:
            return None
        if role == Qt.DisplayRole:
            media_id = row.get("media_id") or row.get("story_id") or ""
            media_type = int(row.get("media_type") or 1)
            label = "VIDEO" if media_type == 2 else ("ALBUM" if media_type == 8 else "")
            taken = row.get("taken_at") or ""
            status = row.get("status") or ""
            return {
                "date": _fmt_date(taken),
                "status": status,
                "label": label,
                "media_id": media_id,
            }
        if role == Qt.DecorationRole:
            return self._paint_data(row)
        if role == Qt.UserRole:
            return row
        if role == Qt.ToolTipRole:
            extra = f"\n{row.get('filename', '')}" if row.get("filename") else ""
            return f"{row.get('media_id', '')}\n{_fmt_date(row.get('taken_at', ''))}{extra}"
        return None

    def _paint_data(self, row: dict):
        media_id = str(row.get("media_id") or row.get("story_id") or "")
        key = (self.username, str(media_id))
        cached = self._pixmap_cache.get(key)
        if cached is not None:
            return cached
        # Try the on-disk cache, else request in the background.
        image = self.thumbnails.cached_image(self.username, media_id,
                                             row.get("thumbnail_url") or "")
        if image is not None:
            pix = QPixmap.fromImage(image)
            self._pixmap_cache[key] = pix
            return pix
        url = row.get("thumbnail_url") or ""
        if url:
            self.thumbnails.request(self.username, media_id, url)
        return self._placeholder_pixmap(media_id)

    def _placeholder_pixmap(self, media_id: str) -> QPixmap:
        pm = QPixmap(THUMB_SIZE, THUMB_SIZE)
        pm.fill(QColor("#2a2b38"))
        painter = QPainter(pm)
        painter.setPen(QColor("#9aa0b4"))
        painter.drawText(pm.rect(), Qt.AlignCenter, "IG")
        painter.end()
        return pm

    # ---- external updates -----------------------------------------------------------
    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self._visible = [r for r in rows if self._passes_filter(r)]
        self.endResetModel()

    def upsert_row(self, row: dict) -> None:
        media_id = str(row.get("media_id") or row.get("story_id") or "")
        for i, existing in enumerate(self._rows):
            if str(existing.get("media_id") or existing.get("story_id") or "") == media_id:
                self._rows[i] = {**existing, **row}
                break
        else:
            self._rows.append(row)
        self._rebuild_visible()

    def update_status(self, media_id: str, status: str, filename: str = "") -> None:
        for i, existing in enumerate(self._rows):
            if str(existing.get("media_id") or "") == str(media_id):
                self._rows[i]["status"] = status
                if filename:
                    self._rows[i]["filename"] = filename
                displayed = self._passes_filter(self._rows[i])
                if displayed and self._filter != "all":
                    # status change may require re-evaluation of membership
                    pass
                self._rebuild_visible()
                return

    def set_filter(self, media_filter: str) -> None:
        self._filter = media_filter if media_filter in ("all", "pictures", "videos") else "all"
        self._rebuild_visible()

    def filter(self) -> str:
        return self._filter

    def _rebuild_visible(self) -> None:
        self.beginResetModel()
        self._visible = [r for r in self._rows if self._passes_filter(r)]
        self.endResetModel()

    def _passes_filter(self, row: dict) -> bool:
        ft = self._filter
        if ft == "all":
            return True
        media_type = int(row.get("media_type") or 1)
        if ft == "videos":
            return media_type == 2
        # pictures includes albums that may contain images
        return media_type in (1, 8)

    def on_thumbnail_ready(self, username: str, key: str, image: object) -> None:
        if username != self.username:
            return
        pix = QPixmap.fromImage(image)
        for i, row in enumerate(self._visible):
            media_id = str(row.get("media_id") or row.get("story_id") or "")
            if media_id and self.thumbnails.cache_key(username, media_id) == key:
                self._pixmap_cache[(self.username, media_id)] = pix
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, [Qt.DecorationRole])
                return

    def clear(self) -> None:
        self.set_rows([])

    # ---- flags/size -----------------------------------------------------------
    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable


def _fmt_date(value: str) -> str:
    if not value:
        return "--"
    try:
        dt = datetime.fromisoformat(str(value))
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return str(value)[:10]


class MediaDelegate(QStyledItemDelegate):
    def __init__(self, thumbnails: ThumbnailService,
                 dark: bool = True, parent=None):
        super().__init__(parent)
        self.thumbnails = thumbnails
        self.dark = dark

    def setTheme(self, dark: bool) -> None:
        self.dark = dark

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(CELL_W, CELL_H)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = option.rect

        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor("#3b4f8f"))
        else:
            base = QColor("#20212b") if self.dark else QColor("#ffffff")
            painter.fillRect(rect, base)

        paint_data = index.data(Qt.DisplayRole) or {}
        pix = index.data(Qt.DecorationRole)
        if isinstance(pix, QPixmap):
            img_rect = pix.rect()
            scaled = pix.scaled(
                THUMB_SIZE, THUMB_SIZE, Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation)
            # center-crop
            target = scaled.copy((scaled.width() - THUMB_SIZE) // 2,
                                 (scaled.height() - THUMB_SIZE) // 2,
                                 THUMB_SIZE, THUMB_SIZE)
            x = rect.x() + (rect.width() - THUMB_SIZE) // 2
            y = rect.y() + 6
            painter.drawPixmap(x, y, target)
            label = paint_data.get("label")
            if label:
                painter.setPen(QPen(QColor("#ffffff")))
                painter.setFont(self._small_font(8))
                painter.fillRect(x + 4, y + 4, 52, 18, QColor(0, 0, 0, 160))
                painter.drawText(x + 8, y + 4 + 14, label)
        else:
            painter.fillRect(rect.x(), rect.y() + 6, 30, 30, QColor("#3a3c4e"))

        # Status dot + label + date
        status = paint_data.get("status") or "pending"
        color = TT_COLORS.get(status, QColor("#9aa0b4"))
        dot_x = rect.x() + 10
        dot_y = rect.y() + CELL_H - 34
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(dot_x, dot_y + 4, 10, 10)
        painter.setPen(QColor("#e6e6ee") if self.dark else QColor("#1c1e26"))
        painter.setFont(self._small_font(9))
        painter.drawText(dot_x + 16, dot_y + 14, status.capitalize())
        painter.setPen(QColor("#9aa0b4"))
        painter.setFont(self._small_font(9))
        painter.drawText(rect.x() + 10, rect.y() + CELL_H - 12, paint_data.get("date") or "--")

        painter.restore()

    def _small_font(self, size: int) -> QFont:
        f = QFont()
        f.setPointSize(size)
        f.setFamily("DejaVu Sans")
        return f


class MediaGridView(QListView):
    def __init__(self, model: MediaListModel, dark: bool = True, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self.delegate = MediaDelegate(model.thumbnails, dark=dark)
        self.setItemDelegate(self.delegate)
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(10)
        self.setGridSize(QSize(CELL_W + 6, CELL_H + 4))
        self.setLayoutMode(QListView.Batched)
        self.setBatchSize(200)
        self.setSelectionMode(QListView.ExtendedSelection)
        self.setEditTriggers(QListView.NoEditTriggers)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setWordWrap(False)

    def visible_media_ids(self) -> list[str]:
        rows = []
        for row in range(self.model().rowCount()):
            if self.visualRect(self.model().index(row, 0)).intersects(self.viewport().rect()):
                rows.append(self.model().media_id_at(self.model().index(row, 0)))
        return rows