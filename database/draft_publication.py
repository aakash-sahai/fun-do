"""Atomic publication of a reviewed, revision-bound draft."""
from dataclasses import dataclass, replace
from types import MappingProxyType
import json
from database.bank_drafts import _editable_draft
from database.draft_validation import validate_row
from database.management import management_transaction
from database.question_banks import QuestionBankStore, BankImportPreview, BankPublicationResult, StaleBankPreview
from engine.question_bank import TruthBank, TruthQuestion, QuestionBank, DareQuestion, minutes_from_seconds
from engine.question_bank_loader import LoadedBank

class StaleDraftBase(ValueError):
    """The latest published bank no longer matches the draft base."""

class InvalidDraft(ValueError):
    def __init__(self,validation):
        self.validation=validation
        super().__init__('Draft contains publication-blocking errors')

@dataclass(frozen=True)
class DraftPublicationPreview:
    draft_id: int
    revision: int
    publication: BankImportPreview

def _loaded(row):
    questions=[]
    for q in sorted(row.questions,key=lambda q:q.position):
        p=json.loads(q.payload_json)
        common=dict(code=p['question_id'].strip(),prompt=p['prompt'].strip(),
                    topic=p['topic'].strip(),prompt_image=p['prompt_image'] or None)
        if row.mode=='TRUTH':
            questions.append(TruthQuestion(mode='Truth',**common))
        else:
            options=tuple((p['option_'+k] or '').strip() for k in 'abcd')
            questions.append(DareQuestion(mode='Dare',**common,
                options=options if any(options) else (),question_type=p['question_type'],
                correct_answer=p['correct_answer'].strip(),worked_solution=p['worked_solution'].strip(),
                solution_image=p['solution_image'] or None,exemplar_file=p['exemplar_file'] or None,
                time_minutes=minutes_from_seconds(p['time_seconds'])))
    common=dict(bank_id=row.external_bank_id,bank_name=row.name.strip(),
                questions=tuple(questions),description=row.description.strip(),
                format_version=row.format_version)
    bank=(TruthBank(**common) if row.mode=='TRUTH' else
          QuestionBank(**common,subject=row.subject.strip(),
                       default_time_minutes=minutes_from_seconds(row.default_time_seconds)))
    return LoadedBank(bank,MappingProxyType({a.relative_path:bytes(a.content) for a in row.assets}))

def plan(database,tx,row):
    store=QuestionBankStore(database)
    catalog=tx.get(tx.models.BankCatalog,(row.external_bank_id,row.mode))
    latest=catalog.versions[-1] if catalog and catalog.versions else None
    if (latest.bank_id if latest else None)!=row.base_bank_id or (latest.source_hash if latest else None)!=row.base_source_hash:
        raise StaleDraftBase('Published base changed; reload or preserve draft before proceeding')
    validation=validate_row(row)
    if not validation.can_publish:
        raise InvalidDraft(validation)
    loaded=store._prepare_import(_loaded(row),row.mode)
    preview=store._plan_import(tx,loaded,row.mode)
    # Legacy import hashes distinguish numeric representations (e.g. 2 vs 2.0).
    # Compare normalized domain content as well, without rewriting old hashes.
    if latest is not None and preview.action!='REUSE':
        questions,assets=store._read(tx,latest)
        bank=loaded.bank
        if (questions==bank.questions and assets==dict(loaded.assets)
            and latest.name==bank.bank_name and latest.subject==bank.subject
            and (latest.description or '')==bank.description
            and latest.format_version==bank.format_version
            and latest.default_time_seconds==row.default_time_seconds):
            preview=replace(preview,action='REUSE',source_hash=latest.source_hash,
                            proposed_version=latest.bank_version)
    return DraftPublicationPreview(row.draft_id,row.revision,preview)

def publish(database,preview,*,confirmed=False):
    if confirmed is not True:
        raise ValueError('Explicit publication confirmation required')
    if not isinstance(preview,DraftPublicationPreview):
        raise ValueError('Valid draft publication preview required')
    store=QuestionBankStore(database)
    with management_transaction(database) as tx:
        row=_editable_draft(tx,preview.draft_id,preview.revision)
        current=plan(database,tx,row)
        if current!=preview:
            raise StaleBankPreview('Draft publication preview changed; preview again')
        p=current.publication
        bank=p.loaded.bank
        key=(p.current.bank_id if p.action=='REUSE' else
             store._seed(tx,bank.bank_id,bank.bank_name,p.mode,bank.subject,bank.questions,imported=p.loaded))
        catalog=store._catalog_record(tx,tx.require(tx.models.BankCatalog,(bank.bank_id,p.mode)))
        if (catalog.latest.bank_id!=key or catalog.latest.bank_version!=p.proposed_version
            or catalog.latest.source_hash!=p.source_hash or catalog.active!=p.active):
            raise ValueError('Publication result differs from confirmed preview')
        tx.delete(tx.models.BankDraft,row.draft_id)
        result=BankPublicationResult(p.action,catalog)
    return result
