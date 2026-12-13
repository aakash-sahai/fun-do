from dataclasses import replace
import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.question_banks import QuestionBankStore
from engine.demo_data import TRUTH, DARE

@pytest.fixture
def store(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'banks.db'))
    try:
        yield QuestionBankStore(Database(engine))
    finally:
        engine.dispose()

def test_round_trip(store):
    truth,dare=store.seed_builtin()
    assert store.questions(truth)==TRUTH
    assert store.questions(dare)==DARE

def test_idempotent(store):
    ids=store.seed_builtin()
    assert store.seed_builtin()==ids
    with store.database.transaction() as tx:
        assert len(tx.list(tx.models.QuestionBank))==2
        assert len(tx.list(tx.models.Question))==11

def test_mcq_options(store):
    _,dare=store.seed_builtin()
    with store.database.transaction() as tx:
        m=tx.models
        q=tx.list(m.Question,filters={'code':'D02'})[0]
        options=tx.list(m.QuestionOption,filters={'question_id':q.question_id},
                        order_by=(m.QuestionOption.position,))
        assert [o.option_label for o in options]==list('ABCD')
        assert [o.is_correct for o in options]==[0,0,1,0]

def test_changed_content_creates_version(store,monkeypatch):
    import database.question_banks as module
    truth,dare=store.seed_builtin()
    changed=(replace(TRUTH[0],prompt='Changed prompt'),)+TRUTH[1:]
    monkeypatch.setattr(module,'TRUTH',changed)
    new_truth,new_dare=store.seed_builtin()
    assert new_truth!=truth and new_dare==dare
    assert store.questions(truth)==TRUTH
    assert store.questions(new_truth)==changed
    with store.database.transaction() as tx:
        assert tx.require(tx.models.QuestionBank,new_truth).bank_version==2

def test_atomic_seed_failure(store,monkeypatch):
    import database.question_banks as module
    bad=replace(module.DEMO_DARE_BANK,questions=(replace(DARE[0],prompt_image='images/a.png'),))
    monkeypatch.setattr(module,'DEMO_DARE_BANK',bad)
    with pytest.raises(ValueError,match='external assets'):
        store.seed_builtin()
    with store.database.transaction() as tx:
        assert tx.list(tx.models.QuestionBank)==[]
        assert tx.list(tx.models.Question)==[]

def test_reopen(tmp_path):
    path=initialize_v2(tmp_path/'banks.db')
    engine=make_engine(path)
    try:
        ids=QuestionBankStore(Database(engine)).seed_builtin()
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        store=QuestionBankStore(Database(engine))
        assert store.seed_builtin()==ids
        assert store.questions(ids[1])==DARE
    finally:
        engine.dispose()
