#!/usr/bin/env bash
# Build the application: create a virtualenv, install Python dependencies and
# compile the native C++ module.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
VENV="$ROOT/.venv"
export VIRTUAL_ENV="$VENV"

if [ ! -d "$VENV" ]; then
    echo "[1/4] Creating virtual environment…"
    "$PYTHON" -m venv "$VENV"
fi

echo "[2/4] Installing Python dependencies…"
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install -r "$ROOT/requirements.txt"

echo "[3/4] Building the C++ performance module (pybind11)…"
"$VENV/bin/cmake" -S "$ROOT" -B "$ROOT/build" -DCMAKE_BUILD_TYPE=Release
"$VENV/bin/cmake" --build "$ROOT/build" --parallel "$(nproc 2>/dev/null || echo 4)"
"$VENV/bin/cmake" --install "$ROOT/build"

echo "[4/4] Build finished."
"$VENV/bin/python" -c "import sys; sys.path.insert(0,'src/python'); from app import native; print('Native primitives:', native.available())"