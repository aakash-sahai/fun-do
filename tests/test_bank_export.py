import pytest
from io import BytesIO
from database.bank_drafts import DraftStore
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from engine.question_bank_loader import load_bank
from engine.truth_bank_loader import load_truth_bank, write_template
from engine.question_bank import duration_seconds
from test_bank_catalog import context, DARE

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_duplicate_builtin(context,mode):
    path,db,banks=context
    keys=banks.seed_builtin()
    key=keys[mode=='DARE']
    s=DraftStore(db)
    old=banks.loaded_bank(key)
    d=s.duplicate_bank(key,'copy')
    assert d.base_bank_id is None and d.revision==0
    assert d.question_count==len(old.bank.questions)
    assert s.validate_draft(d.draft_id).can_publish
    result=s.publish_draft(s.preview_publication(d.draft_id,expected_revision=0),confirmed=True)
    assert result.action=='CREATE'
    assert banks.loaded_bank(key)==old

def test_duplicate_archived(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    banks.archive_bank(v.external_bank_id,v.mode)
    s=DraftStore(db)
    d=s.duplicate_bank(key,'copy',name='Copy')
    assert d.asset_count==len(banks.loaded_bank(key).assets)
    assert d.name=='Copy'
    with pytest.raises(ValueError,match='already exists'):
        s.duplicate_bank(key,'copy')
    with pytest.raises(ValueError,match='already exists'):
        s.duplicate_bank(key,v.external_bank_id)
    assert not banks.get_catalog(v.external_bank_id,v.mode).active

def test_dare_export(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    before=path.read_bytes()
    export=banks.export_bank(key)
    assert export.filename.endswith('.zip')
    restored=load_bank(BytesIO(export.content))
    old=banks.loaded_bank(key)
    assert [q.code for q in restored.bank.questions]==[q.code for q in old.bank.questions]
    assert restored.assets==old.assets
    assert path.read_bytes()==before

@pytest.mark.parametrize('image',[False,True])
def test_truth_export(context,image):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('truth','TRUTH')
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Truth')
    d,q=s.add_question(d.draft_id,expected_revision=1,question_id='T1',prompt='=Literal text',prompt_image='images/a.png' if image else None)
    if image:
        d,a=s.put_asset(d.draft_id,'images/a.png',b'image',expected_revision=2)
    result=s.publish_draft(s.preview_publication(d.draft_id,expected_revision=d.revision),confirmed=True)
    key=result.catalog.latest.bank_id
    export=banks.export_bank(key)
    assert export.filename.endswith('.zip' if image else '.xlsx')
    assert load_truth_bank(BytesIO(export.content))==banks.loaded_bank(key)

def test_exact_seconds(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('dare','DARE')
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Dare',subject='Math',default_time_seconds=7)
    d,q=s.add_question(d.draft_id,expected_revision=1,question_id='D1',prompt='P',correct_answer='1',time_seconds=1)
    result=s.publish_draft(s.preview_publication(d.draft_id,expected_revision=d.revision),confirmed=True)
    restored=load_bank(BytesIO(banks.export_bank(result.catalog.latest.bank_id).content))
    assert duration_seconds(restored.bank.default_time_minutes)==7
    assert duration_seconds(restored.bank.questions[0].time_minutes)==1

def test_lock_and_export(context):
    path,db,banks=context
    data=load_startup(db,dare_package=DARE)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        DraftStore(db).duplicate_bank(data.dare_id,'copy')
    assert banks.export_bank(data.dare_id).content
    assert path.read_bytes()==before
    c.end()
