from io import BytesIO
from pathlib import Path
import zipfile
import pytest
from database.initialize_v2 import initialize_v2
from database.connection import make_engine
from database.repository import Database
from database.question_banks import QuestionBankStore
from engine.question_bank_loader import load_bank, BankImportError

SAMPLE=Path('data/dare_qb/APPC_Sample_QB.zip')

@pytest.fixture
def store(tmp_path):
    engine=make_engine(initialize_v2(tmp_path/'banks.db'))
    try:
        yield QuestionBankStore(Database(engine))
    finally:
        engine.dispose()

def test_import_roundtrip(store):
    original=load_bank(SAMPLE)
    key=store.import_package(SAMPLE)
    restored=store.loaded_bank(key)
    assert restored.bank==original.bank
    for q in restored.bank.questions:
        assert restored.exemplar(q)==original.exemplar(q)
        for path in (q.prompt_image,q.solution_image,q.exemplar_file):
            if path:
                assert restored.assets[path]==original.assets[path]

def test_import_idempotent(store):
    key=store.import_package(SAMPLE)
    assert store.import_package(SAMPLE)==key

def test_asset_versioning(store):
    key=store.import_package(SAMPLE)
    original=store.loaded_bank(key)
    path=next(q.prompt_image for q in original.bank.questions if q.prompt_image)
    buffer=BytesIO()
    with zipfile.ZipFile(SAMPLE) as src, zipfile.ZipFile(buffer,'w') as dest:
        for name in src.namelist():
            data=src.read(name)
            dest.writestr(name,data+b'changed' if name==path else data)
    buffer.seek(0)
    new=store.import_package(buffer)
    assert new!=key
    assert store.loaded_bank(key).assets[path]==original.assets[path]
    assert store.loaded_bank(new).assets[path]==original.assets[path]+b'changed'

def test_invalid_package_no_writes(store):
    with pytest.raises(BankImportError):
        store.import_package(BytesIO(b'bad zip'))
    with store.database.transaction() as tx:
        assert tx.list(tx.models.QuestionBank)==[]

def test_asset_audiences(store):
    store.import_package(SAMPLE)
    with store.database.transaction() as tx:
        assets=tx.list(tx.models.QuestionAsset)
        assert assets
        assert all(a.audience==('PUBLIC' if a.asset_role=='PROMPT_IMAGE' else 'ADMIN') for a in assets)

def test_reopen_without_zip(tmp_path):
    path=initialize_v2(tmp_path/'banks.db')
    engine=make_engine(path)
    try:
        key=QuestionBankStore(Database(engine)).import_package(BytesIO(SAMPLE.read_bytes()))
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        restored=QuestionBankStore(Database(engine)).loaded_bank(key)
        assert len(restored.bank.questions)==6
        assert restored.assets
    finally:
        engine.dispose()
