from dataclasses import replace
import pytest
from database.question_banks import StaleBankPreview, QuestionBankStore
from database.repository import Database, UnitOfWork, ConstraintViolation
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_import_preview import context, DARE, revised
from engine.truth_bank_loader import write_template

def plan(db,s):
    with db.transaction() as tx:
        return s._plan_import(tx,revised(s),'DARE')

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_create_reuse(context,tmp_path,mode):
    path,db,s=context
    source=tmp_path/DARE.name
    if mode=='TRUTH':
        source=tmp_path/'truth.xlsx'
        write_template(source,sample=True)
    else:
        source.write_bytes(DARE.read_bytes())
    p=s.preview_import(source,mode)
    source.unlink()
    result=s.commit_import(p,confirmed=True)
    assert result.action=='CREATE'
    assert result.catalog.latest.source_hash==p.source_hash
    with db.transaction() as tx:
        again=s._plan_import(tx,p.loaded,mode)
    before=path.read_bytes()
    assert s.commit_import(again,confirmed=True).action=='REUSE'
    assert path.read_bytes()==before
    with pytest.raises(StaleBankPreview):
        s.commit_import(p,confirmed=True)

@pytest.mark.parametrize('confirmed',[False,1,None])
def test_confirmation(context,confirmed):
    path,db,s=context
    p=s.preview_import(DARE,'DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError,match='confirmation'):
        s.commit_import(p,confirmed=confirmed)
    assert path.read_bytes()==before

def test_replace(context):
    path,db,s=context
    key=s.import_package(DARE)
    p=plan(db,s)
    result=s.commit_import(p,confirmed=True)
    assert result.action=='REPLACE'
    assert result.catalog.latest.bank_id==key
    assert result.catalog.latest.source_hash==p.source_hash

def test_new_version_archived(context):
    path,db,s=context
    data=load_startup(db,dare_package=DARE)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    c.end()
    old=s.get_version(data.dare_id)
    content=s.loaded_bank(old.bank_id)
    s.archive_bank(old.external_bank_id,'DARE')
    p=plan(db,s)
    result=s.commit_import(p,confirmed=True)
    assert result.action=='NEW_VERSION'
    assert result.catalog.latest.bank_version==2
    assert not result.catalog.active
    assert s.get_version(old.bank_id)==old
    assert s.loaded_bank(old.bank_id)==content

@pytest.mark.parametrize('change',['archive','replace','reference','tamper'])
def test_stale(context,change):
    path,db,s=context
    key=s.import_package(DARE)
    p=plan(db,s)
    if change=='archive':
        s.archive_bank(p.current.external_bank_id,'DARE')
    elif change=='replace':
        s._import_loaded(p.loaded,'DARE')
    elif change=='reference':
        data=load_startup(db,dare_package=DARE)
        c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        c.start('Demo','Demo')
        c.end()
    else:
        p=replace(p,source_hash='invalid')
    before=path.read_bytes()
    with pytest.raises(StaleBankPreview):
        s.commit_import(p,confirmed=True)
    assert path.read_bytes()==before

@pytest.mark.parametrize('existing',[False,True])
def test_rollback(context,monkeypatch,existing):
    path,db,s=context
    if existing:
        key=s.import_package(DARE)
        original=s.loaded_bank(key)
        p=plan(db,s)
    else:
        p=s.preview_import(DARE,'DARE')
    add=UnitOfWork.add
    def fail(self,model,**values):
        if model is self.models.QuestionAsset:
            raise ConstraintViolation('injected asset failure')
        return add(self,model,**values)
    monkeypatch.setattr(UnitOfWork,'add',fail)
    before=path.read_bytes()
    with pytest.raises(ConstraintViolation,match='injected'):
        s.commit_import(p,confirmed=True)
    assert path.read_bytes()==before
    if existing:
        assert s.loaded_bank(key)==original
    else:
        assert s.list_catalog()==()

def test_management_lock(context):
    path,db,s=context
    key=s.import_package(DARE)
    p=s.preview_import(DARE,'DARE')
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        s.commit_import(p,confirmed=True)
    engine=make_engine(path)
    try:
        with pytest.raises(ManagementLocked):
            QuestionBankStore(Database(engine)).commit_import(p,confirmed=True)
        assert path.read_bytes()==before
    finally:
        engine.dispose()
    c.end()
    assert s.commit_import(p,confirmed=True).catalog.latest.bank_id==key
