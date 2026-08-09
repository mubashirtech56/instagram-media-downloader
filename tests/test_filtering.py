"""Media filtering across the UI model and the store."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # noqa: E402

import pytest

from app.services.thumbnail import ThumbnailService
from app.ui.widgets.media_grid import MediaListModel


@pytest.fixture()
def model():
    from app.config.paths import paths
    thumb = ThumbnailService(paths.thumbnail_dir)
    model = MediaListModel(thumb, username="alex", kind="post")
    rows = [
        {"media_id": "i1", "media_type": 1, "status": "completed", "taken_at": "2026-08-09T00:00:00"},
        {"media_id": "v1", "media_type": 2, "status": "pending", "taken_at": "2026-08-08T00:00:00"},
        {"media_id": "a1", "media_type": 8, "status": "failed", "taken_at": "2026-08-07T00:00:00"},
    ]
    model.set_rows(rows)
    return model


def test_all_filter_shows_everything(model):
    model.set_filter("all")
    assert model.rowCount() == 3


def test_pictures_filter(model):
    model.set_filter("pictures")
    assert model.rowCount() == 2
    ids = {model.media_id_at(model.index(i, 0)) for i in range(model.rowCount())}
    assert ids == {"i1", "a1"}


def test_videos_filter(model):
    model.set_filter("videos")
    assert model.rowCount() == 1
    assert model.media_id_at(model.index(0, 0)) == "v1"


def test_rows_sorted_newest_first(model):
    model.set_filter("all")
    ids = [model.media_id_at(model.index(i, 0)) for i in range(model.rowCount())]
    assert ids == ["i1", "v1", "a1"]


def test_upsert_updates_status(model):
    model.upsert_row({"media_id": "v1", "media_type": 2,
                      "status": "completed", "taken_at": "2026-08-08T00:00:00"})
    row = model.row_at(model.index(0, 0))
    assert row["media_id"] == "i1"  # unaffected row
    model.update_status("v1", "completed", "2026-08-08_001_video.mp4")
    for i in range(model.rowCount()):
        r = model.row_at(model.index(i, 0))
        if r["media_id"] == "v1":
            assert r["status"] == "completed"


def test_clear(model):
    model.clear()
    assert model.rowCount() == 0