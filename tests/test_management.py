"""Management lock is persistent, transactional and independent of UI state."""
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.management import ManagementLocked, management_transaction
from database.roster import RosterStore
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController

@pytest.fixture
def context(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db)
        c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
        yield path,db,data,c
    finally:
        engine.dispose()

@pytest.mark.parametrize('operation',['class','student','enroll'])
def test_roster_mutation_locked(context,operation):
    path,db,data,c=context
    roster=RosterStore(db)
    class_id=roster.create_class('Regular','2')
    student_id=roster.create_student('Regular student')
    roster.enroll(class_id,student_id)
    c.start('APPC','2')
    before=path.read_bytes()
    actions={'class':lambda:roster.create_class('Other','3'),
             'student':lambda:roster.create_student('New'),
             'enroll':lambda:roster.enroll(class_id,student_id,active=False)}
    with pytest.raises(ManagementLocked):
        actions[operation]()
    assert path.read_bytes()==before
    assert len(roster.roster(data.class_id))==len(data.student_ids)
    assert roster.get_enrollment(class_id,student_id).active
    c.end()
    actions[operation]()
    if operation=='enroll':
        assert not roster.get_enrollment(class_id,student_id).active

def test_pending_recovery_lock(context):
    path,db,data,c=context
    c.start('APPC','2')
    engine=make_engine(path)
    try:
        other=Database(engine)
        with pytest.raises(ManagementLocked):
            with management_transaction(other):
                pytest.fail('Locked transaction yielded')
        startup=load_startup(other)
        restored=SessionController(startup.randomizer,lambda *args:None,session_store=SessionStore(other,startup))
        restored.abandon_previous(c.session_id,confirmed=True)
        assert RosterStore(other).create_class('New','3')
    finally:
        engine.dispose()

def test_management_rollback(context):
    path,db,data,c=context
    before=path.read_bytes()
    with pytest.raises(ValueError,match='injected'):
        with management_transaction(db) as tx:
            tx.add(tx.models.ClassRoom,class_name='New',period='3')
            raise ValueError('injected')
    assert path.read_bytes()==before

def test_writer_reserved_before_guard(context):
    from contextlib import closing
    import sqlite3
    path,db,data,c=context
    with management_transaction(db):
        with closing(sqlite3.connect(path,timeout=0)) as other:
            with pytest.raises(sqlite3.OperationalError,match='locked'):
                other.execute('BEGIN IMMEDIATE')
