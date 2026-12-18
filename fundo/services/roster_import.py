"""Read-only CSV/XLSX roster parsing; identity matching belongs to the preview service."""
import csv
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile
from openpyxl import load_workbook

HEADERS=('external_id','first_name','last_name','display_name')
MAX_BYTES=8*1024*1024
MAX_EXPANDED_BYTES=32*1024*1024
MAX_ROWS=5000
MAX_FIELD=200

class RosterImportError(ValueError):
    """Invalid roster input."""

@dataclass(frozen=True)
class RosterRow:
    row_number: int
    external_id: str | None
    first_name: str | None
    last_name: str | None
    display_name: str

def _parse_rows(rows):
    rows=iter(rows)
    header=next(rows,None)
    if header is None:
        raise RosterImportError('Missing header')
    header=tuple(v.strip() if isinstance(v,str) else v for v in header)
    if (any(not isinstance(v,str) or v not in HEADERS for v in header)
            or len(set(header))!=len(header) or 'display_name' not in header):
        raise RosterImportError('Invalid header: use unique roster columns including display_name')
    result=[]
    ids=set()
    for number,values in enumerate(rows,2):
        if number>MAX_ROWS+1:
            raise RosterImportError('Roster exceeds row limit')
        if all(v is None or isinstance(v,str) and not v.strip() for v in values):
            continue
        if len(values)!=len(header):
            raise RosterImportError(f'Row {number}: incorrect column count')
        fields=dict.fromkeys(HEADERS)
        for key,value in zip(header,values):
            if value is not None and not isinstance(value,str):
                raise RosterImportError(f'Row {number}: {key} must be text')
            value=value.strip() if value is not None else ''
            if len(value)>MAX_FIELD or any(ord(c)<32 or ord(c)==127 for c in value):
                raise RosterImportError(f'Row {number}: invalid {key}')
            fields[key]=value or None
        if not fields['display_name']:
            raise RosterImportError(f'Row {number}: display_name is required')
        external=fields['external_id']
        if external is not None:
            if external.startswith('__demo__:'):
                raise RosterImportError(f'Row {number}: reserved external_id')
            if external in ids:
                raise RosterImportError(f'Row {number}: duplicate external_id')
            ids.add(external)
        result.append(RosterRow(number,**fields))
    if not result:
        raise RosterImportError('Roster contains no student rows')
    return tuple(result)

def _xlsx(raw):
    with ZipFile(BytesIO(raw)) as archive:
        entries=archive.infolist()
        if len(entries)>512 or sum(e.file_size for e in entries)>MAX_EXPANDED_BYTES:
            raise RosterImportError('Workbook exceeds archive limits')
    wb=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    try:
        if 'Roster' not in wb.sheetnames:
            raise RosterImportError('Workbook must contain a Roster worksheet')
        sheet=wb['Roster']
        if (sheet.max_row or 0)>MAX_ROWS+1 or (sheet.max_column or 0)>len(HEADERS):
            raise RosterImportError('Worksheet exceeds roster dimensions')
        # Do not trust worksheet dimension metadata to omit actual cells.
        sheet.reset_dimensions()
        def rows():
            for number,cells in enumerate(sheet.iter_rows(),1):
                if number>MAX_ROWS+1 or len(cells)>len(HEADERS):
                    raise RosterImportError('Worksheet exceeds roster dimensions')
                if any(c.data_type in ('f','e') for c in cells):
                    raise RosterImportError(f'Row {number}: formulas and error cells are not allowed')
                values=[c.value for c in cells]
                if number==1:
                    width=len(values)
                yield tuple(values+[None]*max(0,width-len(values)))
        return _parse_rows(rows())
    finally:
        wb.close()

def parse_roster(source, *, filename=None):
    """Parse a path or uploaded bytes with an explicit filename; never write data."""
    try:
        if isinstance(source,(bytes,bytearray)):
            raw=bytes(source)
            if filename is None:
                raise RosterImportError('Filename required for uploaded bytes')
        else:
            path=Path(source)
            filename=filename or path.name
            with path.open('rb') as stream:
                raw=stream.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:
            raise RosterImportError('Roster exceeds file size limit')
        suffix=Path(filename).suffix.lower()
        if suffix=='.csv':
            return _parse_rows(csv.reader(StringIO(raw.decode('utf-8-sig'),newline=''),strict=True))
        if suffix=='.xlsx':
            return _xlsx(raw)
        raise RosterImportError('Supported formats are CSV and XLSX')
    except RosterImportError:
        raise
    except Exception as exc:
        raise RosterImportError(f'Invalid roster file: {exc}') from exc
