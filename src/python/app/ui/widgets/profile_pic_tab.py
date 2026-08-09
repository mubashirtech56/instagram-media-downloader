"""PROFILE PICTURE tab: show and download the current profile picture."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from app.services.thumbnail import ThumbnailService


class ProfilePictureTab(QWidget):
    def __init__(self, thumbnails: ThumbnailService, parent=None):
        super().__init__(parent)
        self.thumbnails = thumbnails
        self.profile: dict | None = None
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        self.big_avatar = QLabel("No profile loaded")
        self.big_avatar.setAlignment(Qt.AlignCenter)
        self.big_avatar.setMinimumSize(420, 420)
        self.big_avatar.setStyleSheet("border: 1px solid #343650; border-radius: 16px;"
                                      " background: #17181f;")
        layout.addWidget(self.big_avatar, 1)

        info = QLabel("Fetch a profile from the HOME tab to see its profile picture.")
        info.setObjectName("muted")
        layout.addWidget(info)

        row = QHBoxLayout()
        self.download_btn = QPushButton("Download Profile Picture")
        self.download_btn.setEnabled(False)
        self.note_label = QLabel("")
        self.note_label.setObjectName("muted")
        row.addWidget(self.download_btn)
        row.addWidget(self.note_label, 1)
        layout.addLayout(row)

    # ---- external API ---------------------------------------------------------------
    def show_profile(self, profile: dict) -> None:
        self.profile = profile
        username = profile.get("username", "")
        url = profile.get("profile_pic_url") or ""
        cached = self.thumbnails.cached_image(username, "avatar", url)
        if cached is not None:
            self.big_avatar.setPixmap(QPixmap.fromImage(cached).scaled(
                420, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        elif url:
            self.thumbnails.request(username, "avatar", url, size=480)
        self.download_btn.setEnabled(bool(profile.get("profile_pic_url")))
        self.note_label.setText("Saves the highest-quality version Instagram exposes "
                                "for this profile picture.")

    def set_avatar(self, username: str, key: str, image) -> None:
        if self.profile and self.profile.get("username") == username and \
                key == self.thumbnails.cache_key(username, "avatar"):
            pix = QPixmap.fromImage(image).scaled(420, 420, Qt.KeepAspectRatio,
                                                  Qt.SmoothTransformation)
            self.big_avatar.setPixmap(pix)

    def current_profile(self) -> dict | None:
        return self.profile

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, "Profile picture", message)

    def clear(self) -> None:
        self.profile = None
        self.big_avatar.setText("No profile loaded")
        self.download_btn.setEnabled(False)