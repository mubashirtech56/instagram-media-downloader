#!/usr/bin/env bash
# Launch the desktop application.
# Creates/uses the project virtualenv and builds the native module when needed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"

if [ ! -d "$VENV" ]; then
    echo "Virtual environment not found - running first-time build (./build.sh)…"
    bash "$ROOT/build.sh"
fi

NATIVE_PRESENT=$(ls "$ROOT"/src/python/app/native/_igdown_core*.so 2>/dev/null | head -1 || true)
if [ -z "$NATIVE_PRESENT" ]; then
    echo "Native module missing - building it…"
    VIRTUAL_ENV="$VENV" "$VENV/bin/cmake" -S "$ROOT" -B "$ROOT/build" -DCMAKE_BUILD_TYPE=Release
    "$VENV/bin/cmake" --build "$ROOT/build" --parallel "$(nproc 2>/dev/null || echo 4)"
    "$VENV/bin/cmake" --install "$ROOT/build"
fi

exec "$VENV/bin/python" "$ROOT/src/python/main.py" "$@"