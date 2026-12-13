import pytest
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.repository import Database, RecordNotFound
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

def test_assets_restart(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d,a=s.put_asset(d.draft_id,'images/a.png',b'one',expected_revision=0)
    assert a.size_bytes==3 and d.asset_count==1 and d.revision==1
    d,a=s.put_asset(d.draft_id,'images/a.png',b'two',expected_revision=1,replace=True)
    assert d.revision==2 and s.get_asset(d.draft_id,'images/a.png')==a
    engine=make_engine(path)
    try:
        assert DraftStore(Database(engine)).list_assets(d.draft_id)==(a,)
    finally:
        engine.dispose()
    d=s.delete_asset(d.draft_id,'images/a.png',expected_revision=2,confirmed=True)
    assert d.revision==3 and d.asset_count==0

@pytest.mark.parametrize('name',['../a.png','images/../a.png','images//a.png','images/a.svg','/images/a.png','images/a\\b.png','exemplars/a.txt'])
def test_unsafe_paths(context,name):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.put_asset(d.draft_id,name,b'x',expected_revision=0)
    assert path.read_bytes()==before

def test_shared_references(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d,a=s.put_asset(d.draft_id,'images/a.png',b'x',expected_revision=0)
    d,m=s.put_asset(d.draft_id,'exemplars/a.md',b'![a](../images/a.png)',expected_revision=1)
    d,q=s.add_question(d.draft_id,expected_revision=2,prompt_image='images/a.png',exemplar_file='exemplars/a.md')
    d,copy=s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=3)
    d=s.delete_question(d.draft_id,q.draft_question_id,expected_revision=4,confirmed=True)
    before=path.read_bytes()
    for name in ('images/a.png','exemplars/a.md'):
        with pytest.raises(ValueError,match='referenced'):
            s.delete_asset(d.draft_id,name,expected_revision=5,confirmed=True)
    assert path.read_bytes()==before
    d=s.delete_question(d.draft_id,copy.draft_question_id,expected_revision=5,confirmed=True)
    with pytest.raises(ValueError,match='Markdown'):
        s.delete_asset(d.draft_id,'images/a.png',expected_revision=6,confirmed=True)
    d=s.delete_asset(d.draft_id,'exemplars/a.md',expected_revision=6,confirmed=True)
    d=s.delete_asset(d.draft_id,'images/a.png',expected_revision=7,confirmed=True)
    assert d.asset_count==0

def test_guards(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','TRUTH')
    d,a=s.put_asset(d.draft_id,'images/a.png',b'x',expected_revision=0)
    before=path.read_bytes()
    for name,content in [('images/A.png',b'x'),('images/a.png',b'y'),('images/b.png',b''),('exemplars/a.md',b'x')]:
        with pytest.raises(ValueError):
            s.put_asset(d.draft_id,name,content,expected_revision=1)
    with pytest.raises(StaleDraftRevision):
        s.put_asset(d.draft_id,'images/b.png',b'x',expected_revision=0)
    with pytest.raises(ValueError):
        s.delete_asset(d.draft_id,'images/a.png',expected_revision=1)
    with pytest.raises(ValueError):
        s.add_question(d.draft_id,expected_revision=1,prompt_image='../a.png')
    assert path.read_bytes()==before

@pytest.mark.parametrize('content',[b'\xff',b'<img src="x">',b'![x](https://example.com/a.png)',b'![x][ref]'])
def test_markdown_validation(context,content):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.put_asset(d.draft_id,'exemplars/a.md',content,expected_revision=0)
    assert path.read_bytes()==before

def test_limits(context,monkeypatch):
    import database.bank_drafts as module
    monkeypatch.setattr(module,'MAX_FILE',4)
    monkeypatch.setattr(module,'MAX_TOTAL',5)
    monkeypatch.setattr(module,'MAX_ENTRIES',3)
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    d,a=s.put_asset(d.draft_id,'images/a.png',b'1234',expected_revision=0)
    for name,content in [('images/b.png',b'12345'),('images/b.png',b'12')]:
        with pytest.raises(ValueError):
            s.put_asset(d.draft_id,name,content,expected_revision=1)
    d,a=s.put_asset(d.draft_id,'images/b.png',b'1',expected_revision=1)
    with pytest.raises(ValueError):
        s.put_asset(d.draft_id,'images/c.png',b'1',expected_revision=2)

def test_isolation_and_lock(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    original=banks.loaded_bank(key)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    name=next(p for p in original.assets if p.startswith('images/'))
    d,a=s.put_asset(d.draft_id,name,b'changed',expected_revision=0,replace=True)
    assert banks.loaded_bank(key)==original
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.get_asset(d.draft_id,name)==a
    with pytest.raises(ManagementLocked):
        s.put_asset(d.draft_id,'images/new.png',b'x',expected_revision=1)
    with pytest.raises(ManagementLocked):
        s.delete_asset(d.draft_id,name,expected_revision=1,confirmed=True)
    assert path.read_bytes()==before
    c.end()
