import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database, ConstraintViolation
from database.settings import SettingsStore
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE

def controller(store):
    return SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda *args:None,settings_store=store)

@pytest.fixture
def store(tmp_path):
    path=initialize_v2(tmp_path/'settings.db')
    engine=make_engine(path)
    try:
        yield SettingsStore(Database(engine))
    finally:
        engine.dispose()

def test_defaults(store):
    c=controller(store)
    assert (c.state.truth_duration,c.state.dare_duration,c.state.truth_sectors,c.state.override_dare_duration)==(60,180,4,False)

def test_restore_after_restart(tmp_path):
    path=initialize_v2(tmp_path/'settings.db')
    engine=make_engine(path)
    try:
        c=controller(SettingsStore(Database(engine)))
        c.configure(7)
        c.configure_timers(2,4,True)
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        c=controller(SettingsStore(Database(engine)))
        assert (c.state.truth_duration,c.state.dare_duration,c.state.truth_sectors,c.state.override_dare_duration)==(120,240,7,True)
    finally:
        engine.dispose()

def test_commit_before_publish(store):
    c=controller(store)
    seen=[]
    c.subscribe(lambda state:seen.append(store.load()['truth_sectors']))
    c.configure(6)
    assert seen==[6]

def test_failed_save_does_not_publish(store,monkeypatch):
    c=controller(store)
    before=c.state
    def fail(**changes):
        raise ConstraintViolation('failed')
    monkeypatch.setattr(store,'save',fail)
    with pytest.raises(ConstraintViolation):
        c.configure_timers(2,4,True)
    assert c.state is before

def test_invalid_setting_rollback(store):
    with pytest.raises(ConstraintViolation):
        store.save(truth_seconds=120,truth_sectors=9)
    assert store.load()['truth_duration']==60

def test_repetition_flags_preserved(store):
    store.save(repeat_students=0,repeat_questions=0)
    c=controller(store)
    c.configure(5)
    with store.database.transaction() as tx:
        row=tx.require(store.database.models.AppSettings,1)
        assert (row.repeat_students,row.repeat_questions)==(0,0)
