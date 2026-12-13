"""Enrollment lifecycle and classroom-local label uniqueness."""
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, RecordNotFound
from database.management import ManagementLocked
from database.roster import RosterStore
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

def test_lifecycle(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    first=r.enroll(a,s)
    assert first.active and first.student.student_id==s
    assert r.enroll(a,s)==first
    assert r.get_enrollment(a,s)==first
    assert not r.deactivate_enrollment(a,s).active
    assert r.list_enrollments(a)==()
    assert len(r.list_enrollments(a,include_inactive=True))==1
    assert r.roster(a)==()
    assert r.reactivate_enrollment(a,s)==first
    assert r.roster(a)[0].student_id==s

def test_duplicate_labels(context):
    db,r=context
    a=r.create_class('APPC','2')
    b=r.create_class('BC','3')
    s=r.create_student('Alex')
    t=r.create_student('Alex')
    r.enroll(a,s)
    r.enroll(b,t)
    with pytest.raises(ValueError,match='unique'):
        r.enroll(a,t)
    assert len(r.list_enrollments(a,include_inactive=True))==1
    r.deactivate_enrollment(a,s)
    r.enroll(a,t)
    with pytest.raises(ValueError,match='unique'):
        r.reactivate_enrollment(a,s)
    with pytest.raises(ValueError,match='unique'):
        r.enroll(a,s)
    assert not r.get_enrollment(a,s).active

def test_independent_enrollments(context):
    db,r=context
    a=r.create_class('APPC','2')
    b=r.create_class('BC','3')
    s=r.create_student('Alex')
    r.enroll(a,s)
    r.enroll(b,s)
    r.deactivate_enrollment(a,s)
    assert r.get_enrollment(b,s).active
    assert r.get_student(s).display_name=='Alex'

def test_archived_class(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    t=r.create_student('Sam')
    r.enroll(a,s)
    r.archive_class(a)
    assert r.list_enrollments(a)[0].active
    r.deactivate_enrollment(a,s)
    with pytest.raises(ValueError,match='archived'):
        r.reactivate_enrollment(a,s)
    with pytest.raises(ValueError,match='archived'):
        r.enroll(a,t)
    r.restore_class(a)
    assert r.reactivate_enrollment(a,s).active

def test_missing_records(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    for action in (r.get_enrollment,r.deactivate_enrollment,r.reactivate_enrollment):
        with pytest.raises(RecordNotFound):
            action(a,s)
    with pytest.raises(RecordNotFound):
        r.enroll(a,999)
    with pytest.raises(RecordNotFound):
        r.enroll(999,s)
    with pytest.raises(RecordNotFound):
        r.list_enrollments(999)

def test_demo_protection(context):
    db,r=context
    a=r.seed_demo(['Alex','Sam'])
    s=r.roster(a)[0].student_id
    t=r.create_student('Other')
    with pytest.raises(ValueError,match='reserved'):
        r.deactivate_enrollment(a,s)
    with pytest.raises(ValueError,match='reserved'):
        r.enroll(a,t)
    assert r.enroll(a,s).active

@pytest.mark.parametrize('operation',['enroll','deactivate','reactivate'])
def test_active_lock(context,operation):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    t=r.create_student('Sam')
    r.enroll(a,s)
    r.enroll(a,t,active=False)
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=r.list_enrollments(a,include_inactive=True)
    actions={'enroll':lambda:r.enroll(a,t),'deactivate':lambda:r.deactivate_enrollment(a,s),
             'reactivate':lambda:r.reactivate_enrollment(a,t)}
    with pytest.raises(ManagementLocked):
        actions[operation]()
    assert r.list_enrollments(a,include_inactive=True)==before
    c.end()
    actions[operation]()

def test_invalid_flags(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    with pytest.raises(ValueError):
        r.enroll(a,s,active=1)
    with pytest.raises(ValueError):
        r.list_enrollments(a,include_inactive=1)
