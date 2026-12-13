import pytest
from contextlib import closing
from database.connection import connect
from database.initialize_v2 import initialize_v2, MigrationRequired
from database.initialize_v3 import initialize_v3
from database.initialize_v4 import initialize_v4, validate_v4
from database.connection import make_engine
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController

def test_fresh_v4(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    assert initialize_v4(path)==path
    with closing(connect(path)) as c:
        validate_v4(c)
        assert c.execute('PRAGMA user_version').fetchone()[0]==4
        assert tuple(c.execute('SELECT class_id,truth_external_id,dare_external_id FROM session_preferences').fetchone())==(None,None,None)
    assert not path.with_name(path.name+'.v3.bak').exists()

@pytest.mark.parametrize('active',[True,False])
def test_migrate_history(tmp_path,active):
    path=initialize_v3(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        controller=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        controller.start('APPC','2')
        if not active:
            controller.end()
    finally:
        engine.dispose()
    original=path.read_bytes()
    with pytest.raises(MigrationRequired):
        initialize_v4(path)
    assert path.read_bytes()==original
    initialize_v4(path,migrate=True)
    with closing(connect(path.with_name(path.name+'.v3.bak'))) as old, closing(connect(path)) as new:
        assert old.execute('PRAGMA user_version').fetchone()[0]==3
        validate_v4(new)
        tables=[r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            assert [tuple(r) for r in old.execute('SELECT * FROM '+table)]==[tuple(r) for r in new.execute('SELECT * FROM '+table)]
        assert new.execute('SELECT count(*) FROM bank_item_order').fetchone()[0]==new.execute('SELECT count(*) FROM question_bank_items').fetchone()[0]

def test_backup_collision(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    original=path.read_bytes()
    backup=path.with_name(path.name+'.v3.bak')
    backup.write_bytes(b'keep')
    with pytest.raises(FileExistsError):
        initialize_v4(path,migrate=True)
    assert path.read_bytes()==original and backup.read_bytes()==b'keep'

def test_failed_upgrade(tmp_path,monkeypatch):
    import database.initialize_v4 as module
    path=initialize_v3(tmp_path/'game.db')
    original=path.read_bytes()
    def fail(conn):
        raise RuntimeError('injected')
    monkeypatch.setattr(module,'upgrade',fail)
    with pytest.raises(RuntimeError,match='injected'):
        initialize_v4(path,migrate=True)
    assert path.read_bytes()==original
    assert path.with_name(path.name+'.v3.bak').exists()
    assert not list(tmp_path.glob('*.tmp'))

def test_older_schema_refused(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    original=path.read_bytes()
    with pytest.raises(MigrationRequired):
        initialize_v4(path,migrate=True)
    assert path.read_bytes()==original

@pytest.mark.parametrize('suffix',['-wal','-shm','-journal'])
def test_sidecar_refused(tmp_path,suffix):
    path=initialize_v3(tmp_path/'game.db')
    original=path.read_bytes()
    path.with_name(path.name+suffix).touch()
    with pytest.raises(MigrationRequired):
        initialize_v4(path,migrate=True)
    assert path.read_bytes()==original

def test_invalid_order_detected(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    with closing(connect(path)) as c:
        c.execute("INSERT INTO bank_catalog(external_bank_id,mode) VALUES('math','DARE')")
        c.execute("INSERT INTO question_banks(bank_id,name,mode,external_bank_id,subject) VALUES(1,'Math','DARE','math','Math')")
        c.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(1,'D1','DARE','FRQ','Question')")
        c.execute("INSERT INTO question_bank_items VALUES(1,1,'DARE')")
        c.commit()
    with pytest.raises(RuntimeError,match='Missing bank order'):
        initialize_v4(path)
