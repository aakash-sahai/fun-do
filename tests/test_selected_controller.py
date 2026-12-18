import pytest
from dataclasses import replace
from database.startup import load_selected
from database.session_preferences import SessionPreferencesStore
from database.roster import RosterStore
from database.sessions import SessionStore
from engine.question_bank_loader import load_bank
from test_bank_catalog import context, DARE
from test_bank_lifecycle import controller
from test_selected_startup import prepare_selected_class
from test_roster_import_lifecycle import historical_rows

def test_switch_classes(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    c=controller(db,load_selected(db))
    c.start_selected()
    c.configure(8)
    c.spin()
    c._reveal(c.state.round_number,c.state.selection)
    c.end_response()
    c.complete_votes(1,0,0)
    sid=c.session_id
    c.end()
    history=historical_rows(path,sid)
    roster=RosterStore(db)
    cid=roster.create_class('Other','3')
    for n in ('D','E'):
        roster.enroll(cid,roster.create_student(n))
    c.start_selected(preferences=replace(p,class_id=cid,dare_external_id='__builtin_dare__'))
    assert c.state.class_name=='Other' and c.state.period=='3'
    assert c.state.scores==(('D',0),('E',0))
    assert c.master_data.class_id==cid
    assert SessionPreferencesStore(db).load().class_id==cid
    assert historical_rows(path,sid)==history
    c.end()

def test_pending_and_active_lock(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    data=load_selected(db)
    c=controller(db,data)
    c.start_selected()
    before=path.read_bytes()
    with pytest.raises(RuntimeError): c.start_selected()
    other=controller(db,data)
    with pytest.raises(RuntimeError,match='unfinished'): other.start_selected()
    assert path.read_bytes()==before
    c.end()

def test_stale_content_rejected(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    data=load_selected(db)
    c=controller(db,data)
    loaded=load_bank(DARE)
    assert banks._import_loaded(replace(loaded,bank=replace(loaded.bank,bank_name='Changed')),'DARE')==key
    before=path.read_bytes()
    with pytest.raises(ValueError,match='content changed'):
        c.session_store.start(None,None,c.state,c.repeat_questions,selected_data=data)
    assert path.read_bytes()==before
    assert c.session_id is None

def test_failed_start_preserves_context(context,monkeypatch):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    data=load_selected(db)
    c=controller(db,data)
    state=c.state
    before=path.read_bytes()
    from database.repository import UnitOfWork
    original=UnitOfWork.add
    def fail(self,model,**values):
        if model is self.models.SessionParticipant: raise RuntimeError('Injected failure')
        return original(self,model,**values)
    monkeypatch.setattr(UnitOfWork,'add',fail)
    with pytest.raises(RuntimeError,match='Injected'):
        c.start_selected(preferences=replace(p,dare_external_id='__builtin_dare__'))
    assert c.state==state and c.session_id is None
    assert c.session_store.master_data is data
    assert SessionPreferencesStore(db).load()==p
    assert path.read_bytes()==before
