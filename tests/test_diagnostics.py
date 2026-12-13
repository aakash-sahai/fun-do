import sqlite3

import pytest

from database.diagnostics import main, report
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController


def test_missing_database_is_not_created(tmp_path,capsys):
    path=tmp_path/'missing.db'
    assert main(['--db',str(path)])==2
    assert not path.exists()


def test_empty_database(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    before=path.read_bytes()
    output,ok=report(path)
    assert ok and 'AUDIT: PASS' in output and 'SELECTED SESSION: none' in output
    assert path.read_bytes()==before


def test_live_diagnostics(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        callbacks=[]
        c=SessionController(data.randomizer,lambda delay,fn:callbacks.append(fn),
                            session_store=SessionStore(db,data))
        c.start('APPC','2')
        c.configure(8)
        c.spin()
        assert 'SPINNING' in report(path)[0]
        callbacks[-1]()
        assert report(path)[1]
        c.pause_timer()
        assert 'RESPONDING' in report(path,section='timer')[0]
        c.end_response()
        c.complete_votes(1,0,0)
        assert '100' in report(path,section='leaderboard')[0]
        c.end()
        assert report(path)[1]
        with sqlite3.connect(path) as conn:
            conn.execute('UPDATE game_rounds SET draft_up_count=1')
        output,ok=report(path,section='audit')
        assert not ok and 'FAIL  Round lifecycle' in output
        assert main(['--db',str(path),'--audit'])==1
    finally:
        engine.dispose()


def test_unknown_session(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    with pytest.raises(ValueError,match='Unknown session'):
        report(path,session_id=999)


def test_watch_interrupt(tmp_path,monkeypatch,capsys):
    path=initialize_v2(tmp_path/'game.db')
    def stop(seconds):
        raise KeyboardInterrupt
    monkeypatch.setattr('database.diagnostics.time.sleep',stop)
    assert main(['--db',str(path),'--watch'])==130
    assert 'AUDIT: PASS' in capsys.readouterr().out
