"""Atomic, in-memory import of version 1.0 Dare packages."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from types import MappingProxyType
import posixpath
import re
import stat
import zipfile
from openpyxl import load_workbook
from engine.question_bank import DareQuestion, QuestionBank, asset_path, minutes_from_seconds

HEADERS = ('question_id','question_type','topic','prompt','option_a','option_b','option_c','option_d','correct_answer','worked_solution','prompt_image','solution_image','exemplar_file','time_minutes')
FIELDS = ('Bank ID','Bank Name','Subject','Description','Format Version','Default Time (minutes)')
MAX_TOTAL = 64 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_ENTRIES = 512
MAX_ROWS = 5000
IMAGE_EXT = {'.png','.jpg','.jpeg','.webp'}

class BankImportError(ValueError):
    def __init__(self, errors):
        self.errors = tuple(errors)
        super().__init__('\n'.join(self.errors))

@dataclass(frozen=True)
class LoadedBank:
    bank: QuestionBank
    assets: MappingProxyType

    def exemplar(self, question):
        return self.assets[question.exemplar_file].decode('utf-8') if question.exemplar_file else question.worked_solution


def _archive(source, *, workbook=False):
    result = {}
    with zipfile.ZipFile(source) as z:
        entries = z.infolist()
        if len(entries) > MAX_ENTRIES or sum(i.file_size for i in entries) > MAX_TOTAL:
            raise ValueError('Archive exceeds size or entry limit')
        seen = set()
        for i in entries:
            name = i.filename.rstrip('/')
            p = PurePosixPath(name)
            kind = stat.S_IFMT(i.external_attr >> 16)
            if (not name or p.is_absolute() or p.as_posix() != name or '..' in p.parts
                or any(c in name for c in '\\:\x00') or i.orig_filename != i.filename
                or kind not in (0, stat.S_IFREG, stat.S_IFDIR) or i.flag_bits & 1
                or name.casefold() in seen or i.file_size > MAX_FILE):
                raise ValueError(f'Unsafe archive entry: {i.filename}')
            seen.add(name.casefold())
            if i.is_dir():
                continue
            if not workbook and name != 'QuestionBank.xlsx':
                if p.parts[0] == 'images':
                    asset_path(name, 'images', IMAGE_EXT)
                else:
                    asset_path(name, 'exemplars', {'.md'})
            result[name] = z.read(i)
    return result


def _rows(sheet, headers):
    if sheet.max_row > MAX_ROWS or sheet.max_column > len(headers):
        raise ValueError(f'{sheet.title}: worksheet exceeds supported dimensions')
    rows = sheet.iter_rows(max_col=len(headers))
    if tuple(c.value for c in next(rows)) != headers:
        raise ValueError(f'{sheet.title}: incorrect column headers')
    for n, cells in enumerate(rows, 2):
        if any(c.data_type in ('f','e') for c in cells):
            yield n, None
        else:
            values = tuple(c.value for c in cells)
            if any(v is not None for v in values):
                yield n, values


def _text(v, default=''):
    if v is None: return default
    if isinstance(v, str): return v.strip()
    if type(v) in (int,float): return str(v)
    raise ValueError('Expected text or numeric literal')


def _duration_cell(value):
    # Explicit seconds literal preserves durations that Excel minutes cannot
    # represent exactly. Existing numeric-minute cells remain unchanged.
    if isinstance(value,str) and re.fullmatch(r'[1-9][0-9]{0,18}s',value):
        seconds=int(value[:-1])
        if seconds>2**63-1:
            raise ValueError('Duration exceeds supported seconds range')
        return minutes_from_seconds(seconds)
    return value


def _validate_assets(q, assets):
    for path in (q.prompt_image,q.solution_image,q.exemplar_file):
        if path and path not in assets:
            raise ValueError(f'Missing asset: {path}')
    if q.exemplar_file:
        md = assets[q.exemplar_file].decode('utf-8')
        # Format 1.0 supports simple inline Markdown image links only.
        links = re.findall(r'!\[[^\]\n]*\]\(([^)\n]+)\)', md)
        if md.count('![') != len(links) or re.search(r'<\s*img\b',md,re.I):
            raise ValueError('Unsupported exemplar image syntax')
        for link in links:
            path = posixpath.normpath(posixpath.join(posixpath.dirname(q.exemplar_file),link))
            asset_path(path,'images',IMAGE_EXT)
            if path not in assets:
                raise ValueError(f'Missing exemplar image: {link}')


def load_bank(source):
    """Return a validated bank and immutable asset bytes; never extract to disk."""
    try:
        files = _archive(source)
        raw = files.pop('QuestionBank.xlsx')
        _archive(BytesIO(raw), workbook=True)
        wb = load_workbook(BytesIO(raw), read_only=False, data_only=False, keep_links=False)
        try:
            errors, questions, metadata, ids = [], [], {}, set()
            for n, values in _rows(wb['Metadata'], ('Field','Value')):
                if values is None:
                    errors.append(f'Metadata row {n}: formulas/errors not permitted'); continue
                key,value = values
                if key not in FIELDS or key in metadata:
                    errors.append(f'Metadata row {n}: unknown or duplicate field {key}'); continue
                metadata[key] = value
            for n, values in _rows(wb['Questions'], HEADERS):
                try:
                    if values is None: raise ValueError('Formulas/errors not permitted')
                    d = dict(zip(HEADERS,values))
                    options = tuple(_text(d[k]) for k in HEADERS[4:8])
                    q = DareQuestion(_text(d['question_id']), 'Dare', _text(d['prompt']), options if any(options) else (), question_type=_text(d['question_type']), topic=_text(d['topic']), correct_answer=_text(d['correct_answer']), worked_solution=_text(d['worked_solution']), prompt_image=_text(d['prompt_image'],None), solution_image=_text(d['solution_image'],None), exemplar_file=_text(d['exemplar_file'],None), time_minutes=_duration_cell(d['time_minutes']))
                    if q.code in ids: raise ValueError('Duplicate question ID')
                    ids.add(q.code)
                    _validate_assets(q,files)
                    questions.append(q)
                except (ValueError, TypeError) as e:
                    errors.append(f'Questions row {n} ({values[0] if values else "?"}): {e}')
            try:
                bank = QuestionBank(_text(metadata.get('Bank ID')), _text(metadata.get('Bank Name')), _text(metadata.get('Subject')), tuple(questions), description=_text(metadata.get('Description')), format_version=_text(metadata.get('Format Version')), default_time_minutes=_duration_cell(metadata.get('Default Time (minutes)')))
            except ValueError as e:
                errors.append(f'Bank metadata/content: {e}')
            if errors: raise BankImportError(errors)
            return LoadedBank(bank,MappingProxyType(files))
        finally:
            wb.close()
    except BankImportError:
        raise
    except Exception as e:
        raise BankImportError([f'Package: {e}']) from e


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Validate a Dare question bank ZIP')
    parser.add_argument('package')
    args = parser.parse_args()
    try:
        loaded = load_bank(args.package)
    except BankImportError as e:
        parser.exit(1, f'Invalid question bank:\n{e}\n')
    print(f'Valid: {loaded.bank.bank_name} ({len(loaded.bank.questions)} questions)')

if __name__ == '__main__':
    main()
