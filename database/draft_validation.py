"""Publication content validation, independent of management write locks."""
from dataclasses import dataclass
import json
from database.bank_drafts import (_record, _identity, _metadata_changes,
    _question_payload, _asset_path, _markdown_links)
from engine.question_bank import DareQuestion, TruthQuestion
from engine.question_bank_loader import MAX_FILE, MAX_TOTAL, MAX_ENTRIES, MAX_ROWS

@dataclass(frozen=True)
class DraftIssue:
    scope: str
    field: str
    message: str
    draft_question_id: int | None = None
    asset_path: str | None = None

@dataclass(frozen=True)
class DraftValidation:
    draft_id: int
    revision: int
    issues: tuple[DraftIssue,...]

    @property
    def can_publish(self):
        return not self.issues

def validate_row(row):
    issues=[]
    def bank(field,message):
        issues.append(DraftIssue('bank',field,message))
    def asset(path,message):
        issues.append(DraftIssue('asset','content',message,asset_path=path))
    try:
        _identity(row.external_bank_id,row.mode)
        _metadata_changes(row,{k:getattr(row,k) for k in
            ('name','subject','description','format_version','default_time_seconds')})
    except ValueError as exc:
        bank('metadata',str(exc))
    if not row.name.strip():
        bank('name','Bank name is required')
    if row.mode=='DARE' and not row.subject.strip():
        bank('subject','Subject is required')
    questions=sorted(row.questions,key=lambda q:q.position)
    if not questions:
        bank('questions','At least one question is required')
    if len(questions)>MAX_ROWS-1:
        bank('questions','Question count exceeds workbook row limit')
    if [q.position for q in questions]!=list(range(1,len(questions)+1)):
        bank('positions','Question positions must be contiguous')
    assets={a.relative_path:bytes(a.content) for a in row.assets}
    if len(assets)>MAX_ENTRIES-1 or sum(map(len,assets.values()))>MAX_TOTAL:
        bank('assets','Asset count or total size exceeds package limit')
    seen=set()
    for path,content in sorted(assets.items()):
        try:
            _asset_path(row.mode,path)
            if path.casefold() in seen:
                raise ValueError('Case-insensitive asset path collision')
            seen.add(path.casefold())
            if not content or len(content)>MAX_FILE:
                raise ValueError('Asset size outside permitted range')
            if path.startswith('exemplars/'):
                for target in sorted(_markdown_links(path,content)):
                    if target not in assets:
                        asset(path,f'Missing exemplar image: {target}')
        except ValueError as exc:
            asset(path,str(exc))
    codes=set()
    for q in questions:
        def error(field,message):
            issues.append(DraftIssue('question',field,message,q.draft_question_id))
        try:
            p=_question_payload(row.mode,{},json.loads(q.payload_json))
        except (ValueError,TypeError) as exc:
            error('payload',str(exc))
            continue
        code=p['question_id'].strip()
        prompt=p['prompt'].strip()
        if not code:
            error('question_id','Question code is required')
        elif code in codes:
            error('question_id','Duplicate question code')
        codes.add(code)
        if not prompt:
            error('prompt','Prompt is required')
        options=tuple((p['option_'+k] or '').strip() for k in 'abcd')
        answer=(p['correct_answer'] or '').strip()
        if row.mode=='DARE':
            if not answer:
                error('correct_answer','Correct answer is required')
            if p['question_type']=='MCQ':
                if answer and answer not in 'ABCD' or len(answer)>1:
                    error('correct_answer','MCQ answer must be A, B, C or D')
                if not all(options):
                    error('options','MCQ requires four nonempty options')
                elif len(set(options))!=4:
                    error('options','MCQ options must be distinct')
            elif any(options):
                error('options','FRQ cannot have options')
        for field in ('prompt_image','solution_image','exemplar_file'):
            path=p[field]
            if path and path not in assets:
                error(field,f'Missing asset: {path}')
        # Domain constructors enforce the same content contract as imports.
        # Timing has already been checked in exact integer seconds; do not
        # round-trip through fractional minutes during validation.
        if not any(i.draft_question_id==q.draft_question_id for i in issues):
            try:
                if row.mode=='TRUTH':
                    TruthQuestion(code,'Truth',prompt,topic=p['topic'],prompt_image=p['prompt_image'] or None)
                else:
                    DareQuestion(code,'Dare',prompt,options if any(options) else (),
                        question_type=p['question_type'],topic=p['topic'],correct_answer=answer,
                        worked_solution=p['worked_solution'],prompt_image=p['prompt_image'] or None,
                        solution_image=p['solution_image'] or None,exemplar_file=p['exemplar_file'] or None)
            except ValueError as exc:
                error('content',str(exc))
    return DraftValidation(row.draft_id,row.revision,tuple(issues))
