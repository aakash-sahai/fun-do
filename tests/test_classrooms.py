"""Classroom lifecycle, history preservation and management lock."""
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database, ConstraintViolation, RecordNotFound
from database.management import ManagementLocked
from database.roster import RosterStore, Classroom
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

def test_create_list_edit(context):
    db,r=context
    a=r.create_class(' APPC ',' 2 ',' 2026-27 ')
    b=r.create_class('BC','1')
    assert r.get_class(a)==Classroom(a,'APPC','2','2026-27',True)
    assert [c.class_id for c in r.list_classes()]==[a,b]
    assert r.edit_class(a,'Precalculus','3','2026-27')==Classroom(a,'Precalculus','3','2026-27',True)
    assert [c.class_id for c in r.list_classes()]==[b,a]

@pytest.mark.parametrize('fields',[('', '2',''),('APPC',' ',''),
    (None,'2',''),('APPC','2',2026)])
def test_invalid_class(context,fields):
    db,r=context
    with pytest.raises(ValueError):
        r.create_class(*fields)
    assert r.list_classes()==()

def test_duplicate_identity(context):
    db,r=context
    a=r.create_class('APPC','2')
    b=r.create_class('APPC','3')
    r.archive_class(a)
    with pytest.raises(ConstraintViolation):
        r.create_class('APPC','2')
    with pytest.raises(ConstraintViolation):
        r.edit_class(b,'APPC','2')
    assert r.get_class(b).period=='3'

def test_archive_restore_enrollments(context):
    db,r=context
    a=r.create_class('APPC','2')
    s=r.create_student('Alex')
    r.enroll(a,s)
    original=r.roster(a)
    assert not r.archive_class(a).active
    assert not r.archive_class(a).active
    assert r.list_classes()==()
    assert r.list_classes(include_archived=True)==(r.get_class(a),)
    assert r.roster(a)==()
    assert r.restore_class(a).active
    assert r.restore_class(a).active
    assert r.roster(a)==original

def test_missing_class(context):
    db,r=context
    for action in (r.get_class,r.archive_class,r.restore_class):
        with pytest.raises(RecordNotFound):
            action(999)
    with pytest.raises(RecordNotFound):
        r.edit_class(999,'APPC','2')

def test_demo_protection(context):
    db,r=context
    with pytest.raises(ValueError,match='reserved'):
        r.create_class('Demo','Demo')
    a=r.seed_demo(['Alex','Sam'])
    original=r.roster(a)
    assert not r.archive_class(a).active
    assert r.roster(a)==()
    assert r.restore_class(a).active
    assert r.roster(a)==original
    with pytest.raises(ValueError,match='reserved'):
        r.edit_class(a,'Other','2')
    assert r.seed_demo(['Other'])==a

@pytest.mark.parametrize('operation',['edit','archive','restore'])
def test_active_lock(context,operation):
    db,r=context
    a=r.create_class('APPC','2')
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=r.get_class(a)
    actions={'edit':lambda:r.edit_class(a,'Other','3'),
             'archive':lambda:r.archive_class(a),
             'restore':lambda:r.restore_class(a)}
    with pytest.raises(ManagementLocked):
        actions[operation]()
    assert r.get_class(a)==before
    c.end()
    actions[operation]()

def test_restore_rejects_duplicate_labels(context):
    db,r=context
    a=r.create_class('APPC','2')
    r.archive_class(a)
    # Simulate legacy data with duplicate labels, before M7.2d validation.
    with db.transaction() as tx:
        for _ in range(2):
            s=tx.add(tx.models.Student,display_name='Alex')
            tx.add(tx.models.ClassEnrollment,class_id=a,student_id=s.student_id)
    with pytest.raises(ValueError,match='unique'):
        r.restore_class(a)
    assert not r.get_class(a).active
