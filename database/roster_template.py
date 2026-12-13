"""Generate compatible blank or fictional sample roster templates."""
import argparse
import csv
from io import BytesIO, StringIO
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from database.roster_import import HEADERS

SAMPLE_ROWS=(
    ('001042','Alexander','Lee','Alex L.'),
    ('001056','Alexander','Martinez','Alex M.'),
    ('','Jordan','Rivera','Jordan R.'),
)

def template_bytes(format, *, sample=False):
    """Return template bytes for a CLI file or a future Panel download."""
    if type(sample) is not bool:
        raise ValueError('Sample must be boolean')
    if format=='csv':
        stream=StringIO(newline='')
        writer=csv.writer(stream)
        writer.writerow(HEADERS)
        if sample:
            writer.writerows(SAMPLE_ROWS)
        return stream.getvalue().encode('utf-8-sig')
    if format!='xlsx':
        raise ValueError('Supported formats are CSV and XLSX')
    wb=Workbook()
    try:
        sheet=wb.active
        sheet.title='Roster'
        sheet.append(HEADERS)
        if sample:
            for row in SAMPLE_ROWS:
                sheet.append(row)
        for cell in sheet[1]:
            cell.font=Font(bold=True,color='FFFFFF')
            cell.fill=PatternFill('solid',fgColor='25465B')
            cell.alignment=Alignment(vertical='center')
        sheet.row_dimensions[1].height=24
        for column,width in zip('ABCD',(20,24,24,30)):
            sheet.column_dimensions[column].width=width
            sheet.column_dimensions[column].number_format='@'
        # Format existing sample cells and a modest entry area explicitly.
        for row in sheet.iter_rows(min_row=2,max_row=101,max_col=4):
            for cell in row:
                cell.number_format='@'
        sheet.freeze_panes='A2'
        instructions=wb.create_sheet('Instructions')
        for row in (
            ('Roster import instructions',),
            ('Enter one student per row on the Roster worksheet.',),
            ('display_name is required; all other columns are optional.',),
            ('external_id must be text. Preserve leading zeros.',),
            ('Use unique display names within the target classroom.',),
            ('Do not use formulas or add unrecognized columns.',),
            ('Select the target classroom in the application.',),
            ('Remove fictional sample rows before entering real students.',),
            ('Import merges enrollments; omitted students are not removed.',),
        ):
            instructions.append(row)
        instructions['A1'].font=Font(bold=True,size=14)
        instructions.column_dimensions['A'].width=85
        stream=BytesIO()
        wb.save(stream)
        return stream.getvalue()
    finally:
        wb.close()

def write_template(destination, *, sample=False, overwrite=False):
    """Write a template; refuse to replace an existing file by default."""
    if type(overwrite) is not bool:
        raise ValueError('Overwrite must be boolean')
    path=Path(destination)
    raw=template_bytes(path.suffix.lower().lstrip('.'),sample=sample)
    with path.open('wb' if overwrite else 'xb') as stream:
        stream.write(raw)
    return path

def main(argv=None):
    parser=argparse.ArgumentParser(description='Generate a CSV or XLSX roster template')
    parser.add_argument('destination')
    parser.add_argument('--sample',action='store_true')
    parser.add_argument('--overwrite',action='store_true')
    args=parser.parse_args(argv)
    try:
        path=write_template(args.destination,sample=args.sample,overwrite=args.overwrite)
    except (OSError,ValueError) as exc:
        parser.exit(1,f'Error: {exc}\n')
    print(f'Created roster template: {path}')

if __name__=='__main__':
    main()
