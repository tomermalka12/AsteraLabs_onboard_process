#!/bin/sh
set -eu

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
PYTHON="$PROJECT_ROOT/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
    printf '%s\n' "Python environment not found at $PYTHON." \
        "From the project root, run:" \
        "  python3 -m venv .venv" \
        "  .venv/bin/python -m pip install -r backend/requirements.txt"
    exit 1
fi

cd "$PROJECT_ROOT/backend"
exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
