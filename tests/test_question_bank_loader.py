from io import BytesIO
from pathlib import Path
import zipfile
import pytest
from openpyxl import load_workbook
from engine.question_bank_loader import load_bank, BankImportError
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH
SAMPLE = Path(__file__).parent / 'fixtures/APPC_Sample_QB.zip'

def package(edit=None, remove=None, extra=None):
    with zipfile.ZipFile(SAMPLE) as z:
        files = {n:z.read(n) for n in z.namelist()}
    if edit:
        wb = load_workbook(BytesIO(files['QuestionBank.xlsx']))
        edit(wb)
        b = BytesIO(); wb.save(b); files['QuestionBank.xlsx'] = b.getvalue()
    if remove: del files[remove]
    if extra: files.update(extra)
    b = BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for n,v in files.items(): z.writestr(n,v)
    b.seek(0); return b

def test_sample():
    loaded = load_bank(SAMPLE)
    assert len(loaded.bank.questions)==6
    q = loaded.bank.questions[-1]
    assert 'Secant line' in loaded.exemplar(q)
    assert q.prompt_image in loaded.assets
    with pytest.raises(TypeError): loaded.assets['x'] = b'x'
    r = Randomizer(STUDENTS,TRUTH,loaded.bank.questions)
    assert r.select(0).question in loaded.bank.questions

@pytest.mark.parametrize('name',['../evil','/absolute','images/../bad.png','images\\bad.png','other.txt'])
def test_unsafe(name):
    with pytest.raises(BankImportError): load_bank(package(extra={name:b'x'}))

@pytest.mark.parametrize('name',['QuestionBank.xlsx','images/D06_prompt.png','exemplars/D06.md','images/D06_solution.png'])
def test_missing(name):
    with pytest.raises(BankImportError): load_bank(package(remove=name))

@pytest.mark.parametrize('cell,value',[('A3','D01'),('B2','bad'),('D2',None),('N2',-1),('D2','=1+1'),('I2',None)])
def test_invalid_row(cell,value):
    def edit(w): w['Questions'][cell]=value
    with pytest.raises(BankImportError,match='Questions row'): load_bank(package(edit))

def test_multiple_errors():
    def edit(w):
        w['Questions']['D2']=None; w['Questions']['D3']=None
    with pytest.raises(BankImportError) as e: load_bank(package(edit))
    assert 'row 2' in str(e.value) and 'row 3' in str(e.value)

def test_external_image():
    with pytest.raises(BankImportError): load_bank(package(extra={'exemplars/D06.md':b'![bad](https://example.com/a.png)'}))

def test_bad_zip():
    with pytest.raises(BankImportError): load_bank(BytesIO(b'bad'))
