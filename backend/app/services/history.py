"""Local, bounded storage for completed run summaries, not subprocess logs."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

MAX_RUNS = 100
DEFAULT_DB = Path(__file__).resolve().parents[3] / ".run-history" / "runs.sqlite3"


@contextmanager
def _database():
    path = Path(os.environ.get("ASTERA_RUN_HISTORY_DB") or DEFAULT_DB).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, started_at REAL NOT NULL, snapshot TEXT NOT NULL
        )""")
        yield db


def save(snapshot):
    with _database() as db:
        db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                   (snapshot["id"], snapshot["started_at"], json.dumps(snapshot)))
        db.execute("""DELETE FROM runs WHERE id IN (
            SELECT id FROM runs ORDER BY started_at DESC, id DESC LIMIT -1 OFFSET ?
        )""", (MAX_RUNS,))


def recent_runs():
    with _database() as db:
        return [json.loads(row[0]) for row in db.execute(
            "SELECT snapshot FROM runs ORDER BY started_at DESC, id DESC LIMIT ?", (MAX_RUNS,)
        )]
