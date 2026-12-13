from pathlib import Path
from dataclasses import replace
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.question_banks import QuestionBankStore
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from engine.question_bank_loader import load_bank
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

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_create_reuse(context,tmp_path,mode):
    path,db,s=context
    source=DARE
    if mode=='TRUTH':
        source=tmp_path/'truth.xlsx'
        write_template(source,sample=True)
    before=path.read_bytes()
    p=s.preview_import(source,mode)
    assert p.action=='CREATE' and p.proposed_version==1 and p.current is None and p.active
    assert path.read_bytes()==before
    key=(s.import_truth if mode=='TRUTH' else s.import_package)(source)
    before=path.read_bytes()
    again=s.preview_import(source,mode)
    assert again.action=='REUSE' and again.current.bank_id==key
    assert again.source_hash==p.source_hash==s.get_version(key).source_hash
    assert path.read_bytes()==before

def revised(s):
    loaded=load_bank(DARE)
    return s._prepare_import(replace(loaded,bank=replace(loaded.bank,bank_name=loaded.bank.bank_name+' revised')),'DARE')

def test_replace(context):
    path,db,s=context
    key=s.import_package(DARE)
    loaded=revised(s)
    before=path.read_bytes()
    with db.transaction() as tx:
        p=s._plan_import(tx,loaded,'DARE')
    assert p.action=='REPLACE' and p.proposed_version==1 and p.current.bank_id==key
    assert path.read_bytes()==before
    assert s._import_loaded(loaded,'DARE')==key
    assert s.get_version(key).source_hash==p.source_hash

def test_new_version_archived(context):
    path,db,s=context
    data=load_startup(db,dare_package=DARE)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    c.end()
    old=s.get_version(data.dare_id)
    s.archive_bank(old.external_bank_id,'DARE')
    loaded=revised(s)
    before=path.read_bytes()
    with db.transaction() as tx:
        p=s._plan_import(tx,loaded,'DARE')
    assert p.action=='NEW_VERSION' and p.proposed_version==2 and not p.active
    assert p.current==old and path.read_bytes()==before
    key=s._import_loaded(loaded,'DARE')
    assert s.get_version(key).source_hash==p.source_hash
    assert s.get_version(old.bank_id)==old
    assert s.current_id(old.external_bank_id,'DARE') is None

def test_preview_during_session(context):
    path,db,s=context
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.preview_import(DARE,'DARE').action=='CREATE'
    assert path.read_bytes()==before
    c.end()

def test_reserved_and_invalid_mode(context):
    path,db,s=context
    before=path.read_bytes()
    loaded=load_bank(DARE)
    with pytest.raises(ValueError,match='Reserved'):
        s._prepare_import(replace(loaded,bank=replace(loaded.bank,bank_id='__builtin_dare__')),'DARE')
    with pytest.raises(ValueError,match='Mode'):
        s.preview_import(DARE,'OTHER')
    assert path.read_bytes()==before
