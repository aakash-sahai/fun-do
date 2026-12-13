import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.roster import RosterStore
from database.roster_import import parse_roster
from database.roster_preview import preview_import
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

def test_all_actions(context):
    path,db,r,a,b=context
    for name,external,cid,active in [('Alex','001',a,True),('Sam','002',a,False),('Jordan','003',b,True)]:
        s=r.create_student(name,external_id=external)
        r.enroll(cid,s,active=active)
    before=path.read_bytes()
    p=preview(db,a,'external_id,display_name\n001,Alex\n002,Sam\n003,Jordan\n004,Taylor')
    assert p.can_commit
    assert [x.action for x in p.rows]==['UNCHANGED','REACTIVATE','ENROLL','CREATE']
    assert path.read_bytes()==before

def test_metadata_retained(context):
    _,db,r,a,b=context
    s=r.create_student('Alex',external_id='001',first_name='Alexander')
    r.enroll(b,s)
    p=preview(db,a,'external_id,first_name,display_name\n001,Alex,Alex L.')
    assert p.can_commit and p.rows[0].student.student_id==s
    assert p.rows[0].student.display_name=='Alex'
    assert len(p.rows[0].warnings)==2
    assert r.get_student(s).first_name=='Alexander'

def test_local_name_only(context):
    _,db,r,a,b=context
    s=r.create_student('Alex')
    t=r.create_student('Sam')
    r.enroll(a,s,active=False)
    r.enroll(b,t)
    p=preview(db,a,'display_name\nAlex\nSam')
    assert p.can_commit
    assert [x.action for x in p.rows]==['REACTIVATE','CREATE']
    assert p.rows[0].student.student_id==s

def test_ambiguous_local(context):
    _,db,r,a,b=context
    for external in ('001','002'):
        r.enroll(a,r.create_student('Alex',external_id=external),active=False)
    p=preview(db,a,'display_name\nAlex')
    assert not p.can_commit
    assert 'Ambiguous' in p.rows[0].errors[0]

def test_conflict_existing(context):
    _,db,r,a,b=context
    r.enroll(a,r.create_student('Alex',external_id='001'))
    p=preview(db,a,'external_id,display_name\n002,Alex')
    assert not p.can_commit and p.rows[0].action=='ERROR'

def test_conflict_incoming(context):
    _,db,r,a,b=context
    p=preview(db,a,'external_id,display_name\n001,Alex\n002,Alex')
    assert not p.can_commit
    assert p.rows[1].action=='ERROR'

def test_duplicate_identity(context):
    _,db,r,a,b=context
    r.enroll(a,r.create_student('Alex',external_id='001'))
    p=preview(db,a,'external_id,display_name\n001,Alex\n,Alex')
    assert not p.can_commit
    assert 'more than once' in p.rows[1].errors[0]

def test_effective_label_conflict(context):
    _,db,r,a,b=context
    r.enroll(a,r.create_student('Alex',external_id='001'))
    r.enroll(b,r.create_student('Alex',external_id='002'))
    p=preview(db,a,'external_id,display_name\n002,Alex L.')
    assert not p.can_commit

def test_archived_and_demo(context):
    _,db,r,a,b=context
    r.archive_class(a)
    with pytest.raises(ValueError,match='archived'):
        preview(db,a,'display_name\nAlex')
    demo=load_startup(db)
    with pytest.raises(ValueError,match='reserved'):
        preview(db,demo.class_id,'display_name\nAlex')

def test_read_only_during_session(context):
    path,db,r,a,b=context
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert preview(db,a,'display_name\nAlex').can_commit
    assert path.read_bytes()==before
    c.end()
