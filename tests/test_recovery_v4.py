"""Read-only diagnostics and recovery across the v3-to-v4 boundary."""
from contextlib import closing
import pytest
from database.connection import connect, make_engine
from database.initialize_v3 import initialize_v3
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from database.recovery import read_snapshot, RecoveryError, main as recovery_main
from database.diagnostics import report, main as diagnostics_main
from engine.session_controller import SessionController

@pytest.fixture
def active_v3(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        controller=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        controller.start('APPC','2')
        yield path,controller
    finally:
        engine.dispose()

@pytest.mark.parametrize('phase',['READY','SPINNING'])
def test_snapshot_migration_parity(active_v3,phase):
    path,controller=active_v3
    if phase=='SPINNING':
        controller.spin()
    before=read_snapshot(path)
    assert before.phase==phase
    controller.session_store.database.engine.dispose()
    initialize_v4(path,migrate=True)
    original=path.read_bytes()
    assert read_snapshot(path)==before
    output,ok=report(path)
    assert ok and 'SESSION RUNTIME' in output
    assert 'PASS  Missing bank order' in output
    assert path.read_bytes()==original

def test_fresh_v4_read_only(tmp_path,capsys):
    path=initialize_v4(tmp_path/'game.db')
    original=path.read_bytes()
    assert read_snapshot(path) is None
    assert recovery_main(['--db',str(path)])==0
    assert 'NO ACTIVE SESSION' in capsys.readouterr().out
    assert diagnostics_main(['--db',str(path),'--audit'])==0
    assert 'AUDIT: PASS' in capsys.readouterr().out
    assert path.read_bytes()==original

@pytest.mark.parametrize('damage,expected',[
    ('missing_order','Missing bank order'),
    ('gap','Noncontiguous bank order'),
])
def test_audit_invalid_order(tmp_path,damage,expected):
    path=initialize_v4(tmp_path/'game.db')
    with closing(connect(path)) as c:
        c.execute("INSERT INTO bank_catalog(external_bank_id,mode) VALUES('math','DARE')")
        c.execute("INSERT INTO question_banks(bank_id,name,mode,external_bank_id,subject) VALUES(1,'Math','DARE','math','Math')")
        c.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(1,'D1','DARE','FRQ','Question')")
        c.execute("INSERT INTO question_bank_items VALUES(1,1,'DARE')")
        if damage=='gap':
            c.execute("INSERT INTO bank_item_order VALUES(1,1,2)")
        c.commit()
    original=path.read_bytes()
    output,ok=report(path,section='audit')
    assert not ok and 'FAIL  '+expected in output
    assert diagnostics_main(['--db',str(path),'--audit'])==1
    assert path.read_bytes()==original

def test_recovery_rejects_missing_order(active_v3):
    path,controller=active_v3
    controller.session_store.database.engine.dispose()
    initialize_v4(path,migrate=True)
    with closing(connect(path)) as c:
        c.execute("DROP TRIGGER freeze_bank_order_delete")
        c.execute("DELETE FROM bank_item_order")
        c.commit()
    original=path.read_bytes()
    with pytest.raises(RecoveryError,match='Missing bank order'):
        read_snapshot(path)
    assert recovery_main(['--db',str(path)])==1
    assert path.read_bytes()==original
