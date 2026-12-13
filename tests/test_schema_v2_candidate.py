import sqlite3
from pathlib import Path

def test_candidate_schema_builds():
    with sqlite3.connect(':memory:') as db:
        db.executescript(Path('database/schema_v2.sql').read_text())
        assert db.execute('PRAGMA user_version').fetchone() == (2,)
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        assert db.execute('SELECT truth_seconds,dare_seconds,truth_sectors FROM app_settings').fetchone() == (60,180,4)
        assert db.execute('SELECT count(*) FROM leaderboard').fetchone() == (0,)
