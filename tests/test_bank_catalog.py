from pathlib import Path
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, RecordNotFound
from database.question_banks import QuestionBankStore
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from engine.truth_bank_loader import write_template

DARE=Path(__file__).parent/'fixtures'/'APPC_Sample_QB.zip'

@pytest.fixture
def context(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        yield path,db,QuestionBankStore(db)
    finally:
        engine.dispose()

def test_empty_catalog(context):
    _,db,s=context
    assert s.list_catalog()==()

def test_builtin_records(context):
    path,db,s=context
    truth,dare=s.seed_builtin()
    before=path.read_bytes()
    records=s.list_catalog()
    assert len(records)==2
    assert all(r.active and r.builtin and r.version_count==1 for r in records)
    assert s.get_catalog('__builtin_truth__','truth').latest.bank_id==truth
    assert s.get_version(dare).question_count==6
    assert s.get_version(truth).question_count==5
    assert path.read_bytes()==before

def test_imported_and_archived(context,tmp_path):
    _,db,s=context
    s.seed_builtin()
    package=tmp_path/'truth.xlsx'
    write_template(package,sample=True)
    tid=s.import_truth(package)
    did=s.import_package(DARE)
    t=s.get_version(tid)
    d=s.get_version(did)
    assert t.mode=='TRUTH' and d.mode=='DARE'
    assert not s.get_catalog(d.external_bank_id,d.mode).builtin
    with db.transaction() as tx:
        tx.update(tx.models.BankCatalog,(d.external_bank_id,d.mode),active=0)
    assert len(s.list_catalog())==3
    assert len(s.list_catalog(include_archived=True))==4
    assert len(s.list_catalog(mode='dare',include_archived=True))==2
    assert not s.get_catalog(d.external_bank_id,d.mode).active
    assert s.list_versions(d.external_bank_id,d.mode)==(d,)
    assert s.current_id(d.external_bank_id,d.mode) is None
    assert s.loaded_bank(did).bank.questions

def test_versions_and_references(context):
    path,db,s=context
    data=load_startup(db,dare_package=DARE)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    old=s.get_version(data.dare_id)
    assert old.session_count==1
    assert s.get_catalog(old.external_bank_id,old.mode).latest==old
    assert path.read_bytes()==before
    c.end()
    from engine.question_bank_loader import load_bank
    from dataclasses import replace
    loaded=load_bank(DARE)
    changed=replace(loaded,bank=replace(loaded.bank,bank_name=loaded.bank.bank_name+' revised'))
    new=s._import_loaded(changed,'DARE')
    versions=s.list_versions(old.external_bank_id,old.mode)
    assert [v.bank_id for v in versions]==[new,old.bank_id]
    assert versions[0].bank_version==2 and versions[0].session_count==0
    assert versions[1]==old
    assert s.get_catalog(old.external_bank_id,old.mode).version_count==2

def test_invalid_queries(context):
    _,db,s=context
    with pytest.raises(ValueError):
        s.list_catalog(mode='OTHER')
    with pytest.raises(ValueError):
        s.list_catalog(include_archived=1)
    with pytest.raises(RecordNotFound):
        s.get_catalog('missing','TRUTH')
    with pytest.raises(RecordNotFound):
        s.list_versions('missing','DARE')
    with pytest.raises(RecordNotFound):
        s.get_version(999)
