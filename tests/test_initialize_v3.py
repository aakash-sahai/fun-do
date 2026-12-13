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


def test_recover_ready_restores_context(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.configure(8)
        c.configure_timers(2,4,True)
        c.set_present(c.state.present[:3])
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        c.advance()
        expected=c.state
        sid=c.session_id
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        before=path.read_bytes()
        restored.recover_ready(sid)
        assert path.read_bytes()==before
        for key in ('phase','class_name','period','round_number','scores','present','truth_sectors','truth_duration','dare_duration','override_dare_duration'):
            assert getattr(restored.state,key)==getattr(expected,key)
        assert restored.session_id==sid and restored.round_id is None
        assert restored.randomizer is not data.randomizer
        restored.end()
        assert restored.randomizer is data.randomizer
        assert restored.session_store.master_data is data
        restored.start('New','3')
        assert all(score==0 for _,score in restored.state.scores)
    finally:
        engine.dispose()

def test_recover_ready_rejects_open_round(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.spin()
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        old=restored.state
        with pytest.raises(RuntimeError,match='Only READY'):
            restored.recover_ready(c.session_id)
        assert restored.state is old and restored.session_id is None
        assert restored.session_store.master_data is data
    finally:
        engine.dispose()

def test_recover_ready_historical_bank(tmp_path):
    from pathlib import Path
    path=initialize_v3(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        historical=load_startup(db,dare_package=Path(__file__).parent/'fixtures'/'APPC_Sample_QB.zip')
        c=SessionController(historical.randomizer,lambda *args:None,session_store=SessionStore(db,historical))
        c.start('Historical','2')
        startup=load_startup(db)
        assert historical.dare_id!=startup.dare_id
        restored=SessionController(startup.randomizer,lambda *args:None,session_store=SessionStore(db,startup))
        restored.recover_ready(c.session_id)
        assert restored.master_data.dare_id==historical.dare_id
        assert restored.loaded_dare_bank==historical.dare
        restored.end()
        assert restored.loaded_dare_bank==startup.dare
    finally:
        engine.dispose()


def test_recover_spin_preserves_selection(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.configure(8)
        c.configure_timers(2,4,True)
        c.spin()
        original=c.state.selection
        key=c.round_id
        c.set_present(c.state.present[1:])
        data=load_startup(db)
        scheduled=[]
        restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),
                                   session_store=SessionStore(db,data))
        restored.recover_spin(c.session_id)
        assert restored.state.selection==original
        assert restored.round_id==key
        assert restored.state.present==c.state.present
        assert restored.state.round_labels==c.state.round_labels
        assert restored.state.phase.value=='QUESTION_REVEALED'
        assert restored.state.timer.total==120
        assert len(scheduled)==1
        snapshot=read_snapshot(path)
        assert snapshot.phase=='RESPONDING' and len(snapshot.rounds)==1
        assert snapshot.rounds[0].record['round_id']==key
        with pytest.raises(RuntimeError):
            restored.recover_spin(c.session_id)
    finally:
        engine.dispose()

def test_recover_spin_write_failure(tmp_path):
    from database.repository import ConstraintViolation
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.spin()
        data=load_startup(db)
        scheduled=[]
        restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),
                                   session_store=SessionStore(db,data))
        old=restored.state
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER fail_reveal BEFORE UPDATE ON game_rounds BEGIN SELECT RAISE(ABORT,'failure'); END")
        with pytest.raises(ConstraintViolation):
            restored.recover_spin(c.session_id)
        assert restored.state is old and restored.session_id is None
        assert restored.session_store.master_data is data and not scheduled
        assert read_snapshot(path).phase=='SPINNING'
        with engine.begin() as conn:
            conn.exec_driver_sql('DROP TRIGGER fail_reveal')
        restored.recover_spin(c.session_id)
        assert read_snapshot(path).phase=='RESPONDING'
    finally:
        engine.dispose()

def test_recover_spin_rejects_full_snapshot_mismatch(tmp_path):
    from database.recovery import RecoveryError
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.configure(0)
        c.spin()
        with engine.begin() as conn:
            conn.exec_driver_sql('DROP TRIGGER frozen_round_selection')
            conn.exec_driver_sql("UPDATE game_rounds SET question_snapshot_json=json_set(question_snapshot_json,'$.correct_answer','tampered')")
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        old=restored.state
        with pytest.raises(RecoveryError,match='Full question snapshot'):
            restored.recover_spin(c.session_id)
        assert restored.state is old and restored.session_id is None
    finally:
        engine.dispose()


@pytest.mark.parametrize('paused',[False,True])
def test_recover_timer_remaining(tmp_path,paused):
    from datetime import datetime,timezone,timedelta
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        epoch=datetime(2026,1,1,tzinfo=timezone.utc)
        c.clock=lambda:100
        c.wall_clock=lambda:epoch
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.extend_timer()
        c.clock=lambda:110
        c.wall_clock=lambda:epoch+timedelta(seconds=10)
        if paused:
            c.pause_timer()
        snapshot=read_snapshot(path)
        data=load_startup(db)
        scheduled=[]
        restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),
            clock=lambda:500,wall_clock=lambda:epoch+timedelta(seconds=40),
            session_store=SessionStore(db,data))
        before=path.read_bytes()
        restored.recover_timer(c.session_id)
        assert restored.state.selection==c.state.selection
        assert restored.state.timer.total==90
        assert restored.state.timer.remaining(500)==(80 if paused else 50)
        assert restored.state.timer.paused==paused
        assert len(scheduled)==(0 if paused else 1)
        assert read_snapshot(path)==snapshot and path.read_bytes()==before
    finally:
        engine.dispose()

@pytest.mark.parametrize('ghost',[False,True])
def test_recover_timer_expired(tmp_path,ghost):
    from datetime import datetime,timezone,timedelta
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        epoch=datetime(2026,1,1,tzinfo=timezone.utc)
        c.clock=lambda:100
        c.wall_clock=lambda:epoch
        c.configure(8)
        if ghost:
            c.set_present(c.state.present[:1])
            # Select Ghost deterministically using the existing randomizer RNG.
            class Rng:
                def randrange(self,n):
                    return 1 if n==2 else 0
                def choice(self,items):
                    return items[0]
            c.randomizer.rng=Rng()
        c.spin()
        assert c.state.selection.is_ghost==ghost
        c._reveal(c.state.round_number,c.state.selection)
        snapshot=read_snapshot(path)
        data=load_startup(db)
        scheduled=[]
        restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),
            clock=lambda:500,wall_clock=lambda:epoch+timedelta(seconds=60),
            session_store=SessionStore(db,data))
        restored.recover_timer(c.session_id)
        assert restored.state.phase.value==('ROUND_COMPLETE' if ghost else 'VOTING')
        assert restored.state.timer.finished and not scheduled
        assert restored.state.scores==c.state.scores
        after=read_snapshot(path)
        assert after.rounds[-1].record['phase']==('GHOST_COMPLETE' if ghost else 'VOTING')
        assert after.rounds[-1].record['revealed_at']==snapshot.rounds[-1].record['revealed_at']
        assert after.rounds[-1].vote is None
    finally:
        engine.dispose()

def test_recover_expired_timer_rollback(tmp_path):
    from datetime import datetime,timezone,timedelta
    from database.repository import ConstraintViolation
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        epoch=datetime(2026,1,1,tzinfo=timezone.utc)
        c.wall_clock=lambda:epoch
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,
            wall_clock=lambda:epoch+timedelta(seconds=120),session_store=SessionStore(db,data))
        old=restored.state
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER fail_expire BEFORE UPDATE ON game_rounds BEGIN SELECT RAISE(ABORT,'failure'); END")
        with pytest.raises(ConstraintViolation):
            restored.recover_timer(c.session_id)
        assert restored.state is old and restored.session_id is None
        assert read_snapshot(path).phase=='RESPONDING'
        with engine.begin() as conn:
            conn.exec_driver_sql('DROP TRIGGER fail_expire')
        restored.recover_timer(c.session_id)
        assert read_snapshot(path).phase=='VOTING'
    finally:
        engine.dispose()


def voting_recovery_fixture(path):
    engine,db,c=start(path)
    c.configure(8)
    c.spin()
    c._reveal(c.state.round_number,c.state.selection)
    c.end_response()
    return engine,db,c

def recover_voting_controller(db,c):
    data=load_startup(db)
    scheduled=[]
    restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),
                               session_store=SessionStore(db,data))
    restored.recover_voting(c.session_id)
    assert not scheduled
    return restored

def test_recover_voting_invalid_draft_and_submit(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=voting_recovery_fixture(path)
    try:
        c.set_vote(0,99)
        c.set_vote(1,2)
        c.set_vote(2,1)
        before=read_snapshot(path)
        restored=recover_voting_controller(db,c)
        assert read_snapshot(path)==before
        assert restored.state.selection==c.state.selection
        assert restored.state.round_labels==c.state.round_labels
        assert restored.state.timer.finished
        assert restored.state.draft_votes==(99,2,1)
        assert restored.state.scores==c.state.scores
        with pytest.raises(ValueError):
            restored.submit_draft()
        assert read_snapshot(path)==before
        for i,n in enumerate((1,0,0)):
            restored.set_vote(i,n)
        restored.submit_draft()
        assert restored.state.round_score==100
        assert read_snapshot(path).rounds[-1].vote['score_delta']==100
        with pytest.raises(RuntimeError):
            restored.submit_draft()
        assert report(path)[1]
    finally:
        engine.dispose()

def test_recover_voting_teacher_evaluation(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=voting_recovery_fixture(path)
    try:
        c.set_present((c.state.selection.student,))
        restored=recover_voting_controller(db,c)
        assert restored.state.teacher_evaluation and restored.state.eligible_voters==1
        restored.evaluate_single_player(1,selection=restored.state.selection)
        assert restored.state.round_score==50
        from database.recovery import read_snapshot
        assert read_snapshot(path).rounds[-1].vote['evaluation_source']=='TEACHER'
    finally:
        engine.dispose()

@pytest.mark.parametrize('command',['skip_scoring','abort'])
def test_recover_voting_skip_or_abort(tmp_path,command):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=voting_recovery_fixture(path)
    try:
        c.set_vote(0,1)
        c.set_present(tuple(s for s in c.state.present if s!=c.state.selection.student))
        restored=recover_voting_controller(db,c)
        assert restored.state.present==c.state.present
        assert restored.state.draft_votes==(1,0,0)
        with pytest.raises(ValueError):
            restored.submit_draft()
        getattr(restored,command)()
        snapshot=read_snapshot(path)
        assert snapshot.rounds[-1].record['phase']=='SKIPPED'
        assert snapshot.rounds[-1].vote is None
        assert restored.state.scores==c.state.scores
        restored.advance()
        assert read_snapshot(path).phase=='READY'
    finally:
        engine.dispose()


@pytest.mark.parametrize('kind',['scored','skipped','aborted','ghost'])
def test_recover_completed_round(tmp_path,kind):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.configure(8)
        if kind=='ghost':
            c.set_present(c.state.present[:1])
            class Rng:
                def randrange(self,n): return 1 if n==2 else 0
                def choice(self,items): return items[0]
            c.randomizer.rng=Rng()
        c.spin()
        if kind=='aborted':
            c.abort()
        else:
            c._reveal(c.state.round_number,c.state.selection)
            c.end_response()
            if kind=='scored':
                c.complete_votes(1,0,0)
            elif kind=='skipped':
                c.skip_scoring()
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:pytest.fail('Unexpected callback'),
                                   session_store=SessionStore(db,data))
        before=read_snapshot(path)
        restored.recover_completed(c.session_id)
        assert read_snapshot(path)==before
        assert restored.state.phase.value=='ROUND_COMPLETE'
        assert restored.round_id==c.round_id
        assert restored.state.round_number==c.state.round_number
        assert restored.state.scores==c.state.scores
        assert restored.state.round_score==c.state.round_score
        assert restored.state.round_votes==c.state.round_votes
        if kind in ('scored','ghost'):
            assert restored.state.selection==c.state.selection
        else:
            assert restored.state.selection is None
        restored.advance()
        assert read_snapshot(path).phase=='READY'
    finally:
        engine.dispose()

def test_recover_repetition_history(tmp_path):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        # Set the immutable session repetition policy before starting.
        c.end()
        c.configure_repetition(False)
        c.start('APPC','2')
        class Rng:
            def randrange(self,n): return 0
            def choice(self,items): return items[0]
        c.randomizer.rng=Rng()
        for mode in (8,0):
            c.configure(mode)
            name='Truth' if mode==8 else 'Dare'
            for i in range(len(c.randomizer.banks[name])+1):
                c.spin()
                c._reveal(c.state.round_number,c.state.selection)
                c.abort()
                c.advance()
            c.spin()
            c.abort()
            c.advance()
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        restored.recover_ready(c.session_id)
        assert not restored.repeat_questions
        assert restored.randomizer._used==c.randomizer._used
        restored.randomizer.rng=Rng()
        restored.spin()
        c.randomizer.rng=Rng()
        assert restored.state.selection.question.code==c.randomizer.select(c.state.truth_sectors,present=c.state.present,repeat_questions=False).question.code
    finally:
        engine.dispose()


@pytest.mark.parametrize('phase',['READY','SPINNING','RESPONDING','VOTING','ROUND_COMPLETE'])
def test_resume_session_dispatch(tmp_path,phase):
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.configure(8)
        if phase!='READY':
            c.spin()
        if phase in ('RESPONDING','VOTING','ROUND_COMPLETE'):
            c._reveal(c.state.round_number,c.state.selection)
        if phase in ('VOTING','ROUND_COMPLETE'):
            c.end_response()
        if phase=='ROUND_COMPLETE':
            c.complete_votes(1,0,0)
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        assert restored.recovery_status().phase==phase
        restored.resume_session(c.session_id)
        expected='QUESTION_REVEALED' if phase in ('SPINNING','RESPONDING') else phase
        assert restored.state.phase.value==expected
        assert restored.recovery_status() is None
        with pytest.raises(RuntimeError):
            restored.resume_session(c.session_id)
    finally:
        engine.dispose()

def test_resume_legacy_rejected(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    engine,db,c=start(path)
    sid=c.session_id
    engine.dispose()
    initialize_v3(path,migrate=True)
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        assert restored.recovery_status().phase=='LEGACY'
        with pytest.raises(RuntimeError,match='abandonment only'):
            restored.resume_session(sid)
        assert restored.unfinished_session[0]==sid
        restored.abandon_previous(sid,confirmed=True)
        assert restored.recovery_status() is None
    finally:
        engine.dispose()


def test_recovery_full_lifecycle(tmp_path):
    from pathlib import Path
    from datetime import datetime, timezone, timedelta
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    epoch=datetime(2026,1,1,tzinfo=timezone.utc)
    now=[epoch]
    class Rng:
        def randrange(self,n): return 0
        def choice(self,items): return items[0]
    engine=make_engine(path)
    db=Database(engine)
    historical=load_startup(db,dare_package=Path(__file__).parent/'fixtures'/'APPC_Sample_QB.zip')
    c=SessionController(historical.randomizer,lambda *args:None,
        clock=lambda:100,wall_clock=lambda:now[0],session_store=SessionStore(db,historical))
    c.configure_repetition(False)
    c.start('Historical','2')
    sid=c.session_id
    def restart(phase):
        nonlocal engine,db,c
        assert report(path)[1]
        assert read_snapshot(path).phase==phase
        engine.dispose()
        engine=make_engine(path)
        db=Database(engine)
        startup=load_startup(db)
        c=SessionController(startup.randomizer,lambda *args:None,
            clock=lambda:100,wall_clock=lambda:now[0],session_store=SessionStore(db,startup))
        c.resume_session(sid)
        c.randomizer.rng=Rng()
        assert c.session_id==sid
        assert c.loaded_dare_bank==historical.dare
        assert report(path)[1]
    try:
        restart('READY')
        c.configure(8)
        c.spin()
        first=c.state.selection
        restart('SPINNING')
        assert c.state.selection==first
        c.pause_timer()
        restart('RESPONDING')
        assert c.state.timer.paused
        c.resume_timer()
        now[0]+=timedelta(seconds=1000)
        restart('RESPONDING')
        assert c.state.phase.value=='VOTING'
        c.set_vote(0,1)
        restart('VOTING')
        assert c.state.draft_votes==(1,0,0)
        c.submit_draft()
        restart('ROUND_COMPLETE')
        assert c.state.round_score==100
        assert sum(score for _,score in c.state.scores)==100
        with pytest.raises(RuntimeError):
            c.submit_draft()
        c.advance()
        restart('READY')
        c.spin()
        assert c.state.selection.question.code!=first.question.code
        c.abort()
        c.advance()
        c.configure(0)
        c.spin()
        dare=c.state.selection
        restart('SPINNING')
        assert c.state.selection==dare
        c.end_response()
        c.complete_votes(0,0,1)
        restart('ROUND_COMPLETE')
        assert c.state.round_score==-100
        assert sum(score for _,score in c.state.scores)==0
        snapshot=read_snapshot(path)
        assert len(snapshot.rounds)==3
        assert [r.record['phase'] for r in snapshot.rounds]==['SCORED','SKIPPED','SCORED']
        assert [r.vote['score_delta'] for r in snapshot.rounds if r.vote]==[100,-100]
        assert c.randomizer._used=={'Truth':{first.question.code},'Dare':{dare.question.code}}
        c.end()
        assert c.loaded_dare_bank!=historical.dare
        assert read_snapshot(path) is None and report(path)[1]
        c.start('New','3')
        assert c.session_id!=sid
        assert all(score==0 for _,score in c.state.scores)
        assert not any(c.randomizer._used.values())
        c.end()
        assert report(path)[1]
    finally:
        engine.dispose()


def test_recover_void_with_adjustment(tmp_path):
    from database.recovery import read_snapshot
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=voting_recovery_fixture(path)
    try:
        c.complete_votes(1,0,0)
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE round_votes SET voided_at=CURRENT_TIMESTAMP,void_reason='Test correction' WHERE round_id=?",(c.round_id,))
            conn.exec_driver_sql("INSERT INTO score_adjustments(session_id,student_id,delta,reason) SELECT session_id,student_id,7,'Test adjustment' FROM game_rounds WHERE round_id=?",(c.round_id,))
        before=read_snapshot(path)
        data=load_startup(db)
        restored=SessionController(data.randomizer,lambda *args:pytest.fail('Unexpected callback'),session_store=SessionStore(db,data))
        restored.resume_session(c.session_id)
        assert restored.state.phase.value=='ROUND_COMPLETE'
        assert restored.state.selection==c.state.selection
        assert restored.state.round_score is None and restored.state.round_votes is None
        assert sum(score for _,score in restored.state.scores)==7
        assert before.rounds[-1].record['phase']=='VOID'
        assert before.rounds[-1].vote['score_delta']==100
        assert before.rounds[-1].vote['void_reason']=='Test correction'
        assert read_snapshot(path)==before and report(path)[1]
        restored.advance()
        assert read_snapshot(path).phase=='READY'
    finally:
        engine.dispose()


def test_resume_failure_retry(tmp_path):
    from database.recovery import read_snapshot
    from database.repository import ConstraintViolation
    path=initialize_v3(tmp_path/'game.db')
    engine,db,c=start(path)
    try:
        c.spin()
        data=load_startup(db)
        scheduled=[]
        restored=SessionController(data.randomizer,lambda *args:scheduled.append(args),session_store=SessionStore(db,data))
        before=read_snapshot(path)
        old=restored.state
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TRIGGER fail_resume BEFORE UPDATE ON game_rounds BEGIN SELECT RAISE(ABORT,'failure'); END")
        with pytest.raises(ConstraintViolation):
            restored.resume_session(c.session_id)
        assert restored.state is old and not scheduled
        assert restored.unfinished_session[0]==c.session_id
        assert restored.session_store.master_data is data
        assert read_snapshot(path)==before
        with engine.begin() as conn:
            conn.exec_driver_sql('DROP TRIGGER fail_resume')
        restored.resume_session(c.session_id)
        assert len(scheduled)==1
        assert restored.state.selection==c.state.selection
        assert report(path)[1]
    finally:
        engine.dispose()


@pytest.mark.parametrize('existing',[False,True])
def test_truth_import_cli_v4(tmp_path,existing,capsys):
    from engine.truth_bank_loader import write_template
    from database.import_truth import main
    path=tmp_path/'game.db'
    package=tmp_path/'truth.xlsx'
    write_template(package,sample=True)
    if existing:
        from database.initialize_v4 import initialize_v4
        initialize_v4(path)
    main([str(package),'--db',str(path)])
    assert 'Questions: 2' in capsys.readouterr().out
    with closing(connect(path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==4
    engine=make_engine(path)
    try:
        data=load_startup(Database(engine),truth_bank_id='TRUTH_SENIORS')
        assert len(data.truth.bank.questions)==2
    finally:
        engine.dispose()

def test_truth_import_cli_requires_explicit_migration(tmp_path):
    from engine.truth_bank_loader import write_template
    from database.import_truth import main
    path=initialize_v2(tmp_path/'game.db')
    package=tmp_path/'truth.xlsx'
    write_template(package,sample=True)
    before=path.read_bytes()
    with pytest.raises(SystemExit) as exc:
        main([str(package),'--db',str(path)])
    assert exc.value.code==1
    assert path.read_bytes()==before
