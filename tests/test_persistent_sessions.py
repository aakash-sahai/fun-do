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
