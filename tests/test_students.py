"""Student identity management on schema v4."""
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, ConstraintViolation, RecordNotFound
from database.management import ManagementLocked
from database.roster import RosterStore, StudentRecord
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController

@pytest.fixture
def context(tmp_path):
    engine=make_engine(initialize_v4(tmp_path/'game.db'))
    try:
        db=Database(engine)
        yield db,RosterStore(db)
    finally:
        engine.dispose()

def test_create_edit_identity(context):
    db,r=context
    s=r.create_student(' Alex ',external_id=' 001 ',first_name=' Alex ',last_name=' ')
    assert r.get_student(s)==StudentRecord(s,'Alex','001','Alex',None)
    assert r.edit_student(s,last_name='Lee')==StudentRecord(s,'Alex','001','Alex','Lee')
    assert r.edit_student(s,external_id=None).external_id is None
    assert r.get_student(s).student_id==s

@pytest.mark.parametrize('fields',[{'display_name':' '},{'display_name':None},
    {'display_name':'Alex','external_id':123},{'display_name':'Alex','first_name':False}])
def test_invalid_fields(context,fields):
    db,r=context
    with pytest.raises(ValueError):
        r.create_student(**fields)
    assert r.search_students()==()

def test_search(context):
    db,r=context
    b=r.create_student('Zoe',external_id='001',first_name='Zoë',last_name='Lee')
    a=r.create_student('alex',last_name='LEE')
    assert [s.student_id for s in r.search_students(' lee ')]==[a,b]
    assert [s.student_id for s in r.search_students('001')]==[b]
    assert [s.student_id for s in r.search_students('ZOË')]==[b]
    assert r.search_students('missing')==()
    assert len(r.search_students())==2

def test_external_id_unique(context):
    db,r=context
    a=r.create_student('Alex',external_id='001')
    b=r.create_student('Alex')
    with pytest.raises(ConstraintViolation):
        r.create_student('Other',external_id='001')
    with pytest.raises(ConstraintViolation):
        r.edit_student(b,external_id='001')
    assert r.get_student(b).external_id is None
    assert r.get_student(a).external_id=='001'

def test_missing_and_invalid_edit(context):
    db,r=context
    with pytest.raises(RecordNotFound):
        r.get_student(999)
    with pytest.raises(RecordNotFound):
        r.edit_student(999,display_name='Alex')
    s=r.create_student('Alex')
    for fields in ({},{'student_id':42},{'display_name':''}):
        with pytest.raises((ValueError,TypeError)):
            r.edit_student(s,**fields)
    assert r.get_student(s).display_name=='Alex'

def test_rename_checks_all_active_classes(context):
    db,r=context
    a=r.create_class('APPC','2')
    b=r.create_class('BC','3')
    s=r.create_student('Alex')
    t=r.create_student('Sam')
    r.enroll(a,s)
    r.enroll(b,s)
    r.enroll(b,t)
    with pytest.raises(ValueError,match='unique'):
        r.edit_student(s,display_name='Sam')
    assert r.roster(a)[0].display_name=='Alex'
    r.enroll(b,t,active=False)
    r.edit_student(s,display_name='Sam')
    assert r.roster(a)[0].display_name=='Sam'
    assert r.roster(b)[0].display_name=='Sam'

def test_archived_class_restore_checks_renamed_student(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    t=r.create_student('Sam')
    r.enroll(a,s)
    r.enroll(a,t)
    r.archive_class(a)
    r.edit_student(s,display_name='Sam')
    with pytest.raises(ValueError,match='unique'):
        r.restore_class(a)

def test_demo_identity_reserved(context):
    db,r=context
    with pytest.raises(ValueError,match='reserved'):
        r.create_student('Alex',external_id='__demo__:1')
    a=r.seed_demo(['Alex','Sam'])
    s=r.roster(a)[0].student_id
    with pytest.raises(ValueError,match='reserved'):
        r.edit_student(s,display_name='Other')
    t=r.create_student('Other')
    with pytest.raises(ValueError,match='reserved'):
        r.edit_student(t,external_id='__demo__:99')

def test_active_lock(context):
    db,r=context
    s=r.create_student('Alex')
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    with pytest.raises(ManagementLocked):
        r.edit_student(s,display_name='Other')
    assert r.get_student(s).display_name=='Alex'
    assert r.search_students('Alex')
    c.end()
    assert r.edit_student(s,display_name='Other').display_name=='Other'
