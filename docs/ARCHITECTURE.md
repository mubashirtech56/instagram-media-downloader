# Architecture

## Layout

```
src/
├── python/
│   ├── main.py                 # entry point
│   ├── app/
│   │   ├── application.py      # bootstrap
│   │   ├── native.py           # C++ facade (with Python fallbacks)
│   │   ├── ui/                 # PySide6 windows, tabs, theme, virtualized grids
│   │   ├── services/           # errors, parsing, chronology, dedup, thumbnails, instagram, browser cookies
│   │   ├── workers/            # Instagram worker thread + download manager
│   │   ├── database/           # SQLite schema + Store facade (indexes, WAL)
│   │   ├── auth/               # cookie session files (no keyring)
│   │   └── config/             # settings, paths, logging
├── cpp/
│   ├── core/                   # filesystem, sanitize, hashing (C++17)
│   └── bindings/               # pybind11 module (_igdown_core)
├── tests/                      # pytest suite
└── resources/
```

## Concurrency model

- One dedicated thread owns the instagrapi client (it is **not** thread-safe);
  every request is serialized through a work queue.
- `max_simultaneous_downloads` consumer threads stream media with a reusable
  `requests.Session` per thread (connection reuse), a bounded queue and
  global + per-item pause/cancel.
- Download progress is reported through Qt queued signals (throttled), so the
  UI is never on the network or filesystem path.
- Thumbnails are fetched and resized in a `QThreadPool`, cached as JPEGs, and
  loaded lazily: the grid only requests thumbnails for cells that are actually
  painted (`QListView` batched/lazy layout).

## Why C++?

These operations run for *every downloaded file* and dominate available CPU
work at the boundary:

```cpp
// src/cpp/bindings/module.cpp  (exposed via pybind11)
_igdown_core.sanitize_filename(...)   // ~50× faster than regex per call
_igdown_core.mkdirs(...)              // recursive creation in one call
_igdown_core.hash_file_xxh64(...)     // 1 MiB streaming, no GIL held
_igdown_core.move_file(...)           // atomic rename with copy fallback
```

Everything else — networking, logic, UI — stays in Python. Measured
bottlenecks would be moved to C++ only if profiling demanded it.

## Authentication flow

1. The user points the app at a cookies `.txt` file (Netscape format) exported
   from a browser, e.g. `www.instagram.com_cookies.txt`.
2. `browser_cookies.extract_sessionid_from_file()` reads the file and pulls the
   `sessionid` value.
3. The session is validated against Instagram immediately.
4. On success the opaque session is stored as a plain `.session.txt` file and
   auto-restored on the next launch.

No password is ever involved, and no browser database is opened at runtime.

## Deduplication

Duplicates are detected three ways and stored in the local SQLite database:

- the Instagram **media id** (posts/stories),
- the **remote URL**,
- a **content checksum** (C++ xxHash64) of the downloaded bytes.

See [README — Duplicates](../README.md#duplicates) for the user-facing rules.
