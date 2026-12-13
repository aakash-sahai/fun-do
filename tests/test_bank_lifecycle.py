from dataclasses import replace
import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database, ConstraintViolation
from database.question_banks import QuestionBankStore
from engine.demo_data import TRUTH

@pytest.fixture
def store(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'banks.db'))
    try:
        yield QuestionBankStore(Database(engine))
    finally:
        engine.dispose()

def use(store,truth,dare):
    with store.database.transaction() as tx:
        m=tx.models
        classroom=tx.add(m.ClassRoom,class_name='APPC',period='1')
        tx.add(m.GameSession,class_id=classroom.class_id,class_name_snapshot='APPC',
               period_snapshot='1',truth_bank_id=truth,dare_bank_id=dare,
               truth_seconds=60,dare_seconds=180,override_dare=0,truth_sectors=4,
               repeat_students=1,repeat_questions=1)

def change(monkeypatch):
    import database.question_banks as module
    changed=(replace(TRUTH[0],prompt='Corrected'),)+TRUTH[1:]
    monkeypatch.setattr(module,'TRUTH',changed)
    return changed

def test_used_bank_superseded(store,monkeypatch):
    truth,dare=store.seed_builtin()
    use(store,truth,dare)
    changed=change(monkeypatch)
    new,_=store.seed_builtin()
    assert new!=truth
    assert store.questions(truth)==TRUTH
    assert store.questions(new)==changed
    assert store.current_id('__builtin_truth__','Truth')==new
    with store.database.transaction() as tx:
        assert tx.require(tx.models.QuestionBank,new).bank_version==2

def test_revert_content_keeps_current_resolution(store,monkeypatch):
    import database.question_banks as module
    truth,dare=store.seed_builtin()
    use(store,truth,dare)
    change(monkeypatch)
    new,_=store.seed_builtin()
    monkeypatch.setattr(module,'TRUTH',TRUTH)
    reverted,_=store.seed_builtin()
    assert reverted==new
    assert store.questions(reverted)==TRUTH
    assert store.current_id('__builtin_truth__','TRUTH')==new

def test_unused_replacement_no_orphans(store,monkeypatch):
    truth,dare=store.seed_builtin()
    change(monkeypatch)
    assert store.seed_builtin()==(truth,dare)
    with store.database.transaction() as tx:
        assert len(tx.list(tx.models.Question))==11
        assert len(tx.list(tx.models.QuestionBankItem))==11

def test_replacement_rollback(store,monkeypatch):
    import database.question_banks as module
    truth,dare=store.seed_builtin()
    monkeypatch.setattr(module,'TRUTH',(replace(TRUTH[0],prompt=''),))
    with pytest.raises(ConstraintViolation):
        store.seed_builtin()
    assert store.questions(truth)==TRUTH
    assert store.current_id('__builtin_truth__','TRUTH')==truth

def test_used_bank_delete_protected(store):
    truth,dare=store.seed_builtin()
    use(store,truth,dare)
    with pytest.raises(ConstraintViolation):
        with store.database.transaction() as tx:
            tx.delete(tx.models.QuestionBank,truth)

def test_unknown_current(store):
    assert store.current_id('missing','DARE') is None
