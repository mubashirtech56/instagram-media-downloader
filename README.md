# Instagram Media Downloader

> Landing page: <https://mubashirtech56.github.io/instagram-media-downloader/>

A fast desktop application for downloading publicly accessible Instagram profile
media (posts, stories, profile pictures) and — only when your authenticated
account is legitimately allowed to access them — the media of private profiles
you follow or own.

- **Python** drives the GUI (PySide6), orchestration, SQLite and configuration.
- **C++** (exposed through **pybind11**) handles only the genuinely
  performance-sensitive primitives: filesystem operations, filename
  sanitization and large-file hashing.
- All network work runs off the GUI thread; the interface stays responsive
  while dozens of files download in parallel.

> **Respectful by design** — this tool never tries to bypass privacy settings,
> CAPTCHAs, rate limits or any access control Instagram enforces. It only ever
> downloads media the authenticated user is authorized to see, plus
> publicly-available media.

---

## Features

| Tab               | What it does                                                        |
| ----------------- | ------------------------------------------------------------------- |
| **HOME**          | Enter a username or profile URL, fetch the profile (picture, names, bio, follower/following/post counts, public/private status) and download the whole profile. |
| **POSTS**         | Media grid with *Pictures Only / Videos Only / Pictures + Videos* filter, Download All / Download New / Pause / Resume / Cancel. |
| **STORIES**       | Download stories your account is allowed to view, with picture/video filtering. |
| **PROFILE PICTURE** | Shows the current picture and saves the highest-quality version exposed by Instagram. |
| **DOWNLOADS**     | Live queue: progress, speed, ETA, pause/resume/cancel, retry failed. |
| **SETTINGS**      | Download folder, concurrency, filename template, auto username folders, media filter, theme, **cookies-`.txt` login & session management**, dependency status, cache/history cleanup. |

### File organization

```
Downloads/instagram/
└── username/
    ├── profile_picture/
    ├── posts/
    │   ├── 2026/
    │   ├── 2025/
    │   └── …
    └── stories/
```

Filenames are chronological and stable (`2026-08-09_001_post.jpg`), so sorting
by name equals sorting by time and the newest media always surfaces first in
the UI. Older media naturally sorts below newer media on disk.

---

## Installation

Requirements: **Python 3.10+**, a **C++17 compiler** (`g++`/`clang++`),
**CMake 3.16+**.

```bash
./build.sh          # creates .venv, installs deps, compiles the C++ module
./run.sh            # launches the app
```

For development:

```bash
source .venv/bin/activate
python -m pytest -q            # run the test suite
python src/python/main.py      # run with the venv active
```

Only the C++ module can be recompiled (after changing `src/cpp/`):

```bash
./scripts/build_cpp.sh
```

### Dependencies

| Package      | Purpose                              |
| ------------ | ------------------------------------ |
| PySide6      | Qt 6 GUI                             |
| instagrapi   | Instagram API / authentication       |
| pybind11     | Python ↔ C++ bridge                  |
| cryptography | decrypt Chromium `os_crypt` cookies  |
| requests     | resumable streaming downloads        |
| Pillow       | thumbnail resizing/caching           |
| cmake        | builds the C++ module                |

Optional: **FFmpeg** is shown in *Settings → dependency status* and is only
used if a media remux is ever genuinely required.

---

## Authentication — cookies only

Authentication uses **only cookies**. There is no username/password login and
no keyring. You give the app an Instagram `sessionid` you already have
(typically because you are logged in to instagram.com in a browser):

1. Open **SETTINGS → Instagram Session**.
2. Press **Open cookies file…** and choose your cookies export, e.g.
   `www.instagram.com_cookies.txt` (Netscape/cookies.txt format).
3. Press **Load Cookies & Validate**. The `sessionid` is read from the file
   and validated immediately; if Instagram accepts it, the opaque session is
   stored as a **`.session.txt`** file under the data dir and auto-restored on
   the next launch. *Clear Session & Log Out* removes the file.

Security rules enforced by the implementation:

- cookies/session JSON are **never** logged (a log filter drops them);
- no password, OAuth secret or keyring is involved anywhere;
- the raw cookies file is read once, at login time, and the cookie values are
  not persisted — only the opaque validated session;
- private-profile content is only reached when the cookie's account genuinely
  follows or owns it; there is no bypass of Instagram access controls.

See [docs/SECURITY.md](docs/SECURITY.md) for the full threat model.

### Public vs private

- **Public profiles** work without logging in (fetch + download everything).
- **Private profiles** are only reachable when your authenticated account
  genuinely follows or owns them. If you lack access you get a clear
  human-readable message — the app does not try to work around this.

---

## Usage

1. **HOME** → paste a username or a URL like
   `https://www.instagram.com/username/` → **Fetch Profile**.
2. The profile loads in HOME, and the media grids populate on **POSTS** and
   **STORIES** in the background.
3. **POSTS** → pick a filter → **Download New** (only not-yet-downloaded
   media) or **Download All**.
4. Track live progress in **DOWNLOADS**; pause/resume/cancel at any time.
5. Re-download an item by "un-doing" it with **Force Redownload** — the
   application never re-downloads identical media otherwise.

Duplicates are detected three ways and stored in the local SQLite database:

- the Instagram **media id** (posts/stories),
- the **remote URL**,
- a **content checksum** (C++ xxHash64) of the downloaded bytes.

### Configuring downloads

In **SETTINGS** you can change:

- **Download directory** (default `~/Downloads/instagram`)
- **Maximum simultaneous downloads** (1–16)
- **Filename template** — placeholders:
  `{username}` `{date}` `{seq}` `{kind}` `{media_id}` `{ext}`
- **Create username folders** on/off
- **Default media filter**
- **Theme** (dark / light)

---

## Architecture

The full design (module layout, concurrency model, C++ boundary and
authentication flow) is documented in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

**Concurrency model**

- One dedicated thread owns the instagrapi client (it is **not** thread-safe);
  every request is serialized through a work queue.
- `max_simultaneous_downloads` consumer threads stream media with a reusable
  `requests.Session` per thread (connection reuse), bounded queue and global +
  per-item pause/cancel.
- Download progress is reported through Qt queued signals (throttled), so the
  UI is never on the network or filesystem path.
- Thumbnails are fetched and resized in a `QThreadPool`, cached as JPEGs, and
  loaded lazily: the grid only requests thumbnails for cells that are actually
  painted (`QListView` batched/lazy layout).

**Why C++?** These operations run for *every downloaded file* and dominate
available CPU work at the boundary:

```cpp
// src/cpp/bindings/module.cpp  (exposed via pybind11)
_igdown_core.sanitize_filename(...)   // ~50× faster than regex per call
_igdown_core.mkdirs(...)              // recursive creation in one call
_igdown_core.hash_file_xxh64(...)     // 1 MiB streaming, no GIL held
_igdown_core.move_file(...)           // atomic rename with copy fallback
```

Everything else — networking, logic, UI — stays in Python. Measured
bottlenecks would be moved to C++ only if profiling demanded it.

---

## Troubleshooting

| Symptom                                   | Fix                                                            |
| ----------------------------------------- | -------------------------------------------------------------- |
| `ModuleNotFoundError: _igdown_core`       | Run `./build.sh` (the native module was not compiled).         |
| `externally-managed-environment` / PEP 668 | Use the project virtualenv via `./build.sh` / `run.sh`.        |
| *Session expired*                          | Re-export your browser cookies and reload them in SETTINGS. The old entry is cleared. |
| Cookies file has no `sessionid`            | Export the cookies while logged in at instagram.com and use a Netscape `.txt` export. |
| *Instagram is rate-limiting requests*     | Wait a few minutes; the app stops rather than hammering.       |
| *Private profile*                          | Only profiles the logged-in account follows/owns are accessible. |
| Slow thumbnails on first view              | Normal — they are cached after the first paint.                |
| FFmpeg missing                             | Not required for normal downloads; install only if a remux is needed. |

Debug logs: `~/.local/share/igdown/logs/app.log` (Linux/macOS) —
`%LOCALAPPDATA%\igdown\logs\app.log` (Windows) … Session/credential data is
never written to these logs.

---

## Security & privacy

Full details: [docs/SECURITY.md](docs/SECURITY.md).

- No fake login pages; login uses instagrapi's official HTTP endpoints.
- No passwords stored/logged anywhere; auth is cookies only.
- No session files, cookies, databases or secrets are tracked in Git
  (`.gitignore` covers `.venv/`, `*.db`, `*.session`, `cookies.txt`, logs,
  native `.so`).
- No CAPTCHA or rate-limit bypass, no private-account bypass, no undocumented
  access-control tricks.

## License

MIT — this project is for legitimate personal-archival use. Respect the
content you download and the platforms you use.