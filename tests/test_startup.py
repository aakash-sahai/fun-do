import pytest
from database.startup import load_startup
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.question_banks import QuestionBankStore
from engine.truth_bank_loader import write_template
from engine.demo_data import STUDENTS

@pytest.fixture
def db(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'startup.db'))
    try:
        yield Database(engine)
    finally:
        engine.dispose()

def test_default_startup(db):
    data=load_startup(db)
    assert data.randomizer.students==STUDENTS
    assert len(data.randomizer.banks['Truth'])==5
    assert len(data.randomizer.banks['Dare'])==6
    again=load_startup(db)
    assert (again.class_id,again.truth_id,again.dare_id)==(data.class_id,data.truth_id,data.dare_id)

def test_existing_truth(db,tmp_path):
    path=tmp_path/'truth.xlsx'
    write_template(path,sample=True)
    key=QuestionBankStore(db).import_truth(path)
    data=load_startup(db,truth_bank_id='TRUTH_SENIORS')
    assert data.truth_id==key
    assert len(data.randomizer.banks['Truth'])==2

def test_import_truth_at_startup(db,tmp_path):
    path=tmp_path/'truth.xlsx'
    write_template(path,sample=True)
    data=load_startup(db,truth_package=path)
    assert data.truth.bank.bank_id=='TRUTH_SENIORS'
    assert data.randomizer.banks['Truth']==data.truth.bank.questions

def test_dare_package(db):
    data=load_startup(db,dare_package='data/dare_qb/APPC_Sample_QB.zip')
    assert data.dare.assets
    again=load_startup(db,dare_bank_id=data.dare.bank.bank_id)
    assert again.dare_id==data.dare_id
    assert again.dare==data.dare

def test_missing_bank(db):
    with pytest.raises(ValueError,match='not found'):
        load_startup(db,truth_bank_id='missing')
