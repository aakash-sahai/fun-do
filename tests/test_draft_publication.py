import pytest
from dataclasses import replace
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.draft_publication import InvalidDraft, StaleDraftBase
from database.question_banks import StaleBankPreview
from database.repository import RecordNotFound, UnitOfWork
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from engine.question_bank import duration_seconds
from engine.question_bank_loader import load_bank
from test_bank_catalog import context, DARE

def new(s,mode='DARE'):
    d=s.open_draft('new',mode)
    d=s.update_metadata(d.draft_id,expected_revision=0,name='New',subject='Math')
    fields=dict(question_id='Q1',prompt='Prompt')
    if mode=='DARE':
        fields.update(correct_answer='1',time_seconds=1)
    d,q=s.add_question(d.draft_id,expected_revision=1,**fields)
    return d

def preview(s,d):
    return s.preview_publication(d.draft_id,expected_revision=d.revision)

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_create_and_reuse(context,mode):
    path,db,banks=context
    s=DraftStore(db)
    d=new(s,mode)
    p=preview(s,d)
    assert p.publication.action=='CREATE'
    result=s.publish_draft(p,confirmed=True)
    key=result.catalog.latest.bank_id
    assert result.action=='CREATE'
    with pytest.raises(RecordNotFound):
        s.get_draft(d.draft_id)
    if mode=='DARE':
        assert duration_seconds(banks.loaded_bank(key).bank.questions[0].time_minutes)==1
    d2=s.open_draft('new',mode)
    assert d2.draft_id!=d.draft_id
    p2=preview(s,d2)
    assert p2.publication.action=='REUSE'
    assert s.publish_draft(p2,confirmed=True).catalog.latest.bank_id==key

def test_imported_reuse_replace(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    assert preview(s,d).publication.action=='REUSE'
    s.publish_draft(preview(s,d),confirmed=True)
    d=s.open_draft(v.external_bank_id,v.mode)
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Revised')
    p=preview(s,d)
    assert p.publication.action=='REPLACE'
    assert s.publish_draft(p,confirmed=True).catalog.latest.bank_id==key
    assert banks.get_version(key).name=='Revised'

def test_version_archived_and_lock(context):
    path,db,banks=context
    data=load_startup(db,dare_package=DARE)
    key=data.dare_id
    old=banks.loaded_bank(key)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    d=s.update_metadata(d.draft_id,expected_revision=0,name='Revised')
    p=preview(s,d)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        s.publish_draft(p,confirmed=True)
    assert path.read_bytes()==before
    c.end()
    with pytest.raises(StaleBankPreview):
        s.publish_draft(p,confirmed=True)
    banks.archive_bank(v.external_bank_id,v.mode)
    p=preview(s,d)
    assert p.publication.action=='NEW_VERSION'
    result=s.publish_draft(p,confirmed=True)
    assert not result.catalog.active and result.catalog.latest.bank_version==2
    assert banks.loaded_bank(key)==old

def test_stale_base_replacement(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    p=preview(s,d)
    loaded=load_bank(DARE)
    changed=replace(loaded,bank=replace(loaded.bank,bank_name='Changed'))
    assert banks._import_loaded(changed,'DARE')==key
    before=path.read_bytes()
    with pytest.raises(StaleDraftBase):
        s.publish_draft(p,confirmed=True)
    assert path.read_bytes()==before

def test_confirmation_revision_invalid(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('empty','DARE')
    with pytest.raises(InvalidDraft):
        preview(s,d)
    d=new(s)
    p=preview(s,d)
    with pytest.raises(ValueError,match='confirmation'):
        s.publish_draft(p)
    d=s.update_metadata(d.draft_id,expected_revision=d.revision,name='Changed')
    before=path.read_bytes()
    with pytest.raises(StaleDraftRevision):
        s.publish_draft(p,confirmed=True)
    assert path.read_bytes()==before

def test_rollback(context,monkeypatch):
    path,db,banks=context
    s=DraftStore(db)
    d=new(s)
    p=preview(s,d)
    before=path.read_bytes()
    original=UnitOfWork.delete
    def fail(self,model,identity):
        if model is self.models.BankDraft:
            raise RuntimeError('Injected failure')
        return original(self,model,identity)
    monkeypatch.setattr(UnitOfWork,'delete',fail)
    with pytest.raises(RuntimeError,match='Injected'):
        s.publish_draft(p,confirmed=True)
    assert path.read_bytes()==before
    assert s.get_draft(d.draft_id)==d
    assert banks.list_catalog()==()
