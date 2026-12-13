import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from engine.state import Phase

@pytest.fixture
def setup(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'session.db'))
    db=Database(engine)
    data=load_startup(db)
    try:
        yield db,data
    finally:
        engine.dispose()

def controller(db,data):
    return SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))

def test_start_and_end(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    assert c.state.phase==Phase.READY
    with db.transaction() as tx:
        m=tx.models
        s=tx.require(m.GameSession,key)
        assert (s.class_id,s.truth_bank_id,s.dare_bank_id)==(data.class_id,data.truth_id,data.dare_id)
        assert (s.class_name_snapshot,s.period_snapshot)==('APPC','2')
        rows=tx.list(m.SessionParticipant,filters={'session_id':key},order_by=(m.SessionParticipant.student_id,))
        assert tuple(r.student_id for r in rows)==data.student_ids
        assert tuple(r.display_name_snapshot for r in rows)==data.randomizer.students
    c.end()
    assert c.session_id is None
    with db.transaction() as tx:
        assert tx.require(tx.models.GameSession,key).status=='ENDED'

def test_active_session_blocks_second(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    other=controller(db,data)
    with pytest.raises(RuntimeError,match='unfinished'):
        other.start('APPC','2')
    assert other.state.phase==Phase.NO_SESSION
    assert other.session_id is None

def test_roster_change_blocks_start(setup):
    db,data=setup
    with db.transaction() as tx:
        tx.update(tx.models.Student,data.student_ids[0],display_name='Changed')
    c=controller(db,data)
    with pytest.raises(ValueError,match='Roster changed'):
        c.start('APPC','2')
    assert c.state.phase==Phase.NO_SESSION
    with db.transaction() as tx:
        assert not tx.list(tx.models.GameSession)

def test_restart_abandon_and_start(setup):
    db,data=setup
    first=controller(db,data)
    first.start('APPC','2')
    key=first.session_id
    restarted=controller(db,data)
    assert restarted.unfinished_session[:3]==(key,'APPC','2')
    with pytest.raises(ValueError,match='Confirm'):
        restarted.abandon_previous(key)
    with pytest.raises(RuntimeError,match='matching'):
        restarted.abandon_previous(key+1,confirmed=True)
    restarted.abandon_previous(key,confirmed=True)
    assert restarted.unfinished_session is None
    assert restarted.state.phase==Phase.NO_SESSION
    restarted.start('APPC','2')
    assert restarted.session_id!=key
    with db.transaction() as tx:
        m=tx.models
        old=tx.require(m.GameSession,key)
        assert old.status=='ABANDONED' and old.ended_at
        assert len(tx.list(m.SessionParticipant,filters={'session_id':key}))==len(data.student_ids)

def test_abandon_failure_preserves_pending(setup):
    db,data=setup
    first=controller(db,data)
    first.start('APPC','2')
    restarted=controller(db,data)
    first.end()
    revision=restarted.state.revision
    with pytest.raises(RuntimeError,match='no longer active'):
        restarted.abandon_previous(restarted.unfinished_session[0],confirmed=True)
    assert restarted.unfinished_session is not None
    assert restarted.state.revision==revision

def test_clean_restart_has_no_pending_session(setup):
    db,data=setup
    first=controller(db,data)
    first.start('APPC','2')
    first.end()
    assert controller(db,data).unfinished_session is None

def attendance_rows(db,key):
    with db.transaction() as tx:
        m=tx.models
        return {r.student_id:r.present for r in tx.list(m.SessionParticipant,filters={'session_id':key})}

def test_attendance_commit_before_publish(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    observed=[]
    c.subscribe(lambda state: observed.append(attendance_rows(db,key)))
    c.set_present(data.randomizer.students[1:])
    expected={i:int(i!=data.student_ids[0]) for i in data.student_ids}
    assert observed==[expected]
    assert c.state.present==data.randomizer.students[1:]
    c.end()
    assert attendance_rows(db,key)==expected

def test_bulk_attendance_and_new_session(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    c.set_present(())
    assert set(attendance_rows(db,key).values())=={0}
    c.set_present(data.randomizer.students)
    assert set(attendance_rows(db,key).values())=={1}
    c.set_present(())
    c.end()
    c.start('APPC','2')
    assert set(attendance_rows(db,c.session_id).values())=={1}
    assert set(attendance_rows(db,key).values())=={0}

def test_invalid_attendance_ids(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    with pytest.raises(ValueError,match='Unknown'):
        c.session_store.set_present(key,(max(data.student_ids)+1,))
    assert set(attendance_rows(db,key).values())=={1}

def test_attendance_transaction_rollback(setup):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    with db.engine.begin() as conn:
        conn.execute(text(f"""CREATE TRIGGER test_attendance_failure BEFORE UPDATE OF present
            ON session_participants WHEN NEW.student_id={data.student_ids[1]}
            BEGIN SELECT RAISE(ABORT,'test failure'); END"""))
    revision=c.state.revision
    with pytest.raises(ConstraintViolation):
        c.set_present(())
    assert c.state.revision==revision
    assert c.state.present==data.randomizer.students
    assert set(attendance_rows(db,key).values())=={1}

def test_attendance_rejects_ended_session(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    key=c.session_id
    c.end()
    with pytest.raises(RuntimeError,match='not active'):
        c.session_store.set_present(key,())
    assert set(attendance_rows(db,key).values())=={1}

def test_round_selection_and_snapshot(setup):
    import json
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    c.configure(0)
    c.set_present(data.randomizer.students[1:])
    c.spin()
    sel=c.state.selection
    with db.transaction() as tx:
        m=tx.models
        r=tx.require(m.GameRound,c.round_id)
        assert (r.phase,r.mode,r.bank_id)==('SPINNING','DARE',data.dare_id)
        assert json.loads(r.question_snapshot_json)['code']==sel.question.code
        assert json.loads(r.wheel_labels_json)==list(c.state.round_labels)
        assert (r.student_index,r.mode_index,r.question_slot)==(sel.student_index,sel.mode_index,sel.question_slot)
        assert {a.student_id:a.present for a in r.attendance}=={i:int(i!=data.student_ids[0]) for i in data.student_ids}
    c.set_present(())
    c.abort()
    c.advance()
    c.set_present(data.randomizer.students)
    c.spin()
    with db.transaction() as tx:
        assert tx.require(tx.models.GameRound,c.round_id).round_number==2
    c.abort()
    c.end()

def test_round_scoring_lifecycle(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    c.configure(8)
    c.spin()
    c._reveal(1,c.state.selection)
    c.end_response()
    c.complete_votes(1,0,0)
    with db.transaction() as tx:
        m=tx.models
        assert tx.require(m.GameRound,c.round_id).phase=='SCORED'
        assert tx.require(m.RoundVote,c.round_id).score_delta==100
    c.end()

def test_abandon_open_round(setup):
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    c.spin()
    key=c.round_id
    restarted=controller(db,data)
    restarted.abandon_previous(c.session_id,confirmed=True)
    with db.transaction() as tx:
        assert tx.require(tx.models.GameRound,key).phase=='SKIPPED'
        assert tx.require(tx.models.GameSession,c.session_id).status=='ABANDONED'

def test_round_insert_failure_does_not_publish(setup):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c=controller(db,data)
    c.start('APPC','2')
    with db.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER test_round_failure BEFORE INSERT ON game_rounds BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    revision=c.state.revision
    with pytest.raises(ConstraintViolation):
        c.spin()
    assert c.state.phase==Phase.READY and c.state.revision==revision
    assert c.round_id is None
    with db.transaction() as tx:
        assert tx.require(tx.models.GameSession,c.session_id).next_round_number==1

def test_imported_dare_round_decimal_duration(setup):
    import json
    from decimal import Decimal
    from pathlib import Path
    from dataclasses import replace
    from engine.randomizer import Randomizer
    db,_=setup
    data=load_startup(db,dare_package=Path('tests/fixtures/APPC_Sample_QB.zip'))
    question=replace(data.randomizer.banks['Dare'][0],time_minutes=Decimal('1.25'))
    data=replace(data,randomizer=Randomizer(data.randomizer.students,
        data.randomizer.banks['Truth'],(question,)))
    c=controller(db,data)
    c.start('APPC','2')
    c.configure(0)
    c.spin()
    with db.transaction() as tx:
        r=tx.require(tx.models.GameRound,c.round_id)
        assert json.loads(r.question_snapshot_json)['time_minutes']=='1.25'
        assert r.effective_seconds==75 and r.timer_source=='QUESTION'
    c.abort()
    c.end()

def timed_controller(db,data):
    from datetime import datetime, timezone, timedelta
    now=[0.0]
    callbacks=[]
    epoch=datetime(2026,12,13,tzinfo=timezone.utc)
    c=SessionController(data.randomizer,lambda delay,fn:callbacks.append(fn),
        clock=lambda:now[0],wall_clock=lambda:epoch+timedelta(seconds=now[0]),
        session_store=SessionStore(db,data))
    c.start('APPC','2')
    c.configure(8)
    c.spin()
    return c,now,callbacks,epoch

def timer_row(db,key):
    with db.transaction() as tx:
        r=tx.require(tx.models.GameRound,key)
        return (r.phase,r.timer_total_seconds,r.timer_deadline_utc,
                r.paused_remaining_seconds,r.revealed_at)

def test_timer_persistent_lifecycle(setup):
    from datetime import timedelta
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    key=c.round_id
    assert timer_row(db,key)==('SPINNING',60,None,None,None)
    now[0]=5
    callbacks[1]()
    revealed=(epoch+timedelta(seconds=5)).isoformat()
    deadline=lambda n:(epoch+timedelta(seconds=n)).isoformat()
    assert timer_row(db,key)==('RESPONDING',60,deadline(65),None,revealed)
    now[0]=15.5
    c.pause_timer()
    assert timer_row(db,key)==('RESPONDING',60,None,49.5,revealed)
    c.extend_timer()
    assert timer_row(db,key)==('RESPONDING',90,None,79.5,revealed)
    now[0]=30
    c.resume_timer()
    assert timer_row(db,key)==('RESPONDING',90,deadline(109.5),None,revealed)
    c.extend_timer()
    assert timer_row(db,key)==('RESPONDING',120,deadline(139.5),None,revealed)
    now[0]=139.5
    callbacks[-1]()
    assert c.state.phase==Phase.VOTING
    assert timer_row(db,key)==('VOTING',120,None,None,revealed)
    c.skip_scoring()
    c.end()

@pytest.mark.parametrize('paused',[False,True])
def test_abort_clears_persistent_timer(setup,paused):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    if paused:
        c.pause_timer()
    c.abort()
    assert timer_row(db,c.round_id)[:4]==('SKIPPED',60,None,None)
    c.end()

def test_timer_commit_before_publish(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    observed=[]
    c.subscribe(lambda state:observed.append(timer_row(db,c.round_id)))
    callbacks[1]()
    assert observed[-1][0]=='RESPONDING' and observed[-1][2]
    c.pause_timer()
    assert observed[-1][2] is None and observed[-1][3]==60

def test_timer_failure_preserves_state(setup):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    old=c.state
    row=timer_row(db,c.round_id)
    count=len(callbacks)
    with db.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER fail_timer BEFORE UPDATE OF paused_remaining_seconds ON game_rounds BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    with pytest.raises(ConstraintViolation):
        c.pause_timer()
    assert c.state is old and timer_row(db,c.round_id)==row
    assert len(callbacks)==count

def test_stale_timer_callback_does_not_write(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    old_callback=callbacks[-1]
    c.pause_timer()
    c.resume_timer()
    row=timer_row(db,c.round_id)
    now[0]=100
    old_callback()
    assert timer_row(db,c.round_id)==row
    assert c.state.phase==Phase.QUESTION_REVEALED

@pytest.mark.parametrize('action',['abort','skip_scoring'])
def test_termination_clears_drafts(setup,action):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    with db.transaction() as tx:
        tx.update(tx.models.GameRound,c.round_id,draft_up_count=1)
    getattr(c,action)()
    assert c.state.draft_votes==(0,0,0)
    with db.transaction() as tx:
        r=tx.require(tx.models.GameRound,c.round_id)
        assert (r.phase,r.draft_up_count,r.draft_neutral_count,r.draft_down_count)==('SKIPPED',0,0,0)
        assert tx.get(tx.models.RoundVote,c.round_id) is None
    c.end()

def test_end_rejects_open_round(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    old=c.state
    with pytest.raises(RuntimeError):
        c.end()
    with pytest.raises(RuntimeError,match='unfinished round'):
        c.session_store.end(c.session_id)
    assert c.state is old
    with db.transaction() as tx:
        assert tx.require(tx.models.GameSession,c.session_id).status=='ACTIVE'

def test_abandon_preserves_scored_round(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.complete_votes(1,0,0)
    scored=c.round_id
    c.advance()
    c.spin()
    skipped=c.round_id
    restarted=controller(db,data)
    restarted.abandon_previous(c.session_id,confirmed=True)
    with db.transaction() as tx:
        m=tx.models
        assert tx.require(m.GameRound,scored).phase=='SCORED'
        assert tx.require(m.RoundVote,scored).score_delta==100
        assert tx.require(m.GameRound,skipped).phase=='SKIPPED'
        assert tx.require(m.GameSession,c.session_id).status=='ABANDONED'

@pytest.mark.parametrize('action',['abort','abandon'])
def test_termination_failure_rolls_back(setup,action):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.pause_timer()
    old=c.state
    row=timer_row(db,c.round_id)
    restarted=controller(db,data)
    with db.engine.begin() as conn:
        if action=='abort':
            conn.execute(text("CREATE TRIGGER fail_close BEFORE UPDATE OF phase ON game_rounds WHEN NEW.phase='SKIPPED' BEGIN SELECT RAISE(ABORT,'test failure'); END"))
        else:
            conn.execute(text("CREATE TRIGGER fail_close BEFORE UPDATE OF status ON game_sessions WHEN NEW.status='ABANDONED' BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    with pytest.raises(ConstraintViolation):
        if action=='abort':
            c.abort()
        else:
            restarted.abandon_previous(c.session_id,confirmed=True)
    assert c.state is old and timer_row(db,c.round_id)==row
    assert restarted.unfinished_session[0]==c.session_id
    with db.transaction() as tx:
        assert tx.require(tx.models.GameSession,c.session_id).status=='ACTIVE'

def test_callbacks_after_termination_and_restart(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    old_callbacks=tuple(callbacks)
    key=c.round_id
    c.abort()
    c.end()
    c.start('APPC','3')
    c.spin()
    state=c.state
    row=timer_row(db,c.round_id)
    now[0]=100
    for fn in old_callbacks:
        fn()
    assert c.state is state and timer_row(db,c.round_id)==row
    assert timer_row(db,key)[0]=='SKIPPED'

def test_terminal_round_rejects_repeated_transition(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    c.abort()
    with pytest.raises(RuntimeError,match='Invalid round'):
        c.session_store.transition_round(c.round_id,'SKIPPED')
    c.end()


def draft_row(db,key):
    with db.transaction() as tx:
        r=tx.require(tx.models.GameRound,key)
        return (r.draft_up_count,r.draft_neutral_count,r.draft_down_count)


def test_draft_commit_before_publish(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    observed=[]
    c.subscribe(lambda state:observed.append((state.draft_votes,draft_row(db,c.round_id))))
    c.set_vote(0,2)
    c.set_vote(1,1)
    c.set_vote(2,1)
    c.set_vote(0,1)
    assert observed==[(v,v) for v in [(2,0,0),(2,1,0),(2,1,1),(1,1,1)]]
    c.set_vote(0,1)
    assert len(observed)==4
    with db.transaction() as tx:
        assert tx.get(tx.models.RoundVote,c.round_id) is None
    assert all(v==0 for _,v in c.state.scores)
    c.submit_draft()
    assert draft_row(db,c.round_id)==(0,0,0)
    with db.transaction() as tx:
        v=tx.require(tx.models.RoundVote,c.round_id)
        assert (v.up_count,v.neutral_count,v.down_count,v.score_delta)==(1,1,1,50)


@pytest.mark.parametrize('action',['abort','skip_scoring','abandon'])
def test_persisted_draft_cleanup(setup,action):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,2)
    assert draft_row(db,c.round_id)==(2,0,0)
    if action=='abandon':
        restarted=controller(db,data)
        restarted.abandon_previous(c.session_id,confirmed=True)
    else:
        getattr(c,action)()
    assert draft_row(db,c.round_id)==(0,0,0)
    with db.transaction() as tx:
        assert tx.get(tx.models.RoundVote,c.round_id) is None


def test_draft_failure_preserves_state(setup):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    old=c.state
    with db.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER fail_draft BEFORE UPDATE OF draft_up_count ON game_rounds BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    with pytest.raises(ConstraintViolation):
        c.set_vote(0,2)
    assert c.state is old and draft_row(db,c.round_id)==(1,0,0)


def test_draft_invalid_and_stale(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    with pytest.raises(RuntimeError):
        c.session_store.save_draft(c.round_id,(1,0,0))
    callbacks[1]()
    c.end_response()
    for counts in [(1,2),(-1,0,0),(True,0,0),(1.5,0,0),(2**63,0,0)]:
        with pytest.raises(ValueError):
            c.session_store.save_draft(c.round_id,counts)
    old=c.state.selection
    c.abort()
    with pytest.raises(RuntimeError):
        c.session_store.save_draft(c.round_id,(1,0,0))
    c.advance()
    c.spin()
    callbacks[-1]()
    c.end_response()
    with pytest.raises(RuntimeError,match='Stale round'):
        c.set_vote(0,1,selection=old)
    assert draft_row(db,c.round_id)==(0,0,0)


def test_draft_allows_temporary_invalid_total(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,99)
    assert draft_row(db,c.round_id)==(99,0,0)
    with pytest.raises(ValueError):
        c.submit_draft()
    assert draft_row(db,c.round_id)==(99,0,0)
    c.set_vote(0,1)
    c.submit_draft()
    assert draft_row(db,c.round_id)==(0,0,0)


@pytest.mark.parametrize('failure',['attendance','completion'])
def test_vote_registration_atomic_rollback(setup,failure):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,2)
    c.set_vote(1,1)
    old=c.state
    key=c.round_id
    with db.engine.begin() as conn:
        sql=("CREATE TRIGGER fail_registration BEFORE INSERT ON round_attendance WHEN NEW.stage='EVALUATION' "
             if failure=='attendance' else
             "CREATE TRIGGER fail_registration BEFORE UPDATE OF phase ON game_rounds WHEN NEW.phase='SCORED' ")
        conn.execute(text(sql+"BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    with pytest.raises(ConstraintViolation):
        c.submit_draft()
    assert c.state is old
    assert draft_row(db,key)==(2,1,0)
    with db.transaction() as tx:
        m=tx.models
        assert tx.get(m.RoundVote,key) is None
        assert tx.require(m.GameRound,key).phase=='VOTING'
        assert not tx.list(m.RoundAttendance,filters={'round_id':key,'stage':'EVALUATION'})
        assert all(r.total_score==0 for r in tx.list(m.LeaderboardEntry,filters={'session_id':c.session_id}))
    with db.engine.begin() as conn:
        conn.execute(text('DROP TRIGGER fail_registration'))
    c.submit_draft()
    assert c.state.round_score==83
    assert draft_row(db,key)==(0,0,0)


def test_registration_rejects_stale_attendance_same_count(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    others=[s for s in c.state.present if s!=c.state.selection.student]
    c.set_present(tuple(s for s in c.state.present if s!=others[0]))
    c.set_vote(0,1)
    old=c.state
    ids=tuple(i for i,s in zip(data.student_ids,data.randomizer.students) if s!=others[1])
    c.session_store.set_present(c.session_id,ids)
    with pytest.raises(RuntimeError,match='attendance changed'):
        c.submit_draft()
    assert c.state is old and draft_row(db,c.round_id)==(1,0,0)
    with db.transaction() as tx:
        assert tx.get(tx.models.RoundVote,c.round_id) is None


@pytest.mark.parametrize('counts,delta',[
    ((1,0,0),99),((True,0,0),100),((0,0,0),0),((99,0,0),100),((1,0,0),100.0)])
def test_registration_rejects_invalid_score_inputs(setup,counts,delta):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    with pytest.raises(ValueError):
        c.session_store.score_round(c.round_id,c.state,counts,delta)
    with db.transaction() as tx:
        assert tx.get(tx.models.RoundVote,c.round_id) is None
        assert tx.require(tx.models.GameRound,c.round_id).phase=='VOTING'


def test_registration_commit_before_publish(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    observed=[]
    def inspect(state):
        with db.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameRound,c.round_id)
            vote=tx.require(m.RoundVote,c.round_id)
            attendance=tx.list(m.RoundAttendance,filters={'round_id':c.round_id,'stage':'EVALUATION'})
            board=tx.list(m.LeaderboardEntry,filters={'session_id':c.session_id})
            observed.append((row.phase,vote.score_delta,len(attendance),dict((r.display_name,r.total_score) for r in board)))
    c.subscribe(inspect)
    c.submit_draft()
    assert observed==[('SCORED',100,len(data.student_ids),dict(c.state.scores))]


def test_authoritative_leaderboard_includes_adjustments(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    selected=c.state.selection.student
    other=next(s for s in c.state.present if s!=selected)
    ids=dict(zip(data.randomizer.students,data.student_ids))
    with db.transaction() as tx:
        for name,delta in [(selected,-30),(other,25)]:
            tx.add(tx.models.ScoreAdjustment,session_id=c.session_id,
                   student_id=ids[name],delta=delta,reason='Test adjustment')
    c.complete_votes(1,0,0)
    expected={s:0 for s in data.randomizer.students}
    expected.update({selected:70,other:25})
    assert dict(c.state.scores)==expected
    assert c.state.scores==c.session_store.leaderboard(c.session_id)
    assert tuple(s for s,_ in c.state.scores)==data.randomizer.students


def test_authoritative_leaderboard_ignores_stale_memory(setup):
    from dataclasses import replace
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.state=replace(c.state,scores=tuple((s,999) for s in data.randomizer.students))
    c.complete_votes(1,0,0)
    assert dict(c.state.scores)=={s:100 if s==c.state.selection.student else 0
                                  for s in data.randomizer.students}


def test_leaderboard_read_failure_rolls_back_registration(setup,monkeypatch):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    old=c.state
    def fail(*args):
        raise RuntimeError('Leaderboard read failed')
    with monkeypatch.context() as patch:
        patch.setattr(c.session_store,'_leaderboard',fail)
        with pytest.raises(RuntimeError,match='Leaderboard read failed'):
            c.submit_draft()
    assert c.state is old and draft_row(db,c.round_id)==(1,0,0)
    with db.transaction() as tx:
        m=tx.models
        assert tx.get(m.RoundVote,c.round_id) is None
        assert tx.require(m.GameRound,c.round_id).phase=='VOTING'
        assert not tx.list(m.RoundAttendance,filters={'round_id':c.round_id,'stage':'EVALUATION'})
    c.submit_draft()
    assert c.state.scores==c.session_store.leaderboard(c.session_id)


def test_leaderboard_session_isolation(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.complete_votes(1,0,0)
    first=c.session_id
    scores=c.state.scores
    c.end()
    c.start('APPC','3')
    assert c.state.scores==c.session_store.leaderboard(c.session_id)
    assert all(v==0 for _,v in c.state.scores)
    assert c.session_store.leaderboard(first)==scores


def test_duplicate_submission_preserves_registered_score(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    selection=c.state.selection
    voting=c.state
    c.submit_draft(selection=selection)
    completed=c.state
    with pytest.raises(RuntimeError):
        c.submit_draft(selection=selection)
    with pytest.raises(RuntimeError):
        c.session_store.score_round(c.round_id,voting,(1,0,0),100)
    assert c.state is completed
    assert c.session_store.leaderboard(c.session_id)==completed.scores
    with db.transaction() as tx:
        assert len(tx.list(tx.models.RoundVote,filters={'round_id':c.round_id}))==1


def test_stale_submission_cannot_score_next_round(setup):
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    selected=c.state.selection
    c.complete_votes(1,0,0)
    c.advance()
    c.spin()
    callbacks[-1]()
    c.end_response()
    c.set_vote(0,1)
    old=c.state
    with pytest.raises(RuntimeError,match='Stale round'):
        c.submit_draft(selection=selected)
    assert c.state is old and draft_row(db,c.round_id)==(1,0,0)
    with db.transaction() as tx:
        assert tx.get(tx.models.RoundVote,c.round_id) is None
    c.submit_draft(selection=c.state.selection)
    assert sum(v for _,v in c.state.scores)==200


def test_registration_insert_failure_retry_once(setup):
    from sqlalchemy import text
    from database.repository import ConstraintViolation
    db,data=setup
    c,now,callbacks,epoch=timed_controller(db,data)
    callbacks[1]()
    c.end_response()
    c.set_vote(0,1)
    old=c.state
    with db.engine.begin() as conn:
        conn.execute(text("CREATE TRIGGER fail_vote BEFORE INSERT ON round_votes BEGIN SELECT RAISE(ABORT,'test failure'); END"))
    with pytest.raises(ConstraintViolation):
        c.submit_draft(selection=old.selection)
    assert c.state is old and draft_row(db,c.round_id)==(1,0,0)
    with db.engine.begin() as conn:
        conn.execute(text('DROP TRIGGER fail_vote'))
    c.submit_draft(selection=old.selection)
    with pytest.raises(RuntimeError):
        c.submit_draft(selection=old.selection)
    assert sum(v for _,v in c.state.scores)==100
    assert c.state.scores==c.session_store.leaderboard(c.session_id)
