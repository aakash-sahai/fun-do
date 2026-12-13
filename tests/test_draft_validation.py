import pytest
from database.bank_drafts import DraftStore
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

def test_empty(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    before=path.read_bytes()
    result=s.validate_draft(d.draft_id)
    assert not result.can_publish and result.revision==0
    assert {i.field for i in result.issues}=={'name','subject','questions'}
    assert path.read_bytes()==before

@pytest.mark.parametrize('mode,kind',[('TRUTH','VERBAL'),('DARE','FRQ'),('DARE','MCQ')])
def test_valid(context,mode,kind):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new',mode)
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Bank',subject='Math' if mode=='DARE' else '')
    fields=dict(question_id='Q1',prompt='Question',question_type=kind)
    if mode=='DARE':
        fields.update(correct_answer='A',time_seconds=1)
    if kind=='MCQ':
        fields.update(option_a='1',option_b='2',option_c='3',option_d='4')
    d,q=s.add_question(d.draft_id,expected_revision=1,**fields)
    before=path.read_bytes()
    result=s.validate_draft(d.draft_id)
    assert result.can_publish and result.issues==() and result.revision==2
    assert path.read_bytes()==before

def test_multiple_question_errors(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d,q=s.add_question(d.draft_id,expected_revision=0,question_type='MCQ',correct_answer='AB',prompt_image='images/missing.png')
    result=s.validate_draft(d.draft_id)
    assert {i.field for i in result.issues if i.draft_question_id==q.draft_question_id}=={'question_id','prompt','correct_answer','options','prompt_image'}

@pytest.mark.parametrize('fields,field',[
    (dict(question_type='MCQ',option_a='1',option_b=' 1 ',option_c='3',option_d='4',correct_answer='A'),'options'),
    (dict(question_type='FRQ',option_a='1',correct_answer='1'),'options'),
    (dict(question_type='FRQ',correct_answer=' '),'correct_answer')])
def test_answer_errors(context,fields,field):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d,q=s.add_question(d.draft_id,expected_revision=0,question_id='Q',prompt='P',**fields)
    assert any(i.field==field and i.draft_question_id==q.draft_question_id for i in s.validate_draft(d.draft_id).issues)

def test_duplicate_and_assets(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Bank',subject='Math')
    d,q=s.add_question(d.draft_id,expected_revision=1,question_id='Q',prompt='P',correct_answer='1',exemplar_file='exemplars/a.md')
    d,copy=s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=2,new_code=' Q ')
    d,a=s.put_asset(d.draft_id,'exemplars/a.md',b'![x](../images/a.png)',expected_revision=3)
    result=s.validate_draft(d.draft_id)
    assert any(i.field=='question_id' and i.draft_question_id==copy.draft_question_id for i in result.issues)
    assert any(i.asset_path=='exemplars/a.md' for i in result.issues)
    d,copy=s.update_question(d.draft_id,copy.draft_question_id,expected_revision=4,question_id='Q2')
    assert copy.payload['question_id']=='Q2' and copy.position==2
    d,a=s.put_asset(d.draft_id,'images/a.png',b'image',expected_revision=5)
    assert s.validate_draft(d.draft_id).can_publish

def test_imported_and_locked(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    assert s.validate_draft(d.draft_id).can_publish
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.validate_draft(d.draft_id).can_publish
    assert path.read_bytes()==before
    c.end()
