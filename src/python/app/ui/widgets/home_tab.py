"""HOME tab: profile lookup and summary."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from app.services.thumbnail import ThumbnailService


class HomeTab(QWidget):
    def __init__(self, thumbnails: ThumbnailService, parent=None):
        super().__init__(parent)
        self.thumbnails = thumbnails
        self.profile: dict | None = None
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        title = QLabel("Instagram Profile Downloader")
        title.setObjectName("title")
        layout.addWidget(title)

        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText(
            "Enter Instagram username or profile URL (e.g. photographer or https://instagram.com/photographer)")
        self.input.setClearButtonEnabled(True)
        self.fetch_btn = QPushButton("Fetch Profile")
        row.addWidget(self.input, 1)
        row.addWidget(self.fetch_btn)
        layout.addLayout(row)

        self.status_label = QLabel("")
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        # Profile card
        card = QWidget()
        card_layout = QGridLayout(card)
        card_layout.setContentsMargins(16, 16, 16, 16)
        card_layout.setVerticalSpacing(6)
        self.avatar = QLabel("No profile loaded")
        self.avatar.setFixedSize(120, 120)
        self.avatar.setAlignment(Qt.AlignCenter)
        self.avatar.setStyleSheet("border: 1px solid #343650; border-radius: 12px;")
        card_layout.addWidget(self.avatar, 0, 0, 4, 1)

        self.name_label = QLabel("")
        self.name_label.setObjectName("title")
        card_layout.addWidget(self.name_label, 0, 1)

        self.username_label = QLabel("")
        self.username_label.setObjectName("muted")
        card_layout.addWidget(self.username_label, 1, 1)

        self.verify_badge = QLabel("")
        self.verify_badge.setObjectName("badgePublic")
        card_layout.addWidget(self.verify_badge, 2, 1)

        self.bio_label = QLabel("")
        self.bio_label.setWordWrap(True)
        self.bio_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card_layout.addWidget(self.bio_label, 3, 1)

        self.counts_label = QLabel("")
        self.counts_label.setObjectName("muted")
        self.counts_label.setWordWrap(True)
        card_layout.addWidget(self.counts_label, 4, 0, 1, 2)

        layout.addWidget(card, 1)

        self.download_btn = QPushButton("Download Profile")
        self.download_btn.setEnabled(False)
        layout.addWidget(self.download_btn)

        self.input.returnPressed.connect(self.fetch_btn.click)

    # ---- behaviours -----------------------------------------------------------------
    def set_busy(self, busy: bool) -> None:
        self.fetch_btn.setEnabled(not busy)
        if busy:
            self.status_label.setText("Fetching profile…")
        else:
            self.status_label.setText("")

    def show_profile(self, profile: dict) -> None:
        self.profile = profile
        username = profile.get("username", "")
        self.name_label.setText(profile.get("display_name") or username)
        self.username_label.setText(f"@{username}")
        bio = profile.get("biography") or ""
        self.bio_label.setText(bio if bio else "No biography.")
        counts = []
        followers = profile.get("followers")
        following = profile.get("following")
        posts = profile.get("post_count")
        if followers is not None:
            counts.append(f"{followers:,} followers")
        if following is not None:
            counts.append(f"{following:,} following")
        if posts is not None:
            counts.append(f"{posts:,} posts")
        status_parts = ["Public profile" if not profile.get("is_private")
                        else "Private profile"]
        if profile.get("can_view_private"):
            status_parts.append("(accessible with your account)")
        self.counts_label.setText("  ·  ".join(counts) + "\n" + ", ".join(status_parts))
        if profile.get("is_private"):
            self.verify_badge.setText("PRIVATE")
            self.verify_badge.setObjectName("badgePrivate")
        elif profile.get("is_verified"):
            self.verify_badge.setText("VERIFIED")
            self.verify_badge.setObjectName("badgePublic")
        else:
            self.verify_badge.setText("PUBLIC")
            self.verify_badge.setObjectName("badgePublic")
        self.verify_badge.style().unpolish(self.verify_badge)
        self.verify_badge.style().polish(self.verify_badge)

        url = profile.get("profile_pic_url") or ""
        self.thumbnails.request(username, "avatar", url, size=240)
        self.download_btn.setEnabled(True)

    def set_avatar(self, username: str, key: str, image) -> None:
        if self.profile and self.profile.get("username") == username and key == self.thumbnails.cache_key(username, "avatar"):
            pix = QPixmap.fromImage(image).scaled(120, 120, Qt.KeepAspectRatio,
                                                  Qt.SmoothTransformation)
            self.avatar.setPixmap(pix)

    def input_value(self) -> str:
        return self.input.text().strip()

    def current_username(self) -> str | None:
        return (self.profile or {}).get("username")

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, "Instagram profile", message)