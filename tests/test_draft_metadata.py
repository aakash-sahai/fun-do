import pytest
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.repository import Database
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

def test_partial_updates_and_restart(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    a=s.update_metadata(d.draft_id,expected_revision=0,name='Unit 6',subject='Math',default_time_seconds=91)
    assert a.revision==1 and a.default_time_seconds==91
    b=s.update_metadata(d.draft_id,expected_revision=1,description='Trigonometry')
    assert b.revision==2 and b.name=='Unit 6' and b.subject=='Math'
    assert b.created_at==d.created_at and b.updated_at!=d.updated_at
    c=s.update_metadata(d.draft_id,expected_revision=2,name='',default_time_seconds=None)
    assert c.revision==3 and c.name=='' and c.default_time_seconds is None
    engine=make_engine(path)
    try:
        assert DraftStore(Database(engine)).get_draft(d.draft_id)==c
    finally:
        engine.dispose()

@pytest.mark.parametrize('changes',[{}, {'name':None},{'subject':3},{'description':'bad\x00text'},
    {'format_version':'2.0'},{'default_time_seconds':True},{'default_time_seconds':0},
    {'default_time_seconds':1.5},{'default_time_seconds':2**63},{'external_bank_id':'other'},
    {'base_bank_id':None},{'revision':9}])
def test_invalid_metadata(context,changes):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.update_metadata(d.draft_id,expected_revision=0,**changes)
    assert path.read_bytes()==before

def test_truth_duration(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','TRUTH')
    before=path.read_bytes()
    with pytest.raises(ValueError,match='Truth'):
        s.update_metadata(d.draft_id,expected_revision=0,default_time_seconds=60)
    assert path.read_bytes()==before
    assert s.update_metadata(d.draft_id,expected_revision=0,name='Truth',default_time_seconds=None).revision==1

def test_stale_second_editor(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    engine=make_engine(path)
    try:
        other=DraftStore(Database(engine))
        a=other.get_draft(d.draft_id)
        saved=s.update_metadata(d.draft_id,expected_revision=0,name='First')
        before=path.read_bytes()
        with pytest.raises(StaleDraftRevision):
            other.update_metadata(a.draft_id,expected_revision=a.revision,name='Second')
        with pytest.raises(StaleDraftRevision):
            other.discard_draft(a.draft_id,expected_revision=a.revision,confirmed=True)
        assert path.read_bytes()==before
        assert other.get_draft(a.draft_id)==saved
        assert other.update_metadata(a.draft_id,expected_revision=1,name='Second').revision==2
    finally:
        engine.dispose()

def test_published_isolation_and_lock(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    v=banks.get_version(key)
    content=banks.loaded_bank(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    saved=s.update_metadata(d.draft_id,expected_revision=0,name='Revised')
    assert saved.base_bank_id==key and saved.base_source_hash==v.source_hash
    assert saved.question_count==d.question_count and saved.asset_count==d.asset_count
    assert banks.get_version(key)==v and banks.loaded_bank(key)==content
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        s.update_metadata(d.draft_id,expected_revision=1,name='Locked')
    assert path.read_bytes()==before
    c.end()
    assert s.update_metadata(d.draft_id,expected_revision=1,name='Revised').revision==2
