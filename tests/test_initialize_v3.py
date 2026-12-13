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

def test_runtime_configuration(tmp_path):
    engine,db,c=start(initialize_v3(tmp_path/'game.db'))
    try:
        c.configure(8)
        c.configure_timers(2,4,True)
        with db.transaction() as tx:
            m=tx.models
            row=tx.require(m.SessionRuntime,c.session_id)
            settings=tx.require(m.AppSettings,1)
            original=tx.require(m.GameSession,c.session_id)
            for r in (row,settings):
                assert (r.truth_sectors,r.truth_seconds,r.dare_seconds,r.override_dare)==(8,120,240,1)
            assert (original.truth_sectors,original.truth_seconds,original.dare_seconds,original.override_dare)==(4,60,180,0)
    finally:
        engine.dispose()

def test_runtime_configuration_rollback(tmp_path):
    from database.repository import ConstraintViolation
    engine,db,c=start(initialize_v3(tmp_path/'game.db'))
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER fail_settings BEFORE UPDATE ON app_settings BEGIN SELECT RAISE(ABORT,'failure'); END")
        old=c.state
        with pytest.raises(ConstraintViolation):
            c.configure(8)
        assert c.state is old
        with db.transaction() as tx:
            assert tx.require(tx.models.SessionRuntime,c.session_id).truth_sectors==4
            assert tx.require(tx.models.AppSettings,1).truth_sectors==4
    finally:
        engine.dispose()

def test_acknowledgement_and_rollback(tmp_path):
    from database.repository import ConstraintViolation
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.spin()
        c.abort()
        old=c.state
        key=c.round_id
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER fail_ack BEFORE UPDATE ON session_runtime BEGIN SELECT RAISE(ABORT,'failure'); END")
        with pytest.raises(ConstraintViolation):
            c.advance()
        assert c.state is old and c.round_id==key
        with db.transaction() as tx:
            assert tx.require(tx.models.SessionRuntime,c.session_id).last_acknowledged_round==0
        with engine.begin() as conn:
            conn.exec_driver_sql('DROP TRIGGER fail_ack')
        c.advance()
        assert c.state.round_number==2 and c.round_id is None
        with db.transaction() as tx:
            assert tx.require(tx.models.SessionRuntime,c.session_id).last_acknowledged_round==1
        with pytest.raises(RuntimeError):
            c.session_store.acknowledge_round(c.session_id,key,1)
        assert report(path)[1]
    finally:
        engine.dispose()

def test_runtime_diagnostics(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        output,ok=report(path)
        assert ok and 'SESSION RUNTIME' in output and 'last_acknowledged_round' in output
        with engine.begin() as conn:
            conn.exec_driver_sql('UPDATE session_runtime SET last_acknowledged_round=99')
        output,ok=report(path)
        assert not ok and 'FAIL  Runtime acknowledgement' in output
    finally:
        engine.dispose()

def test_recovery_snapshot_phases(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    assert read_snapshot(path) is None
    engine,db,c=start(path)
    try:
        c.configure(8)
        assert read_snapshot(path).phase=='READY'
        c.spin()
        assert read_snapshot(path).phase=='SPINNING'
        c._reveal(c.state.round_number,c.state.selection)
        assert read_snapshot(path).phase=='RESPONDING'
        c.pause_timer()
        assert read_snapshot(path).rounds[-1].record['paused_remaining_seconds'] is not None
        c.end_response()
        c.set_vote(0,1)
        assert read_snapshot(path).phase=='VOTING'
        c.submit_draft()
        snapshot=read_snapshot(path)
        assert snapshot.phase=='ROUND_COMPLETE'
        assert snapshot.rounds[-1].vote['score_delta']==100
        c.advance()
        assert read_snapshot(path).phase=='READY'
        c.end()
        assert read_snapshot(path) is None
    finally:
        engine.dispose()

def test_recovery_immutable_and_read_only(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        before=path.read_bytes()
        snapshot=read_snapshot(path)
        with pytest.raises(TypeError):
            snapshot.runtime['truth_sectors']=0
        with pytest.raises(TypeError):
            snapshot.participants[0]['present']=0
        assert read_snapshot(path)==snapshot
        assert path.read_bytes()==before
    finally:
        engine.dispose()

def test_recovery_legacy(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v2(tmp_path/'game.db')
    engine,db,c=start(path)
    engine.dispose()
    initialize_v3(path,migrate=True)
    assert read_snapshot(path).phase=='LEGACY'

def test_recovery_rejects_acknowledged_open_round(tmp_path):
    from database.recovery import read_snapshot, RecoveryError
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.spin()
        with engine.begin() as conn:
            conn.exec_driver_sql('UPDATE session_runtime SET last_acknowledged_round=1')
        before=path.read_bytes()
        with pytest.raises(RecoveryError,match='Open round'):
            read_snapshot(path)
        assert path.read_bytes()==before
    finally:
        engine.dispose()
