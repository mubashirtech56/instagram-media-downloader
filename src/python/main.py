#!/usr/bin/env python3
"""igdown — Instagram profile media downloader.

Run with:  python3 main.py   (or the project's ./run.sh script)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from app.application import run
except ModuleNotFoundError as exc:
    sys.stderr.write(f"Missing dependency: {exc}\n")
    sys.stderr.write("Install the environment with `./build.sh` or `pip install -r requirements.txt`\n")
    sys.exit(1)

if __name__ == "__main__":
    sys.exit(run())