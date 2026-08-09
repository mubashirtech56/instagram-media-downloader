"""Duplicate detection: DB state + checksums + integration with the C++ hash."""

from pathlib import Path

from app.native import hash_file_xxh64
from app.services.dedup import Deduplicator, local_file_ok


def test_local_file_ok(tmp_path):
    p = tmp_path / "f.jpg"
    p.write_bytes(b"data" * 32)
    assert local_file_ok(str(p), p.stat().st_size) is True
    assert local_file_ok(str(p), p.stat().st_size + 1) is False
    assert local_file_ok(str(tmp_path / "missing"), None) is False


def test_already_downloaded_by_db(store):
    dedup = Deduplicator(store)
    store.upsert_media(username="alex", media_id="m1", media_type=1,
                       remote_url="http://x/1")
    assert dedup.already_downloaded("alex", "m1") is False
    store.mark_media_downloaded("alex", "m1", "/f.jpg", 10, "h")
    assert dedup.already_downloaded("alex", "m1") is True
    # stories use their own table
    store.upsert_story(username="alex", story_id="s1", media_type=2,
                       remote_url="http://y/1")
    assert dedup.already_downloaded("alex", "s1", kind="story") is False


def test_same_content_on_disk(store, tmp_path):
    dedup = Deduplicator(store)
    p = tmp_path / "one.jpg"
    p.write_bytes(b"identical-bytes" * 100)
    checksum = hash_file_xxh64(str(p))
    store.upsert_media(username="alex", media_id="m1", media_type=1,
                       remote_url="http://x/1")
    store.mark_media_downloaded("alex", "m1", str(p), p.stat().st_size, checksum)
    # Same content with a different id → should be flagged
    assert dedup.same_content_on_disk(checksum) == str(p)
    assert dedup.same_content_on_disk("ffffffffffffffff") is None


def test_hash_file_and_persistence(store, tmp_path):
    dedup = Deduplicator(store)
    p = tmp_path / "media.bin"
    p.write_bytes(b"contents" * 5000)
    checksum = dedup.hash_file(str(p))
    assert checksum and len(checksum) == 16
    dedup.record(username="alex", media_id="m9", local_path=str(p),
                 size=p.stat().st_size, checksum=checksum, kind="post")
    assert dedup.already_downloaded("alex", "m9") is True
    row = store.media_by_checksum(checksum)
    assert row is not None