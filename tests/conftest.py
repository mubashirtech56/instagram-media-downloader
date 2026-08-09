import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC = Path(__file__).resolve().parents[1] / "src" / "python"
sys.path.insert(0, str(SRC))


@pytest.fixture()
def tmp_paths(tmp_path):
    """Isolated app-wide paths in a temporary directory."""
    cfg = tmp_path / "config"
    data = tmp_path / "data"
    dl = tmp_path / "downloads"
    cfg.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    os.environ["IGDOWN_CONFIG_DIR"] = str(cfg)
    os.environ["IGDOWN_DATA_DIR"] = str(data)
    os.environ["IGDOWN_DOWNLOADS_DIR"] = str(dl)
    from app.config.paths import paths
    paths._downloads_root = dl
    paths.config_dir = cfg
    paths.data_dir = data
    paths.settings_file = cfg / "settings.json"
    paths.logs_dir = data / "logs"
    paths.db_file = data / "igdown.db"
    paths.thumbnail_dir = data / "thumbnails"
    paths.ensure()
    return paths


@pytest.fixture()
def store(tmp_paths):
    from app.database.db import Database, Store
    db = Database(tmp_paths.db_file)
    db.migrate()
    try:
        yield Store(db)
    finally:
        db.close()