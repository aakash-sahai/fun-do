"""In-memory export of published Truth and Dare banks."""
from dataclasses import dataclass
from io import BytesIO
import zipfile
from openpyxl import Workbook
from engine.question_bank import TruthBank, duration_seconds
from engine.question_bank_loader import HEADERS, FIELDS, load_bank
from engine.truth_bank_loader import HEADERS as TRUTH_HEADERS, FIELDS as TRUTH_FIELDS, load_truth_bank

@dataclass(frozen=True)
class BankExport:
    filename: str
    content: bytes
    media_type: str

def _minutes(value):
    seconds=duration_seconds(value)
    if seconds is None:
        return None
    candidate=seconds/60
    # Excel serializes numeric values to approximately 16 significant digits.
    candidate=float(format(candidate,'.16g'))
    try:
        if duration_seconds(candidate)==seconds:
            return candidate
    except ValueError:
        pass
    return f'{seconds}s'

def _append(sheet,values):
    sheet.append(values)
    for cell,value in zip(sheet[sheet.max_row],values):
        if isinstance(value,str):
            if len(value)>32767:
                raise ValueError('Text exceeds Excel cell length limit')
            # Treat formulas and Excel error tokens as literal question text.
            cell.data_type='s'

def export_loaded(loaded):
    bank=loaded.bank
    truth=isinstance(bank,TruthBank)
    if bank.bank_id.startswith('__builtin_'):
        raise ValueError('Duplicate built-in banks before exporting')
    if truth and bank.subject!='School life':
        raise ValueError('Truth subject cannot be represented in the workbook format')
    wb=Workbook()
    try:
        meta=wb.active
        meta.title='Metadata'
        _append(meta,('Field','Value'))
        values=(bank.bank_id,bank.bank_name,'TRUTH',bank.description,bank.format_version) if truth else (
            bank.bank_id,bank.bank_name,bank.subject,bank.description,bank.format_version,_minutes(bank.default_time_minutes))
        for pair in zip(TRUTH_FIELDS if truth else FIELDS,values):
            _append(meta,pair)
        sheet=wb.create_sheet('Questions')
        _append(sheet,TRUTH_HEADERS if truth else HEADERS)
        for q in bank.questions:
            if truth:
                row=(q.code,q.topic,q.prompt,q.prompt_image)
            else:
                row=(q.code,q.question_type,q.topic,q.prompt,*(q.options or (None,)*4),
                     q.correct_answer,q.worked_solution,q.prompt_image,q.solution_image,q.exemplar_file,_minutes(q.time_minutes))
            _append(sheet,row)
        raw=BytesIO()
        wb.save(raw)
    finally:
        wb.close()
    if truth and not loaded.assets:
        content=raw.getvalue()
        extension='xlsx'
    else:
        output=BytesIO()
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('QuestionBank.xlsx',raw.getvalue())
            for path,data in sorted(loaded.assets.items()):
                z.writestr(path,data)
        content=output.getvalue()
        extension='zip'
    # Validate the actual serialized package, including workbook/archive limits.
    restored=(load_truth_bank if truth else load_bank)(BytesIO(content))
    if restored.bank!=bank or dict(restored.assets)!=dict(loaded.assets):
        # Decimal/float equality can differ for the same exact duration.
        from dataclasses import asdict
        def canonical(b):
            result=asdict(b)
            result['default_time_minutes']=duration_seconds(b.default_time_minutes)
            for item,q in zip(result['questions'],b.questions):
                if not truth:
                    item['time_minutes']=duration_seconds(q.time_minutes)
            return result
        if canonical(restored.bank)!=canonical(bank) or dict(restored.assets)!=dict(loaded.assets):
            raise ValueError('Export would alter published content')
    return BankExport('QuestionBank.'+extension,content,
        'application/zip' if extension=='zip' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
