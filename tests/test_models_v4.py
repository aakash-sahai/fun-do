import pytest
from database.connection import make_engine
from database.initialize_v2 import initialize_v2
from database.initialize_v3 import initialize_v3
from database.initialize_v4 import initialize_v4
from database.repository import Database, ConstraintViolation

NEW_MODELS=('BankCatalog','SessionPreferences','BankItemOrder','BankDraft','DraftQuestion','DraftAsset')

@pytest.mark.parametrize('initializer,version',[(initialize_v2,2),(initialize_v3,3),(initialize_v4,4)])
def test_version_mapping(tmp_path,initializer,version):
    engine=make_engine(initializer(tmp_path/'game.db'))
    try:
        db=Database(engine)
        assert hasattr(db.models,'SessionRuntime')==(version>=3)
        assert all(hasattr(db.models,n)==(version==4) for n in NEW_MODELS)
        with db.transaction() as tx:
            assert tx.require(tx.models.AppSettings,1).truth_seconds==60
    finally:
        engine.dispose()

@pytest.fixture
def db(tmp_path):
    engine=make_engine(initialize_v4(tmp_path/'game.db'))
    try:
        yield Database(engine)
    finally:
        engine.dispose()

def test_catalog_preferences_and_order(db):
    with db.transaction() as tx:
        m=tx.models
        tx.add(m.ClassRoom,class_id=1,class_name='APPC',period='2')
        tx.add(m.BankCatalog,external_bank_id='math',mode='DARE')
        tx.add(m.BankCatalog,external_bank_id='school',mode='TRUTH')
        for bank_id,version in [(1,1),(2,2)]:
            tx.add(m.QuestionBank,bank_id=bank_id,name='Math',mode='DARE',external_bank_id='math',subject='Math',bank_version=version)
        for qid,pos in [(1,2),(2,1)]:
            tx.add(m.Question,question_id=qid,code=f'D{qid}',mode='DARE',question_type='FRQ',prompt='Question')
            tx.add(m.QuestionBankItem,bank_id=2,question_id=qid,mode='DARE')
            tx.add(m.BankItemOrder,bank_id=2,question_id=qid,position=pos)
        tx.update(m.SessionPreferences,1,class_id=1,truth_external_id='school',dare_external_id='math')
    with db.transaction() as tx:
        m=tx.models
        catalog=tx.require(m.BankCatalog,('math','DARE'))
        assert [b.bank_version for b in catalog.versions]==[1,2]
        bank=tx.require(m.QuestionBank,2)
        assert bank.catalog is catalog
        assert [o.item.question_id for o in bank.ordered_items]==[2,1]
        assert tx.require(m.QuestionBankItem,(2,1)).ordering.position==2
        prefs=tx.require(m.SessionPreferences,1)
        assert prefs.classroom.class_name=='APPC'
        assert prefs.dare_catalog is catalog
        assert prefs.truth_catalog.external_bank_id=='school'
        tx.update(m.BankCatalog,('math','DARE'),active=0)
        assert prefs.dare_catalog.active==0

def test_draft_crud_and_cascade(db):
    with db.transaction() as tx:
        m=tx.models
        tx.add(m.BankCatalog,external_bank_id='math',mode='DARE')
        tx.add(m.QuestionBank,bank_id=1,name='Math',mode='DARE',external_bank_id='math',subject='Math')
        tx.add(m.BankDraft,draft_id=1,external_bank_id='math',mode='DARE',base_bank_id=1)
        tx.add(m.DraftQuestion,draft_question_id=1,draft_id=1,position=2,payload_json='{}')
        tx.add(m.DraftQuestion,draft_question_id=2,draft_id=1,position=1,payload_json='{}')
        tx.add(m.DraftAsset,draft_id=1,relative_path='images/a.png',content=b'abc')
        tx.update(m.BankDraft,1,name='Edited',revision=1)
    with db.transaction() as tx:
        m=tx.models
        draft=tx.require(m.BankDraft,1)
        assert (draft.name,draft.revision,draft.base_bank.bank_id)==('Edited',1,1)
        assert [q.draft_question_id for q in draft.questions]==[2,1]
        assert draft.questions[0].draft is draft
        assert tx.require(m.DraftAsset,(1,'images/a.png')).content==b'abc'
        assert draft.assets[0].draft is draft
        tx.delete(m.BankDraft,1)
        assert not tx.list(m.DraftQuestion)
        assert not tx.list(m.DraftAsset)
        assert tx.require(m.QuestionBank,1).name=='Math'

def test_constraint_rollback(db):
    m=db.models
    with pytest.raises(ConstraintViolation):
        with db.transaction() as tx:
            tx.add(m.BankDraft,external_bank_id='math',mode='DARE')
            tx.add(m.BankDraft,external_bank_id='math',mode='DARE')
    with db.transaction() as tx:
        assert not tx.list(m.BankDraft)

def test_composite_key_update_refused(db):
    with db.transaction() as tx:
        m=tx.models
        tx.add(m.BankCatalog,external_bank_id='math',mode='DARE')
        with pytest.raises(ValueError,match='non-key'):
            tx.update(m.BankCatalog,('math','DARE'),mode='TRUTH')
