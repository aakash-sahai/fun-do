from io import BytesIO
import csv
import pytest
from openpyxl import load_workbook
from database.roster_import import HEADERS, parse_roster, RosterImportError
from database.roster_template import template_bytes, write_template, main, SAMPLE_ROWS

@pytest.mark.parametrize('format',['csv','xlsx'])
def test_sample_roundtrip(format):
    rows=parse_roster(template_bytes(format,sample=True),filename=f'roster.{format}')
    assert len(rows)==len(SAMPLE_ROWS)
    assert [(r.external_id,r.first_name,r.last_name,r.display_name) for r in rows]==[
        (external or None,first,last,display) for external,first,last,display in SAMPLE_ROWS]

def test_blank_csv():
    raw=template_bytes('csv')
    assert list(csv.reader(raw.decode('utf-8-sig').splitlines()))==[list(HEADERS)]
    with pytest.raises(RosterImportError,match='no student rows'):
        parse_roster(raw,filename='roster.csv')

def test_blank_xlsx():
    raw=template_bytes('xlsx')
    wb=load_workbook(BytesIO(raw))
    try:
        sheet=wb['Roster']
        assert tuple(c.value for c in sheet[1])==HEADERS
        assert all(c.value is None for row in sheet.iter_rows(min_row=2) for c in row)
        assert sheet['A2'].number_format=='@'
        assert sheet.column_dimensions['A'].number_format=='@'
        assert sheet.freeze_panes=='A2'
        assert 'Instructions' in wb.sheetnames
        sheet.append(('0007','Alex','Lee','Alex L.'))
        out=BytesIO()
        wb.save(out)
        assert parse_roster(out.getvalue(),filename='roster.xlsx')[0].external_id=='0007'
    finally:
        wb.close()

def test_blank_xlsx_rejected_until_filled():
    with pytest.raises(RosterImportError,match='no student rows'):
        parse_roster(template_bytes('xlsx'),filename='roster.xlsx')

@pytest.mark.parametrize('format',['csv','xlsx'])
def test_write_and_no_overwrite(tmp_path,format):
    path=tmp_path/f'roster.{format}'
    assert write_template(path,sample=True)==path
    original=path.read_bytes()
    with pytest.raises(FileExistsError):
        write_template(path)
    assert path.read_bytes()==original
    write_template(path,overwrite=True)
    with pytest.raises(RosterImportError,match='no student rows'):
        parse_roster(path)

def test_invalid_arguments(tmp_path):
    with pytest.raises(ValueError):
        template_bytes('xls')
    with pytest.raises(ValueError):
        template_bytes('csv',sample=1)
    with pytest.raises(ValueError):
        write_template(tmp_path/'roster.csv',overwrite=1)

def test_cli(tmp_path,capsys):
    path=tmp_path/'roster.XLSX'
    main([str(path),'--sample'])
    assert len(parse_roster(path))==3
    assert 'Created roster template' in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main([str(path)])
    assert exc.value.code==1
    main([str(path),'--overwrite'])
    with pytest.raises(RosterImportError,match='no student rows'):
        parse_roster(path)
