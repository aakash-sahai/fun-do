import json
import pytest
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.repository import Database, RecordNotFound
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

def test_new_resume_restart(context):
    path,db,banks=context
    s=DraftStore(db)
    assert s.list_drafts()==()
    d=s.open_draft(' new ','dare')
    assert d.external_bank_id=='new' and d.mode=='DARE'
    assert d.revision==0 and d.base_bank_id is None and d.question_count==d.asset_count==0
    assert banks.list_catalog()==()
    before=path.read_bytes()
    assert s.open_draft('new','DARE')==d
    assert s.get_draft(d.draft_id)==d
    assert s.list_drafts(mode='truth')==()
    assert path.read_bytes()==before
    engine=make_engine(path)
    try:
        assert DraftStore(Database(engine)).list_drafts()==(d,)
    finally:
        engine.dispose()

def test_copy_and_discard(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    original=banks.loaded_bank(key)
    banks.archive_bank(v.external_bank_id,v.mode)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    assert d.base_bank_id==key and d.base_source_hash==v.source_hash
    assert d.question_count==len(original.bank.questions)
    assert d.asset_count==len(original.assets)
    with db.transaction() as tx:
        row=tx.require(tx.models.BankDraft,d.draft_id)
        payloads=[json.loads(q.payload_json) for q in row.questions]
        assert [p['question_id'] for p in payloads]==[q.code for q in original.bank.questions]
        assert [p['prompt'] for p in payloads]==[q.prompt for q in original.bank.questions]
        assert {a.relative_path:a.content for a in row.assets}==dict(original.assets)
    s.discard_draft(d.draft_id,expected_revision=0,confirmed=True)
    assert s.list_drafts()==()
    with db.transaction() as tx:
        assert not tx.list(tx.models.DraftQuestion)
        assert not tx.list(tx.models.DraftAsset)
    assert banks.loaded_bank(key)==original
    assert not banks.get_catalog(v.external_bank_id,v.mode).active

def test_identity_and_discard_guards(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('same','TRUTH')
    other=s.open_draft('same','DARE')
    assert d.draft_id!=other.draft_id
    before=path.read_bytes()
    for identity in [('','DARE'),('__builtin_truth__','TRUTH'),('x','OTHER')]:
        with pytest.raises(ValueError):
            s.open_draft(*identity)
    with pytest.raises(ValueError,match='confirmation'):
        s.discard_draft(d.draft_id,expected_revision=0)
    with pytest.raises(StaleDraftRevision):
        s.discard_draft(d.draft_id,expected_revision=1,confirmed=True)
    with pytest.raises(ValueError):
        s.discard_draft(d.draft_id,expected_revision=False,confirmed=True)
    with pytest.raises(RecordNotFound):
        s.get_draft(999)
    assert path.read_bytes()==before

def test_management_lock(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.get_draft(d.draft_id)==d
    assert s.list_drafts()==(d,)
    with pytest.raises(ManagementLocked):
        s.open_draft('other','DARE')
    with pytest.raises(ManagementLocked):
        s.discard_draft(d.draft_id,expected_revision=0,confirmed=True)
    engine=make_engine(path)
    try:
        with pytest.raises(ManagementLocked):
            DraftStore(Database(engine)).open_draft('other','DARE')
        assert path.read_bytes()==before
    finally:
        engine.dispose()
    c.end()
    s.discard_draft(d.draft_id,expected_revision=0,confirmed=True)
