import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, UnitOfWork, ConstraintViolation
from database.roster import RosterStore
from database.roster_import import parse_roster
from database.roster_preview import preview_import
from database.roster_commit import commit_import, ImportResult, StaleRosterPreview
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController

@pytest.fixture
def context(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2')
        b=r.create_class('BC','3')
        yield path,db,r,a,b
    finally:
        engine.dispose()

def preview(db,a,text):
    return preview_import(db,a,parse_roster(text.encode(),filename='roster.csv'))

def test_merge_and_reimport(context):
    path,db,r,a,b=context
    for name,external,cid,active in [('Alex','001',a,True),('Sam','002',a,False),('Jordan','003',b,True),('Omitted','005',a,True)]:
        r.enroll(cid,r.create_student(name,external_id=external),active=active)
    p=preview(db,a,'external_id,display_name\n001,Alex L.\n002,Sam\n003,Jordan\n004,Taylor')
    assert commit_import(db,p,confirmed=True)==ImportResult(a,1,1,1,1)
    assert {s.display_name for s in r.roster(a)}=={'Alex','Sam','Jordan','Taylor','Omitted'}
    assert len(r.roster(b))==1
    assert len(r.search_students())==5
    with pytest.raises(StaleRosterPreview):
        commit_import(db,p,confirmed=True)
    again=preview_import(db,a,tuple(x.source for x in p.rows))
    before=path.read_bytes()
    assert commit_import(db,again,confirmed=True)==ImportResult(a,0,0,0,4)
    assert path.read_bytes()==before

@pytest.mark.parametrize('confirmation',[False,1,None])
def test_confirmation(context,confirmation):
    path,db,r,a,b=context
    p=preview(db,a,'display_name\nAlex')
    before=path.read_bytes()
    with pytest.raises(ValueError,match='confirmation'):
        commit_import(db,p,confirmed=confirmation)
    assert path.read_bytes()==before

def test_invalid_preview(context):
    path,db,r,a,b=context
    p=preview(db,a,'display_name\nAlex\nAlex')
    before=path.read_bytes()
    with pytest.raises(ValueError,match='Valid import preview'):
        commit_import(db,p,confirmed=True)
    assert path.read_bytes()==before

@pytest.mark.parametrize('change',['identity','metadata','enrollment','classroom'])
def test_stale_preview(context,change):
    path,db,r,a,b=context
    s=r.create_student('Alex',external_id='001')
    p=preview(db,a,'external_id,display_name\n001,Alex\n002,Sam')
    if change=='identity':
        r.create_student('Sam',external_id='002')
    elif change=='metadata':
        r.edit_student(s,first_name='Alexander')
    elif change=='enrollment':
        r.enroll(a,s)
    else:
        r.edit_class(a,'APPC','4')
    before=path.read_bytes()
    with pytest.raises(StaleRosterPreview):
        commit_import(db,p,confirmed=True)
    assert path.read_bytes()==before

def test_rollback_after_partial_writes(context,monkeypatch):
    path,db,r,a,b=context
    p=preview(db,a,'display_name\nAlex\nSam')
    original=UnitOfWork.add
    def fail(self,model,**values):
        if model is self.models.Student and values['display_name']=='Sam':
            raise ConstraintViolation('injected failure')
        return original(self,model,**values)
    monkeypatch.setattr(UnitOfWork,'add',fail)
    before=path.read_bytes()
    with pytest.raises(ConstraintViolation,match='injected'):
        commit_import(db,p,confirmed=True)
    assert path.read_bytes()==before
    assert r.search_students()==()
    assert r.roster(a)==()

def test_active_and_pending_lock(context):
    path,db,r,a,b=context
    data=load_startup(db)
    p=preview(db,a,'display_name\nAlex')
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        commit_import(db,p,confirmed=True)
    engine=make_engine(path)
    try:
        other=Database(engine)
        with pytest.raises(ManagementLocked):
            commit_import(other,p,confirmed=True)
        assert path.read_bytes()==before
    finally:
        engine.dispose()
    c.end()
    assert commit_import(db,p,confirmed=True).created==1

def test_archived_after_preview(context):
    path,db,r,a,b=context
    p=preview(db,a,'display_name\nAlex')
    r.archive_class(a)
    before=path.read_bytes()
    with pytest.raises(ValueError,match='archived'):
        commit_import(db,p,confirmed=True)
    assert path.read_bytes()==before
