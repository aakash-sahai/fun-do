from io import BytesIO
import zipfile
import pytest
from openpyxl import load_workbook
from engine.truth_bank_loader import write_template, load_truth_bank
from engine.question_bank_loader import BankImportError
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.question_banks import QuestionBankStore

def workbook():
    buf=BytesIO()
    write_template(buf,sample=True)
    buf.seek(0)
    return buf

@pytest.fixture
def store(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'truth.db'))
    try:
        yield QuestionBankStore(Database(engine))
    finally:
        engine.dispose()

def test_xlsx():
    loaded=load_truth_bank(workbook())
    assert len(loaded.bank.questions)==2
    assert loaded.bank.questions[0].topic=='College'

def test_roundtrip(store):
    original=load_truth_bank(workbook())
    key=store.import_truth(workbook())
    assert store.loaded_bank(key)==original
    assert store.import_truth(workbook())==key

def package():
    wb=load_workbook(workbook())
    wb['Questions']['D2']='images/p.png'
    raw=BytesIO()
    wb.save(raw)
    wb.close()
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        z.writestr('QuestionBank.xlsx',raw.getvalue())
        z.writestr('images/p.png',b'example image bytes')
    buf.seek(0)
    return buf

def test_zip_image(store):
    key=store.import_truth(package())
    loaded=store.loaded_bank(key)
    assert loaded.bank.questions[0].prompt_image=='images/p.png'
    assert loaded.assets['images/p.png']==b'example image bytes'
    with store.database.transaction() as tx:
        assert tx.list(tx.models.QuestionAsset)[0].audience=='PUBLIC'

def test_replace_unused(store):
    key=store.import_truth(workbook())
    assert store.import_truth(package())==key
    assert store.current_id('TRUTH_SENIORS','TRUTH')==key

def test_invalid_mode(store):
    wb=load_workbook(workbook())
    wb['Metadata']['B4']='DARE'
    buf=BytesIO()
    wb.save(buf)
    wb.close()
    buf.seek(0)
    with pytest.raises(BankImportError):
        store.import_truth(buf)
    with store.database.transaction() as tx:
        assert not tx.list(tx.models.QuestionBank)

def test_missing_image():
    wb=load_workbook(workbook())
    wb['Questions']['D2']='images/missing.png'
    buf=BytesIO()
    wb.save(buf)
    wb.close()
    buf.seek(0)
    with pytest.raises(BankImportError,match='Missing asset'):
        load_truth_bank(buf)
