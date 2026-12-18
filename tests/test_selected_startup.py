import pytest
from dataclasses import replace
from database.startup import load_selected, InvalidSessionSelection
from database.session_preferences import SessionPreferencesStore
from database.roster import RosterStore
from engine.question_bank_loader import load_bank
from test_bank_catalog import context, DARE
from test_bank_lifecycle import controller

def prepare_selected_class(db,banks):
    roster=RosterStore(db)
    cid=roster.create_class('Math','2')
    ids=tuple(roster.create_student(n) for n in ('A','B','C'))
    for i in ids: roster.enroll(cid,i)
    banks.seed_builtin()
    key=banks.import_package(DARE)
    p=SessionPreferencesStore(db).save(class_id=cid,truth_external_id='__builtin_truth__',
        dare_external_id=banks.get_version(key).external_bank_id)
    return p,ids,key

def test_unset_no_seed(context):
    path,db,banks=context
    before=path.read_bytes()
    with pytest.raises(InvalidSessionSelection,match='Select'):
        load_selected(db)
    assert path.read_bytes()==before

def test_selected_roster(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    RosterStore(db).deactivate_enrollment(p.class_id,ids[-1])
    before=path.read_bytes()
    data=load_selected(db)
    assert data.class_id==p.class_id and data.dare_id==key
    assert data.student_ids==ids[:2]
    assert data.randomizer.students==('A','B')
    assert path.read_bytes()==before

@pytest.mark.parametrize('kind',['class','bank','roster','mode','missing'])
def test_invalid_selection(context,kind):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    if kind=='class': RosterStore(db).archive_class(p.class_id)
    elif kind=='bank': banks.archive_bank(p.dare_external_id,'DARE')
    elif kind=='roster':
        for i in ids[1:]: RosterStore(db).deactivate_enrollment(p.class_id,i)
    elif kind=='mode': p=replace(p,truth_external_id=p.dare_external_id)
    else: p=replace(p,class_id=999)
    before=path.read_bytes()
    with pytest.raises(InvalidSessionSelection):
        load_selected(db,preferences=p)
    assert path.read_bytes()==before

def test_latest_version(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    data=load_selected(db)
    c=controller(db,data)
    c.start('Math','2')
    c.end()
    loaded=load_bank(DARE)
    new=banks._import_loaded(replace(loaded,bank=replace(loaded.bank,bank_name='Revised')),'DARE')
    assert new!=key
    assert load_selected(db).dare_id==new
    assert SessionPreferencesStore(db).load()==p
    assert banks.loaded_bank(key)==data.dare

def test_explicit_selection_does_not_save(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    roster=RosterStore(db)
    cid=roster.create_class('Other','3')
    for i in ids: roster.enroll(cid,i)
    before=path.read_bytes()
    assert load_selected(db,preferences=replace(p,class_id=cid)).class_id==cid
    assert SessionPreferencesStore(db).load()==p
    assert path.read_bytes()==before
