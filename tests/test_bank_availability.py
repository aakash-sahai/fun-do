from pathlib import Path
from dataclasses import replace
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, RecordNotFound
from database.question_banks import QuestionBankStore
from database.management import ManagementLocked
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
def test_archive_restore(context,tmp_path,mode):
    path,db,s=context
    if mode=='TRUTH':
        package=tmp_path/'truth.xlsx'
        write_template(package,sample=True)
        key=s.import_truth(package)
    else:
        key=s.import_package(DARE)
    v=s.get_version(key)
    identity=(v.external_bank_id,mode)
    loaded=s.loaded_bank(key)
    assert not s.archive_bank(*identity).active
    assert s.current_id(*identity) is None
    assert s.list_catalog()==()
    assert s.list_versions(*identity)==(v,)
    assert s.loaded_bank(key)==loaded
    before=path.read_bytes()
    assert not s.archive_bank(*identity).active
    assert path.read_bytes()==before
    assert s.restore_bank(*identity).active
    assert s.current_id(*identity)==key
    before=path.read_bytes()
    assert s.restore_bank(*identity).active
    assert path.read_bytes()==before
    assert s.get_version(key)==v

def test_builtin_and_missing(context):
    path,db,s=context
    s.seed_builtin()
    before=path.read_bytes()
    for identity in [('__builtin_truth__','TRUTH'),('__builtin_dare__','DARE')]:
        with pytest.raises(ValueError,match='Built-in'):
            s.archive_bank(*identity)
        assert s.restore_bank(*identity).active
    for method in (s.archive_bank,s.restore_bank):
        with pytest.raises(RecordNotFound):
            method('missing','DARE')
    assert path.read_bytes()==before

def test_referenced_archive_reimport_restore(context):
    path,db,s=context
    data=load_startup(db,dare_package=DARE)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    c.end()
    old=s.get_version(data.dare_id)
    identity=(old.external_bank_id,old.mode)
    original=s.loaded_bank(old.bank_id)
    s.archive_bank(*identity)
    assert s.import_package(DARE)==old.bank_id
    assert s.current_id(*identity) is None
    loaded=load_bank(DARE)
    changed=replace(loaded,bank=replace(loaded.bank,bank_name=loaded.bank.bank_name+' revised'))
    new=s._import_loaded(changed,'DARE')
    assert new!=old.bank_id
    assert s.current_id(*identity) is None
    assert s.get_version(old.bank_id)==old
    assert s.loaded_bank(old.bank_id)==original
    restored=s.restore_bank(*identity)
    assert restored.latest.bank_id==new
    assert s.current_id(*identity)==new
    assert s.list_versions(*identity)[1]==old

@pytest.mark.parametrize('operation',['archive_bank','restore_bank'])
def test_active_and_recovery_lock(context,operation):
    path,db,s=context
    key=s.import_package(DARE)
    v=s.get_version(key)
    identity=(v.external_bank_id,v.mode)
    if operation=='restore_bank':
        s.archive_bank(*identity)
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        getattr(s,operation)(*identity)
    engine=make_engine(path)
    try:
        other=QuestionBankStore(Database(engine))
        with pytest.raises(ManagementLocked):
            getattr(other,operation)(*identity)
        assert path.read_bytes()==before
    finally:
        engine.dispose()
    c.end()
    assert getattr(s,operation)(*identity).active==(operation=='restore_bank')
