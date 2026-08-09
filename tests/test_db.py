"""Database operations: upserts, filtering, status transitions, indexes."""

import datetime


def _insert_media(store, username="alex", media_id="m1", media_type=1,
                  taken=None, status="pending", url=""):
    store.upsert_media(
        username=username, media_id=media_id, media_type=media_type,
        remote_url=url or f"http://cdn/x/{media_id}",
        taken_at=taken or "2026-08-09T10:00:00+00:00", status=status)


def test_profile_upsert_and_get(store):
    store.upsert_profile(username="alex", pk="123", display_name="Alex",
                         biography="hi", followers=10, following=5,
                         post_count=3, is_private=True)
    row = store.get_profile("alex")
    assert row["username"] == "alex"
    assert row["is_private"] == 1
    assert row["followers"] == 10


def test_media_upsert_is_merge(store):
    _insert_media(store)
    _insert_media(store, media_type=2)  # same id, different type
    rows = store.get_media("alex", "all")
    assert len(rows) == 1


def test_media_filter_pictures_videos(store):
    _insert_media(store, "alex", "img1", 1)
    _insert_media(store, "alex", "vid1", 2)
    _insert_media(store, "alex", "alb1", 8)
    assert {r["media_id"] for r in store.get_media("alex", "pictures")} == {"img1", "alb1"}
    assert {r["media_id"] for r in store.get_media("alex", "videos")} == {"vid1", "alb1"}
    assert len(store.get_media("alex", "all")) == 3


def test_ordering_newest_first(store):
    _insert_media(store, "alex", "old", taken="2026-01-01T00:00:00+00:00")
    _insert_media(store, "alex", "new", taken="2026-12-01T00:00:00+00:00")
    ids = [r["media_id"] for r in store.get_media("alex", "all")]
    assert ids == ["new", "old"]


def test_media_lifecycle_status(store):
    _insert_media(store, "alex", "m1", status="pending")
    assert store.is_media_downloaded("alex", "m1") is False
    store.mark_media_downloaded("alex", "m1", "/a/b.jpg", 123, "abcd")
    assert store.is_media_downloaded("alex", "m1") is True
    store.mark_media_failed("alex", "m1", "boom")
    assert store.is_media_downloaded("alex", "m1") is False
    rows = store.pending_media("alex")
    assert rows[0]["media_id"] == "m1"


def test_checksum_lookup(store):
    _insert_media(store, "alex", "m1", status="pending")
    store.mark_media_downloaded("alex", "m1", "/x.jpg", 9, "hash_abc")
    row = store.media_by_checksum("hash_abc")
    assert row is not None and row["local_path"] == "/x.jpg"
    assert store.media_by_checksum("nope") is None


def test_stories_recorded_and_deduped(store):
    store.upsert_story(username="alex", story_id="s1", media_type=1,
                       remote_url="http://x/s1")
    assert store.is_story_downloaded("alex", "s1") is False
    store.mark_story_downloaded("alex", "s1", "/s/s1.jpg", 55, "chk")
    assert store.is_story_downloaded("alex", "s1") is True
    assert len(store.get_stories("alex", "all")) == 1


def test_session_state_metadata(store):
    assert store.session_state("alex") is None
    store.set_session_state("alex", "active")
    assert store.session_state("alex") == "active"
    assert store.active_session_username() == "alex"
    store.set_session_state("alex", "logged_out")
    assert store.active_session_username() is None


def test_download_ledger(store):
    store.ledger_add(task_ref="t1", username="alex", kind="post",
                     media_id="m1", url="http://x", local_path="")
    store.ledger_update("t1", status="downloading", progress=0.5, size=100)
    store.ledger_update("t1", status="completed", progress=1.0, size=100,
                        checksum="c")
    rows = store.get_ledger()
    assert rows[0]["task_ref"] == "t1"
    assert rows[0]["status"] == "completed"
    assert rows[0]["checksum"] == "c"


def test_retryable_failures(store):
    store.ledger_add(task_ref="t1", username="alex", kind="post",
                     media_id="m1", url="http://x", local_path="")
    store.ledger_add(task_ref="t2", username="bob", kind="post",
                     media_id="m2", url="http://y", local_path="")
    store.ledger_update("t1", status="failed", error="net")
    failed = store.retryable_failures()
    assert {r["task_ref"] for r in failed} == {"t1"}
    failed_alex = store.retryable_failures("alex")
    assert [r["task_ref"] for r in failed_alex] == ["t1"]


def test_touched_profiles_distinct(store):
    _insert_media(store, "alex")
    _insert_media(store, "bob", "m2")
    store.upsert_story(username="bob", story_id="s9", media_type=1,
                       remote_url="http://x/s9")
    profiles = store.touched_profiles()
    assert set(profiles) == {"alex", "bob"}