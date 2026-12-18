from dataclasses import replace
import pytest
from database.startup import load_selected, InvalidSessionSelection
from database.sessions import SessionStore
from database.session_preferences import SessionPreferencesStore
from database.roster import RosterStore
from engine.session_controller import SessionController
from engine.question_bank_loader import load_bank
from test_bank_catalog import context, DARE
from test_selected_startup import prepare_selected_class
from test_roster_import_lifecycle import historical_rows

def idle(db):
    c=SessionController(None,lambda *args:None,session_store=SessionStore(db,None))
    c._use_master_data(None)
    return c

def test_empty_then_recover_then_switch(context):
    path,db,banks=context
    c=idle(db)
    before=path.read_bytes()
    with pytest.raises(InvalidSessionSelection): c.start_selected()
    assert path.read_bytes()==before
    p,ids,key=prepare_selected_class(db,banks)
    c.start_selected()
    sid=c.session_id
    c.configure(8)
    c.spin()
    c._reveal(c.state.round_number,c.state.selection)
    c.end_response()
    c.complete_votes(1,0,0)
    other=idle(db)
    other.resume_session(sid)
    assert other.master_data.dare_id==key
    assert other.state.scores==c.state.scores
    other.end()
    assert other.randomizer is None
    history=historical_rows(path,sid)
    loaded=load_bank(DARE)
    new=banks._import_loaded(replace(loaded,bank=replace(loaded.bank,bank_name='Revised')),'DARE')
    assert new!=key
    roster=RosterStore(db)
    cid=roster.create_class('Other','3')
    for n in ('D','E'): roster.enroll(cid,roster.create_student(n))
    other.start_selected(preferences=replace(p,class_id=cid))
    assert other.master_data.dare_id==new
    assert other.state.scores==(('D',0),('E',0))
    assert SessionPreferencesStore(db).load().class_id==cid
    assert historical_rows(path,sid)==history
    other.end()
