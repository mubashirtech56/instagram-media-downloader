"""Main application window: hosts the six tabs and wires the service layer."""

from __future__ import annotations

from datetime import datetime
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QMainWindow, QMessageBox, QTabWidget,
)

from app.config.logging_setup import get_logger
from app.config.paths import Paths
from app.config.settings import SettingsStore
from app.database.db import Database, Store
from app.services.dedup import Deduplicator
from app.services.thumbnail import ThumbnailService
from app.ui.theme import apply_theme
from app.ui.widgets.downloads_tab import DownloadsTab
from app.ui.widgets.home_tab import HomeTab
from app.ui.widgets.posts_tab import PostsTab
from app.ui.widgets.profile_pic_tab import ProfilePictureTab
from app.ui.widgets.settings_tab import SettingsTab
from app.ui.widgets.stories_tab import StoriesTab
from app.workers.downloader import DownloadManager, DownloadRequest
from app.workers.instagram_worker import InstagramWorker

logger = get_logger("ui.main")


class MainWindow(QMainWindow):
    def __init__(self, app, paths: Paths, db: Database, store: Store,
                 session_manager, credentials, settings_store: SettingsStore,
                 parent=None):
        super().__init__(parent)
        self.app = app
        self.paths = paths
        self.db = db
        self.store = store
        self.sessions = session_manager
        self.credentials = credentials
        self.settings_store = settings_store
        self.settings = settings_store.load()

        self.thumbnails = ThumbnailService(self.paths.thumbnail_dir)
        self.dedup = Deduplicator(store)
        self.manager = DownloadManager(
            self.paths, store, self.dedup,
            max_concurrent=self.settings.max_concurrent_downloads)
        self.manager.filename_template = self.settings.filename_template
        self.insta_worker = InstagramWorker(self.sessions, store, credentials)

        self._token_handlers: dict[int, Callable[[object], None]] = {}
        self._username: Optional[str] = None

        self._build_ui()
        self._connect_signals()
        self._apply_theme()

    # ---- UI construction --------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle("Image Instagram Profile Downloader")
        self.resize(1180, 780)
        self.setMinimumSize(920, 600)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.home_tab = HomeTab(self.thumbnails)
        self.posts_tab = PostsTab(self.store, self.thumbnails)
        self.stories_tab = StoriesTab(self.store, self.thumbnails)
        self.profile_pic_tab = ProfilePictureTab(self.thumbnails)
        self.downloads_tab = DownloadsTab(self.manager)
        self.settings_tab = SettingsTab(
            self.settings_store, self.paths, self.manager, self.thumbnails,
            self.sessions, self.credentials, self.insta_worker)
        self.tabs.addTab(self.home_tab, "HOME")
        self.tabs.addTab(self.posts_tab, "POSTS")
        self.tabs.addTab(self.stories_tab, "STORIES")
        self.tabs.addTab(self.profile_pic_tab, "PROFILE PICTURE")
        self.tabs.addTab(self.downloads_tab, "DOWNLOADS")
        self.tabs.addTab(self.settings_tab, "SETTINGS")
        self.setCentralWidget(self.tabs)

        self.status = self.statusBar()
        self.status.showMessage("Ready")

    # ---- signal wiring ---------------------------------------------------------------
    def _connect_signals(self) -> None:
        # home
        self.home_tab.fetch_btn.clicked.connect(self.fetch_profile_from_home)
        self.home_tab.download_btn.clicked.connect(self.download_profile)

        # posts
        self.posts_tab.btn_all.clicked.connect(self._download_all_posts)
        self.posts_tab.btn_new.clicked.connect(self._download_new_posts)
        self.posts_tab.btn_pause.clicked.connect(self.manager.pause_all)
        self.posts_tab.btn_resume.clicked.connect(self.manager.resume_all)
        self.posts_tab.btn_cancel.clicked.connect(self.manager.cancel_all)

        # stories
        self.stories_tab.download_btn.clicked.connect(self._download_all_stories)

        # profile picture
        self.profile_pic_tab.download_btn.clicked.connect(self._download_profile_picture)

        # instagram worker
        self.insta_worker.requestFinished.connect(self._on_worker_result)
        self.insta_worker.requestFailed.connect(self._on_worker_failed)
        self.insta_worker.authStateChanged.connect(self.settings_tab.on_auth_state)

        # thumbnails -> tabs
        self.thumbnails.thumbnailReady.connect(self.home_tab.set_avatar)
        self.thumbnails.thumbnailReady.connect(self.profile_pic_tab.set_avatar)

        # download manager -> tabs
        self.manager.taskAdded.connect(self.downloads_tab.on_task_added)
        self.manager.taskUpdated.connect(self.downloads_tab.on_task_updated)
        self.manager.taskUpdated.connect(self.posts_tab.on_download_task)
        self.manager.taskUpdated.connect(self.stories_tab.on_download_task)
        self.manager.message.connect(self._on_manager_message)
        self.manager.pausedAll.connect(
            lambda p: self.status.showMessage("Downloads paused" if p else "Downloads resumed", 3000))

    # ---- worker routing --------------------------------------------------------------
    def _route(self, handler: Callable[[object], None]) -> int:
        token = self._token_seq()
        self._token_handlers[token] = handler
        return token

    def _token_seq(self):
        if not hasattr(self, "_token_counter"):
            self._token_counter = 0
        self._token_counter += 1
        return self._token_counter

    def _on_worker_result(self, token: int, result: object) -> None:
        handler = self._token_handlers.pop(token, None)
        if handler:
            handler(result)

    def _on_worker_failed(self, token: int, error: object) -> None:
        handler = self._token_handlers.pop(token, None)
        message = getattr(error, "message", str(error))
        category = getattr(error, "category", "error")
        self.status.showMessage(message, 6000)
        if handler:
            handler.error(message, category)

    # ---- profile fetch flow ------------------------------------------------------------
    def fetch_profile_from_home(self) -> None:
        value = self.home_tab.input_value()
        if not value:
            QMessageBox.warning(self, "Instagram", "Enter a username or profile URL first.")
            return
        self.home_tab.set_busy(True)
        self.status.showMessage("Fetching profile…")

        class _Catch:
            def __init__(self, owner):
                self.owner = owner

            def __call__(self, result):
                self.owner._on_profile_ok(result)

            def error(self, message, category):
                self.owner.home_tab.set_busy(False)
                self.owner.home_tab.show_error(message)

        token = self.insta_worker.fetch_profile(value)
        self._token_handlers[token] = _Catch(self)

    def _on_profile_ok(self, profile: dict) -> None:
        self.home_tab.set_busy(False)
        username = profile.get("username", "")
        self._username = username
        self.home_tab.show_profile(profile)
        self.profile_pic_tab.show_profile(profile)
        self.posts_tab.set_username(username)
        self.stories_tab.set_username(username)
        try:
            self.store.upsert_profile(
                username=username, pk=profile.get("pk", ""),
                display_name=profile.get("display_name", ""),
                biography=profile.get("biography", ""),
                followers=profile.get("followers"),
                following=profile.get("following"),
                post_count=profile.get("post_count"),
                is_private=bool(profile.get("is_private")),
                is_verified=bool(profile.get("is_verified")),
                external_url=profile.get("external_url", ""),
                profile_pic_url=profile.get("profile_pic_url", ""),
                fetched_at=datetime.now().isoformat())
        except Exception:
            logger.debug("profile upsert failed", exc_info=True)
        self.status.showMessage(f"Profile @{username} loaded. Fetching media…", 4000)
        self._fetch_media_in_background(username)
        self._fetch_stories_in_background(username)

    def _fetch_media_in_background(self, username: str) -> None:
        class _Catch:
            def __init__(self, owner):
                self.owner = owner

            def __call__(self, result):
                items = result if isinstance(result, list) else []
                self.owner._ingest_media(username, items)

            def error(self, message, category):
                self.owner.posts_tab.status_label.setText(
                    f"Could not load posts for @{username}: {message}")
                if category == "SessionExpired":
                    self.owner.status.showMessage("Session expired — log in again in Settings.", 6000)

        token = self._route(_Catch(self))
        self.insta_worker.dispatch(token, self.insta_worker.service.fetch_media, username)

    def _ingest_media(self, username: str, items: list[dict]) -> None:
        count = 0
        existing = 0
        for item in items:
            media_id = item["media_id"]
            parent_id = item.get("parent_id") or media_id
            taken = item.get("taken_at")
            if taken:
                try:
                    taken = datetime.fromisoformat(taken).isoformat()
                except ValueError:
                    taken = None
            self.store.upsert_media(
                username=username,
                media_id=media_id,
                media_type=int(item.get("media_type") or 1),
                product_type=item.get("product_type", ""),
                remote_url=item.get("url", ""),
                thumbnail_url=item.get("thumbnail_url", ""),
                taken_at=taken,
                status="pending",
            )
            count += 1
        self.posts_tab.refresh()
        self.status.showMessage(f"@{username}: {count} media items loaded.", 5000)

    def _fetch_stories_in_background(self, username: str) -> None:
        class _Catch:
            def __init__(self, owner):
                self.owner = owner

            def __call__(self, result):
                items = result if isinstance(result, list) else []
                self.owner._ingest_stories(username, items)

            def error(self, message, category):
                self.owner.stories_tab.status_label.setText(f"Stories: {message}")

        token = self._route(_Catch(self))
        self.insta_worker.dispatch(token, self.insta_worker.service.fetch_stories, username)

    def _ingest_stories(self, username: str, items: list[dict]) -> None:
        count = 0
        for item in items:
            taken = item.get("taken_at")
            if taken:
                try:
                    taken = datetime.fromisoformat(taken).isoformat()
                except ValueError:
                    taken = None
            self.store.upsert_story(
                username=username,
                story_id=item["story_id"],
                media_type=int(item.get("media_type") or 1),
                remote_url=item.get("url", ""),
                thumbnail_url=item.get("thumbnail_url", ""),
                taken_at=taken,
                status="pending",
            )
            count += 1
        self.stories_tab.refresh()
        self.status.showMessage(f"@{username}: {count} stories found.", 5000)

    # ---- downloads ---------------------------------------------------------------------
    def _download_all_posts(self) -> None:
        self._download_posts(only_new=False)

    def _download_new_posts(self) -> None:
        self._download_posts(only_new=True)

    def _download_posts(self, only_new: bool) -> None:
        username = self.posts_tab.username
        if not username:
            QMessageBox.information(self, "Posts", "Load a profile first (HOME tab).")
            return
        media_filter = self.posts_tab.current_filter()
        rows = self.store.get_media(username, media_filter, limit=12000)
        requests = []
        for row in rows:
            if only_new and row["status"] == "completed":
                continue
            req = self._request_from_row(row, "post")
            if req:
                requests.append(req)
        if requests:
            self.manager.submit(requests)
            self.status.showMessage(f"Queued {len(requests)} posts.", 4000)
        else:
            self.status.showMessage("No new posts to download.", 4000)

    def _request_from_row(self, row, kind: str) -> Optional[DownloadRequest]:
        url = row["remote_url"]
        if not url:
            return None
        taken = None
        if row["taken_at"]:
            try:
                taken = datetime.fromisoformat(row["taken_at"])
            except ValueError:
                taken = None
        media_id = row["story_id"] if kind == "story" else row["media_id"]
        return DownloadRequest(
            username=row["username"],
            kind=kind,
            media_id=media_id,
            url=url,
            thumbnail_url=row["thumbnail_url"] or "",
            taken_at=taken,
            ext=_ext_from_url(url),
            username_folders=self.settings.create_username_folders,
        )

    def _download_all_stories(self) -> None:
        username = self.stories_tab.username
        if not username:
            QMessageBox.information(self, "Stories", "Load a profile first (HOME tab).")
            return
        rows = self.store.get_stories(username, self.stories_tab.current_filter())
        requests = []
        for row in rows:
            if row["status"] == "completed":
                continue
            req = self._request_from_row(row, "story")
            if req:
                requests.append(req)
        if requests:
            self.manager.submit(requests)
            self.status.showMessage(f"Queued {len(requests)} stories.", 4000)
        else:
            self.status.showMessage("No stories to download.", 4000)

    def _download_profile_picture(self) -> None:
        profile = self.profile_pic_tab.current_profile()
        if not profile:
            QMessageBox.information(self, "Profile picture", "Load a profile first (HOME tab).")
            return
        username = profile.get("username", "")
        url = profile.get("profile_pic_url", "")
        if not url:
            QMessageBox.warning(self, "Profile picture", "No profile picture URL available.")
            return
        self.manager.submit([DownloadRequest(
            username=username,
            kind="profile_picture",
            media_id=f"{username}_avatar",
            url=url,
            thumbnail_url=url,
            taken_at=datetime.now(),
            ext=_ext_from_url(url, fallback=".jpg"),
            force=True,
            username_folders=self.settings.create_username_folders,
        )])
        self.status.showMessage(f"Downloading profile picture for @{username}…", 4000)

    def download_profile(self) -> None:
        """HOME → Download Profile: posts, stories and profile picture."""
        username = self.home_tab.current_username()
        if not username:
            QMessageBox.information(self, "Download Profile", "Fetch a profile first.")
            return
        media_filter = self.settings.media_filter
        posts_rows = self.store.get_media(username, media_filter, limit=12000)
        post_requests = [r for r in (self._request_from_row(x, "post")
                                     for x in posts_rows) if r]
        story_rows = self.store.get_stories(username,
                                            self.stories_tab.current_filter())
        story_requests = []
        for x in story_rows:
            if x["status"] == "completed":
                continue
            req = self._request_from_row(x, "story")
            if req:
                story_requests.append(req)
        all_requests = post_requests + story_requests
        profile = self.profile_pic_tab.current_profile()
        if profile and profile.get("profile_pic_url"):
            all_requests.append(DownloadRequest(
                username=username, kind="profile_picture",
                media_id=f"{username}_avatar", url=profile["profile_pic_url"],
                thumbnail_url=profile["profile_pic_url"],
                taken_at=datetime.now(), ext=_ext_from_url(profile["profile_pic_url"]),
                force=True, username_folders=self.settings.create_username_folders))
        if not all_requests:
            QMessageBox.information(self, "Download Profile",
                                    "Nothing to download yet — fetch the profile first.")
            return
        self.manager.submit(all_requests)
        self.status.showMessage(f"Queued {len(all_requests)} items for @{username}.", 4000)

    # ---- misc ----------------------------------------------------------------------------
    def _on_manager_message(self, level: str, message: str) -> None:
        if level == "warn":
            self.status.showMessage(message, 5000)

    def _apply_theme(self) -> None:
        theme = getattr(self.settings, "theme", "dark")
        if theme not in ("dark", "light"):
            theme = "dark"
        apply_theme(self.app, theme)
        dark = theme == "dark"
        self.posts_tab.set_theme(dark)
        self.stories_tab.set_theme(dark)

    def startup(self) -> None:
        self.insta_worker.start()
        self.insta_worker.init_session()

    def shutdown(self) -> None:
        self.manager.shutdown()
        self.insta_worker.shutdown()
        self.db.close()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)


def _ext_from_url(url: str, fallback: str = ".jpg") -> str:
    import os
    path = url.split("?", 1)[0].split("#", 1)[0]
    ext = os.path.splitext(path)[1].lower()
    if ext and len(ext) <= 8:
        return ext
    return fallback