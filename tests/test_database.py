from contextlib import closing
from database.initialize import initialize
from database.connection import connect

def test_initialize(tmp_path):
    path = tmp_path / "test.db"
    initialize(path)
    initialize(path)
    with closing(connect(path)) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("SELECT count(*) FROM classes").fetchone()[0] == 0
