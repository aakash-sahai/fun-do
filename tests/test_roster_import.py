from io import BytesIO
import pytest
from openpyxl import Workbook
from database.roster_import import parse_roster, RosterRow, RosterImportError

def csv(text):
    return parse_roster(text.encode('utf-8'),filename='roster.csv')

def xlsx(rows, title='Roster'):
    wb=Workbook()
    wb.active.title=title
    for row in rows:
        wb.active.append(row)
    stream=BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()

def test_csv_normalization():
    assert csv('\ufeffexternal_id,first_name,last_name,display_name\r\n001, Alex ,Lee,"Alex, L."\r\n,,,\r\n,,,Sam')==(
        RosterRow(2,'001','Alex','Lee','Alex, L.'),RosterRow(4,None,None,None,'Sam'))

def test_xlsx_equivalent():
    raw=xlsx([['external_id','first_name','last_name','display_name'],['001','Alex','Lee','Alex L.'],[None,None,None,'Sam']])
    assert parse_roster(raw,filename='roster.XLSX')==csv('external_id,first_name,last_name,display_name\n001,Alex,Lee,Alex L.\n,,,Sam')

def test_optional_columns_and_order(tmp_path):
    path=tmp_path/'roster.csv'
    path.write_text('display_name,external_id\nSam,001\n',encoding='utf-8')
    assert parse_roster(path)==(RosterRow(2,'001',None,None,'Sam'),)

@pytest.mark.parametrize('text',[
    '', 'first_name\nAlex', 'display_name,display_name\nAlex,Sam',
    'display_name,unknown\nAlex,x', 'display_name,external_id\n,001',
    'display_name,external_id\nAlex,001\nSam,001',
    'display_name,external_id\nAlex,__demo__:1',
    'display_name,external_id\nAlex', 'display_name\n',
    'display_name\n"unclosed', 'display_name\n'+('x'*513)])
def test_invalid_csv(text):
    with pytest.raises(RosterImportError):
        csv(text)

@pytest.mark.parametrize('rows',[
    [['display_name','external_id'],['Alex',123]],
    [['display_name'],['=1+1']],
    [['display_name'],['#DIV/0!']],
    [['display_name','external_id'],['Alex','001'],['Sam','001']],
    [['display_name'],[None]]])
def test_invalid_xlsx(rows):
    with pytest.raises(RosterImportError):
        parse_roster(xlsx(rows),filename='roster.xlsx')

def test_wrong_sheet():
    with pytest.raises(RosterImportError,match='Roster worksheet'):
        parse_roster(xlsx([['display_name'],['Alex']],title='Other'),filename='roster.xlsx')

def test_invalid_format():
    with pytest.raises(RosterImportError):
        parse_roster(b'bad',filename='roster.xls')
    with pytest.raises(RosterImportError):
        parse_roster(b'bad',filename='roster.xlsx')
    with pytest.raises(RosterImportError):
        parse_roster(b'bad')

def test_limits(monkeypatch):
    import database.roster_import as module
    monkeypatch.setattr(module,'MAX_ROWS',1)
    with pytest.raises(RosterImportError,match='row limit'):
        csv('display_name\nAlex\nSam')
    monkeypatch.setattr(module,'MAX_BYTES',4)
    with pytest.raises(RosterImportError,match='size limit'):
        csv('display_name\nAlex')

def test_duplicate_names_deferred_to_preview():
    assert len(csv('display_name,external_id\nAlex,001\nAlex,002'))==2
