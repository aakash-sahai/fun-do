import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database, ConstraintViolation
from database.roster import RosterStore
from engine.demo_data import STUDENTS

@pytest.fixture
def store(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'roster.db'))
    try:
        yield RosterStore(Database(engine))
    finally:
        engine.dispose()

def test_shared_student_identity(store):
    a=store.create_class('APPC','1')
    b=store.create_class('APPC','2')
    s=store.create_student('Alex',external_id='123')
    store.enroll(a,s)
    store.enroll(b,s)
    assert store.roster(a)==store.roster(b)
    assert store.roster(a)[0].student_id==s

def test_duplicate_names_are_distinct(store):
    a=store.create_class('APPC','1')
    for external in ('1','2'):
        store.enroll(a,store.create_student('Alex',external_id=external))
    assert len({s.student_id for s in store.roster(a)})==2

def test_enrollment_deactivation(store):
    a=store.create_class('APPC','1')
    s=store.create_student('Alex')
    store.enroll(a,s)
    store.enroll(a,s,active=False)
    assert store.roster(a)==()
    store.enroll(a,s)
    assert store.roster(a)[0].student_id==s

def test_duplicate_external_id(store):
    store.create_student('Alex',external_id='1')
    with pytest.raises(ConstraintViolation):
        store.create_student('Sam',external_id='1')

def test_invalid_enrollment(store):
    a=store.create_class('APPC','1')
    with pytest.raises(ConstraintViolation):
        store.enroll(a,999)
    assert store.roster(a)==()

def test_demo_idempotent_and_non_destructive(store):
    a=store.seed_demo(STUDENTS)
    assert tuple(s.display_name for s in store.roster(a))==STUDENTS
    store.enroll(a,store.roster(a)[0].student_id,active=False)
    assert store.seed_demo(STUDENTS)==a
    assert tuple(s.display_name for s in store.roster(a))==STUDENTS[1:]

def test_roster_reopen(tmp_path):
    path=initialize_v2(tmp_path/'roster.db')
    engine=make_engine(path)
    try:
        store=RosterStore(Database(engine))
        a=store.create_class('APPC','1')
        s=store.create_student('Alex')
        store.enroll(a,s)
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        assert RosterStore(Database(engine)).roster(a)[0].student_id==s
    finally:
        engine.dispose()
