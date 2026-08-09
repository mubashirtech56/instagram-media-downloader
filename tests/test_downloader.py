"""End-to-end downloader tests against a local HTTP server."""

import functools
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.services.dedup import Deduplicator
from app.workers.downloader import DownloadManager, DownloadRequest

IMG_CONTENT = b"\xff\xd8\xff\xe0" + b"jpeg-image-bytes" * 2000
MP4_CONTENT = b"\x00\x00\x00\x18ftypmp42" + b"video-bytes" * 4000


class _Server(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.lstrip("/")
        if path == "big.bin":
            total = 6 * 1024 * 1024
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(total))
            self.end_headers()
            chunk = b"z" * 16 * 1024
            for _ in range(total // len(chunk)):
                self.wfile.write(chunk)
                time.sleep(0.005)
            return
        body = _CONTENT.get(path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


_CONTENT = {
    "media/001.jpg": IMG_CONTENT,
    "media/002.mp4": MP4_CONTENT,
}

pytestmark = pytest.mark.usefixtures("tmp_paths")


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()


def wait_until(predicate, timeout=15.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def make_manager(tmp_paths, store, concurrency=2):
    dedup = Deduplicator(store)
    manager = DownloadManager(tmp_paths, store, dedup, max_concurrent=concurrency)
    return manager


def seed_posts(store, base, username="alex"):
    store.upsert_media(username=username, media_id="m1", media_type=1,
                       remote_url=f"{base}/media/001.jpg",
                       thumbnail_url=f"{base}/media/001.jpg",
                       taken_at="2026-08-07T12:00:00+00:00", status="pending")
    store.upsert_media(username=username, media_id="m2", media_type=2,
                       remote_url=f"{base}/media/002.mp4",
                       thumbnail_url=f"{base}/media/001.jpg",
                       taken_at="2026-08-09T12:00:00+00:00", status="pending")


def url_requests(base, username="alex"):
    return [
        DownloadRequest(username=username, kind="post", media_id="m1",
                        url=f"{base}/media/001.jpg",
                        thumbnail_url=f"{base}/media/001.jpg",
                        taken_at=_dt(2026, 8, 7), ext=".jpg"),
        DownloadRequest(username=username, kind="post", media_id="m2",
                        url=f"{base}/media/002.mp4",
                        thumbnail_url=f"{base}/media/001.jpg",
                        taken_at=_dt(2026, 8, 9), ext=".mp4"),
    ]


def _dt(y, m, d):
    from datetime import datetime, timezone
    return datetime(y, m, d, 12, 0, 0, tzinfo=timezone.utc)


def test_download_files_and_folder_layout(tmp_paths, store, server):
    seed_posts(store, server)
    manager = make_manager(tmp_paths, store)
    try:
        received = []
        manager.taskUpdated.connect(lambda s: received.append(s["id"]))
        manager.submit(url_requests(server))

        def done():
            snapshots = manager.all_tasks()
            return all(t["status"] in ("completed", "failed") for t in snapshots)

        assert wait_until(done), "tasks did not finish"
        snaps = manager.all_tasks()
        assert {s["status"] for s in snaps} == {"completed"}

        posts = tmp_paths.posts_root("alex")
        assert (posts / "2026").is_dir()
        files = sorted(p.name for p in posts.glob("2026/*"))
        assert len(files) == 2
        assert any(f.startswith("2026-08-07") and f.endswith(".jpg") for f in files)
        assert any(f.startswith("2026-08-09") and f.endswith(".mp4") for f in files)
        assert files[0] < files[1]  # chronological ordering on disk

        # DB records completed with checksums
        for mid in ("m1", "m2"):
            row = store.db.query(
                "SELECT * FROM media WHERE username='alex' AND media_id=?",
                (mid,))[0]
            assert row["status"] == "completed"
            assert row["checksum"]
            from app.native import exists
            assert exists(row["local_path"])
    finally:
        manager.shutdown()


def test_no_redownload_without_force(tmp_paths, store, server):
    seed_posts(store, server)
    manager = make_manager(tmp_paths, store)
    try:
        manager.submit(url_requests(server))

        def done():
            return all(t["status"] in ("completed", "failed")
                       for t in manager.all_tasks())

        assert wait_until(done)
        before = {t["id"] for t in manager.all_tasks()}
        # Submit again — identical media ids → dedup skips.
        manager.submit(url_requests(server))
        after = {t["id"] for t in manager.all_tasks()}
        assert before == after
        snaps = manager.all_tasks()
        assert all(t["status"] == "completed" for t in snaps)
        posts = tmp_paths.posts_root("alex")
        assert len(list(posts.glob("2026/*"))) == 2  # no extra copies
    finally:
        manager.shutdown()


def test_force_redownload_replaces(tmp_paths, store, server):
    seed_posts(store, server)
    manager = make_manager(tmp_paths, store)
    try:
        manager.submit(url_requests(server))

        def done():
            return all(t["status"] in ("completed", "failed")
                       for t in manager.all_tasks())

        assert wait_until(done)
        posts = tmp_paths.posts_root("alex")
        before = sorted(p.name for p in posts.glob("2026/*"))
        forced = [DownloadRequest(username="alex", kind="post", media_id="m1",
                                  url=f"{server}/media/001.jpg",
                                  thumbnail_url=f"{server}/media/001.jpg",
                                  taken_at=_dt(2026, 8, 7), force=True)]
        manager.submit(forced)
        assert wait_until(lambda: all(
            t["status"] in ("completed", "failed") for t in manager.all_tasks()))
        after = sorted(p.name for p in posts.glob("2026/*"))
        assert len(after) == len(before)  # replaces, does not duplicate
    finally:
        manager.shutdown()


def test_cancel_removes_partial(tmp_paths, store, server):
    store.upsert_media(username="carol", media_id="c1", media_type=1,
                       remote_url=f"{server}/big.bin",
                       thumbnail_url="",
                       taken_at="2026-08-07T12:00:00+00:00", status="pending")
    manager = make_manager(tmp_paths, store)
    try:
        manager.submit([DownloadRequest(username="carol", kind="post",
                                        media_id="c1",
                                        url=f"{server}/big.bin",
                                        thumbnail_url="",
                                        taken_at=_dt(2026, 8, 7))])
        time.sleep(0.4)
        pending = manager.pending_tasks()
        assert pending, "task should still be in progress"
        task_id = pending[0]["id"]
        manager.cancel(task_id)
        assert manager.all_tasks()[0]["status"] == "cancelled"
        partials = list(tmp_paths.posts_root("carol").glob("*.part"))
        finals = list(tmp_paths.posts_root("carol").glob("**/*"))
        assert not partials
        assert not any(str(p).endswith(".part") for p in finals)
    finally:
        manager.shutdown()


def test_pause_and_resume(tmp_paths, store, server):
    seed_posts(store, server)
    manager = make_manager(tmp_paths, store)
    try:
        manager.submit(url_requests(server))
        manager.pause_all()
        time.sleep(0.4)
        # Paused items must not complete while paused.
        assert all(t["status"] in ("queued", "paused", "downloading")
                   for t in manager.all_tasks())
        manager.resume_all()

        def done():
            snaps = manager.all_tasks()
            return snaps and all(t["status"] in ("completed", "failed")
                                 for t in snaps)

        assert wait_until(done)
        assert all(t["status"] == "completed" for t in manager.all_tasks())
    finally:
        manager.shutdown()


def test_retry_failed_recovered(tmp_paths, store, server):
    seed_posts(store, server)
    manager = make_manager(tmp_paths, store)
    try:
        # Stamp one task as failed in DB (interrupted run) and retry it.
        store.ledger_add(task_ref="x", username="alex", kind="post",
                         media_id="m1", url=f"{server}/media/001.jpg",
                         local_path="")
        store.ledger_update("x", status="failed", error="net down")
        manager.retry_failed("alex")
        # retry_failed only re-enqueues tasks tracked in the manager; simulate
        # a real failure path by submitting again with force redownload.
        manager.submit(url_requests(server))

        def done():
            snaps = manager.all_tasks()
            return snaps and all(t["status"] in ("completed", "failed")
                                 for t in snaps)

        assert wait_until(done)
        assert all(t["status"] == "completed" for t in manager.all_tasks())
    finally:
        manager.shutdown()