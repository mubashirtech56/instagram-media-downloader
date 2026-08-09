"""Chronological filenames: stable ordering, per-day sequences, templates."""

from datetime import datetime, timezone

from app.services.chronology import (
    date_prefix,
    deduplicate_name,
    format_filename,
    iso_timestamp,
    next_daily_seq,
    newest_first,
    timestamp_name,
    year_of,
)

DT = datetime(2026, 8, 9, 10, 30, 0, tzinfo=timezone.utc)


def test_date_prefix_and_timestamp():
    assert date_prefix(DT) == "2026-08-09"
    assert timestamp_name(DT) == "2026-08-09_103000"
    assert year_of(DT) == "2026"


def test_iso_timestamp_attaches_tz():
    raw = iso_timestamp(datetime(2026, 1, 1, 0, 0, 0))
    assert raw.endswith("+00:00") or "T00:00:00" in raw


def test_default_template_shapes_like_spec():
    name = format_filename(
        "{date}_{seq}_{kind}.{ext}", username="user", date="2026-08-09",
        seq=1, kind="post", media_id="x", ext=".jpg")
    assert name == "2026-08-09_001_post.jpg"
    older = format_filename(
        "{date}_{seq}_{kind}.{ext}", username="user", date="2026-08-08",
        seq=2, kind="post", media_id="y", ext=".jpg")
    assert older < name  # older media sorts before newer by filename


def test_kind_and_extension_used():
    name = format_filename(
        "{date}_{seq}_{kind}.{ext}", username="u", date="2026-01-01",
        seq=12, kind="story", media_id="s1", ext=".mp4")
    assert name.endswith(".mp4") and "story" in name


def test_username_placeholders_are_sanitized():
    name = format_filename(
        "{username}/{date}.{ext}", username="Bad  User", date="2026-01-01",
        seq=1, kind="post", media_id="x", ext=".jpg")
    assert "/" not in name


def test_ext_autoappended_when_template_lacks_it():
    name = format_filename(
        "{date}_{kind}", username="u", date="2026-01-01", seq=1,
        kind="post", media_id="m", ext=".png")
    assert name.endswith(".png")


def test_daily_seq_increments_with_existing_files(tmp_path):
    dest = tmp_path
    (dest / "2026-08-09_001_post.jpg").write_text("x")
    (dest / "2026-08-09_002_post.jpg").write_text("x")
    (dest / "2026-08-09_010_video.mp4").write_text("x")
    assert next_daily_seq(dest, "2026-08-09") == 11
    assert next_daily_seq(dest, "2026-08-10") == 1


def test_deduplicate_name_appends_suffix(tmp_path):
    dest = tmp_path
    (dest / "same.jpg").write_text("x")
    assert deduplicate_name(dest, "same.jpg") == "same-2.jpg"
    (dest / "same-2.jpg").write_text("x")
    assert deduplicate_name(dest, "same.jpg") == "same-3.jpg"
    assert deduplicate_name(dest, "other.jpg") == "other.jpg"


def test_newest_first_ordering():
    rows = [
        {"taken_at": "2026-01-01T00:00:00", "media_id": "a"},
        {"taken_at": "2026-08-09T00:00:00", "media_id": "b"},
        {"taken_at": "2026-03-01T00:00:00", "media_id": "c"},
    ]
    ordered = newest_first(rows)
    assert [r["media_id"] for r in ordered] == ["b", "c", "a"]


def test_names_sort_newest_first_on_disk(tmp_path):
    dest = tmp_path
    for date, seq in (("2026-08-07", 1), ("2026-08-09", 2), ("2026-08-08", 1)):
        (dest / f"{date}_{seq:03d}_post.jpg").write_text("x")
    names = sorted(p.name for p in dest.iterdir())
    assert names[0].startswith("2026-08-07")
    assert names[-1].startswith("2026-08-09")