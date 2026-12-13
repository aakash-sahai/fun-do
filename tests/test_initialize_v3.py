import pytest
from contextlib import closing
from database.connection import connect, make_engine
from database.initialize_v2 import initialize_v2, MigrationRequired
from database.initialize_v3 import initialize_v3
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from database.diagnostics import report

def start(path):
    engine=make_engine(path)
    db=Database(engine)
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('APPC','2')
    return engine,db,c

def test_fresh_v3(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    assert initialize_v3(path)==path
    engine,db,c=start(path)
    try:
        with db.transaction() as tx:
            row=tx.require(tx.models.SessionRuntime,c.session_id)
            assert (row.truth_sectors,row.truth_seconds,row.dare_seconds,row.override_dare,row.last_acknowledged_round)==(4,60,180,0,0)
        assert report(path)[1]
    finally:
        engine.dispose()

def test_migrate_legacy_active(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    engine,db,c=start(path)
    sid=c.session_id
    engine.dispose()
    with pytest.raises(MigrationRequired):
        initialize_v3(path)
    initialize_v3(path,migrate=True)
    backup=path.with_name(path.name+'.v2.bak')
    with closing(connect(backup)) as old, closing(connect(path)) as new:
        assert old.execute('PRAGMA user_version').fetchone()[0]==2
        assert new.execute('PRAGMA user_version').fetchone()[0]==3
        for table in ('game_sessions','session_participants','game_rounds','round_votes','leaderboard','questions','question_banks'):
            assert [tuple(r) for r in old.execute('SELECT * FROM '+table)]==[tuple(r) for r in new.execute('SELECT * FROM '+table)]
        assert not new.execute('SELECT * FROM session_runtime').fetchall()
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        assert c.unfinished_session[0]==sid
        c.abandon_previous(sid,confirmed=True)
        c.start('APPC','3')
        with db.transaction() as tx:
            assert tx.get(tx.models.SessionRuntime,c.session_id) is not None
        assert report(path)[1]
    finally:
        engine.dispose()

def test_existing_backup_blocks_migration(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    original=path.read_bytes()
    backup=path.with_name(path.name+'.v2.bak')
    backup.write_bytes(b'keep')
    with pytest.raises(FileExistsError):
        initialize_v3(path,migrate=True)
    assert path.read_bytes()==original and backup.read_bytes()==b'keep'

def test_failed_upgrade_preserves_original(tmp_path,monkeypatch):
    import database.initialize_v3 as module
    path=initialize_v2(tmp_path/'game.db')
    original=path.read_bytes()
    def fail(conn):
        raise RuntimeError('injected failure')
    monkeypatch.setattr(module,'upgrade',fail)
    with pytest.raises(RuntimeError,match='injected'):
        initialize_v3(path,migrate=True)
    assert path.read_bytes()==original
    assert path.with_name(path.name+'.v2.bak').exists()
    assert not list(tmp_path.glob('*.tmp'))
