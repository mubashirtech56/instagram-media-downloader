#!/usr/bin/env bash
# Rebuild only the native C++ module (fast iteration on C++ code).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && cd .. && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"
if [ ! -x "$VENV/bin/cmake" ]; then
    echo "No virtual environment found - run ./build.sh first." >&2
    exit 1
fi

export VIRTUAL_ENV="$VENV"

if [ ! -f "$ROOT/build/CMakeCache.txt" ]; then
    "$VENV/bin/cmake" -S "$ROOT" -B "$ROOT/build" -DCMAKE_BUILD_TYPE=Release
fi

JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
"$VENV/bin/cmake" --build "$ROOT/build" --parallel "$JOBS"
"$VENV/bin/cmake" --install "$ROOT/build"
echo "C++ module rebuilt."