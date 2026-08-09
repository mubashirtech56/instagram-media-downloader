# Security & privacy

## Principles

- **No passwords.** Authentication is cookies-only. The app never asks for,
  stores, or logs a username/password pair, and no keyring is used.
- **No access-control bypass.** This tool never tries to bypass privacy
  settings, CAPTCHAs, rate limits or any access control Instagram enforces. It
  only ever downloads media the authenticated user is authorized to see, plus
  publicly-available media.
- **No fake login pages.** Login uses instagrapi's official HTTP endpoints.

## What is stored

| Artifact       | Location             | Note                                            |
| -------------- | -------------------- | ----------------------------------------------- |
| Session        | `<data dir>/.session.txt` | Plain opaque session restored on launch; removed by *Clear Session & Log Out*. |
| Settings       | `<config dir>/settings.json` | User preferences; may contain the last cookies file path used (not the session). |
| Database       | `<data dir>/igdown.db` | Download history, media ids, checksums.         |
| Logs           | `<data dir>/logs/`   | Cookies/session JSON are **filtered out**.      |
| Thumbnails     | `<data dir>/thumbnails/` | Local JPEG cache.                              |

Nothing is tracked in Git: `.gitignore` covers `.venv/`, `*.db`,
`*.session`, cookies files, logs and native `.so` artifacts.

## Cookies file handling

- The cookies `.txt` file is read once, at login time, to extract the
  `sessionid`.
- The raw cookies are **not** persisted — only the opaque validated session.
- Log filters drop cookie/session values before anything is written to disk.

## Reporting

If you find a security issue, please report it privately before disclosing it
publicly. Do **not** open a public issue with exploit details.