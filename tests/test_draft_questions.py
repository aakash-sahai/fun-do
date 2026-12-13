import pytest
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.repository import Database, RecordNotFound
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

@pytest.mark.parametrize('mode,kind',[('TRUTH','VERBAL'),('DARE','MCQ'),('DARE','FRQ')])
def test_crud(context,mode,kind):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new',mode)
    d,q=s.add_question(d.draft_id,expected_revision=0,question_type=kind,question_id='Q1')
    assert d.revision==1 and q.position==1 and q.payload['prompt']==''
    d,edited=s.update_question(d.draft_id,q.draft_question_id,expected_revision=1,prompt='Solve $x=2$.')
    assert edited.draft_question_id==q.draft_question_id and d.revision==2
    d,copy=s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=2,new_code='Q2')
    assert copy.position==2 and copy.draft_question_id!=q.draft_question_id
    assert copy.payload['prompt']==edited.payload['prompt']
    d,third=s.add_question(d.draft_id,expected_revision=3)
    d=s.delete_question(d.draft_id,q.draft_question_id,expected_revision=4,confirmed=True)
    assert d.revision==5 and d.question_count==2
    assert [(r.draft_question_id,r.position) for r in s.list_questions(d.draft_id)]==[(copy.draft_question_id,1),(third.draft_question_id,2)]
    with pytest.raises(RecordNotFound):
        s.get_question(d.draft_id,q.draft_question_id)
    engine=make_engine(path)
    try:
        assert DraftStore(Database(engine)).list_questions(d.draft_id)==s.list_questions(d.draft_id)
    finally:
        engine.dispose()

@pytest.mark.parametrize('fields',[{'schema_version':2},{'unknown':'x'},{'prompt':None},
    {'time_seconds':True},{'time_seconds':0},{'time_seconds':1.5},{'question_type':'VERBAL'},
    {'option_a':42}])
def test_invalid_payload(context,fields):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.add_question(d.draft_id,expected_revision=0,**fields)
    assert path.read_bytes()==before

def test_truth_and_ownership(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('truth','TRUTH')
    other=s.open_draft('other','TRUTH')
    d,q=s.add_question(d.draft_id,expected_revision=0)
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.update_question(d.draft_id,q.draft_question_id,expected_revision=1,time_seconds=60)
    with pytest.raises(RecordNotFound):
        s.update_question(other.draft_id,q.draft_question_id,expected_revision=0,prompt='Wrong')
    with pytest.raises(ValueError):
        s.delete_question(d.draft_id,q.draft_question_id,expected_revision=1)
    with pytest.raises(StaleDraftRevision):
        s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=0)
    assert path.read_bytes()==before

def test_copy_isolation_and_lock(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    original=banks.loaded_bank(key)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    q=s.list_questions(d.draft_id)[0]
    d,copy=s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=0)
    assert copy.payload['question_id']=='' and d.asset_count==len(original.assets)
    assert banks.loaded_bank(key)==original
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.get_question(d.draft_id,q.draft_question_id)==q
    with pytest.raises(ManagementLocked):
        s.add_question(d.draft_id,expected_revision=1)
    with pytest.raises(ManagementLocked):
        s.update_question(d.draft_id,q.draft_question_id,expected_revision=1,prompt='Locked')
    with pytest.raises(ManagementLocked):
        s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=1)
    with pytest.raises(ManagementLocked):
        s.delete_question(d.draft_id,q.draft_question_id,expected_revision=1,confirmed=True)
    assert path.read_bytes()==before
    c.end()
