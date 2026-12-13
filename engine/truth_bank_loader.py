"""Truth workbook/ZIP validation, using the existing archive safety limits."""
from io import BytesIO
from types import MappingProxyType
from openpyxl import load_workbook, Workbook
from engine.question_bank import TruthBank, TruthQuestion
from engine.question_bank_loader import _archive, _rows, _text, BankImportError, LoadedBank

FIELDS=('Bank ID','Bank Name','Mode','Description','Format Version')
HEADERS=('question_id','topic','prompt','prompt_image')

def load_truth_bank(source):
    try:
        # XLSX and outer packages are both ZIP containers.
        import zipfile
        with zipfile.ZipFile(source) as z:
            packaged='QuestionBank.xlsx' in z.namelist()
        if packaged:
            assets=_archive(source)
            raw=assets.pop('QuestionBank.xlsx')
            if any(not p.startswith('images/') for p in assets):
                raise ValueError('Truth packages support prompt images only')
            workbook=BytesIO(raw)
        else:
            assets={}
            workbook=source
        _archive(workbook,workbook=True)
        wb=load_workbook(workbook,read_only=False,data_only=False,keep_links=False)
        try:
            metadata={}
            for n,row in _rows(wb['Metadata'],('Field','Value')):
                if row is None or row[0] not in FIELDS or row[0] in metadata:
                    raise ValueError(f'Invalid metadata row {n}')
                metadata[row[0]]=row[1]
            if metadata.get('Mode')!='TRUTH':
                raise ValueError('Mode must be TRUTH')
            sheet=wb['Questions']
            headers=HEADERS[:3] if sheet.max_column==3 else HEADERS
            questions=[]
            for n,row in _rows(sheet,headers):
                if row is None:
                    raise ValueError(f'Invalid question row {n}')
                q=TruthQuestion(_text(row[0]),'Truth',_text(row[2]),topic=_text(row[1]),
                                prompt_image=_text(row[3],None) if len(row)==4 else None)
                if q.prompt_image and q.prompt_image not in assets:
                    raise ValueError(f'Missing asset: {q.prompt_image}')
                questions.append(q)
            bank=TruthBank(_text(metadata.get('Bank ID')),_text(metadata.get('Bank Name')),
                           tuple(questions),_text(metadata.get('Description')),
                           _text(metadata.get('Format Version')))
            return LoadedBank(bank,MappingProxyType(assets))
        finally:
            wb.close()
    except Exception as exc:
        raise BankImportError([f'Truth package: {exc}']) from exc

def write_template(destination, *, sample=False):
    wb=Workbook()
    meta=wb.active
    meta.title='Metadata'
    meta.append(('Field','Value'))
    for row in zip(FIELDS,('TRUTH_SENIORS','Senior Year Reflections','TRUTH','College and career','1.0')):
        meta.append(row)
    sheet=wb.create_sheet('Questions')
    sheet.append(HEADERS)
    if sample:
        sheet.append(('T01','College','What college option would you like to explore?'))
        sheet.append(('T02','Career','What career interests you and why?'))
    wb.save(destination)
    wb.close()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Generate Truth QB workbook')
    parser.add_argument('destination')
    parser.add_argument('--sample',action='store_true')
    args=parser.parse_args()
    write_template(args.destination,sample=args.sample)
