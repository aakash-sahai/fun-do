"""Create a new database or validate an existing one without overwriting it."""
import argparse
import sqlite3
from pathlib import Path
from contextlib import closing
from config import DB_PATH, SCHEMA_PATH
from database.connection import connect

def initialize(path=DB_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Build separately; exclusive creation prevents replacing existing data.
        with closing(sqlite3.connect(":memory:")) as source:
            source.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            with path.open("xb"):
                pass
            try:
                with closing(connect(path)) as target:
                    source.backup(target)
            except Exception:
                path.unlink()
                raise
    with closing(connect(path)) as conn:
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise RuntimeError("Unexpected schema version; migration required.")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Database integrity check failed.")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Foreign key check failed.")
        if not conn.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='leaderboard'").fetchone():
            raise RuntimeError("Missing leaderboard view.")
    return path

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()
    print(f"Database ready: {initialize(args.db)}")
