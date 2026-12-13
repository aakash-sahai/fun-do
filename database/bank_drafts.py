"""Persistent working copies, independent of published question banks."""
from dataclasses import dataclass
import json
from types import MappingProxyType
from database.repository import RecordNotFound
from datetime import datetime, timezone
from database.management import management_transaction
from database.question_banks import QuestionBankStore, _catalog_mode

class StaleDraftRevision(ValueError):
    """The draft was modified after the caller read it."""

@dataclass(frozen=True)
class DraftRecord:
    draft_id: int
    external_bank_id: str
    mode: str
    base_bank_id: int | None
    base_source_hash: str | None
    name: str
    subject: str
    description: str
    format_version: str
    default_time_seconds: int | None
    revision: int
    created_at: str
    updated_at: str
    question_count: int
    asset_count: int

def _identity(external_id,mode):
    if not isinstance(external_id,str) or not external_id.strip():
        raise ValueError('Bank identifier required')
    external_id=external_id.strip()
    if external_id.startswith('__builtin_'):
        raise ValueError('Built-in banks are read-only')
    return external_id,_catalog_mode(mode)

def _require_schema(tx):
    if not hasattr(tx.models,'BankDraft'):
        raise ValueError('Drafts require schema v4')

def _record(row):
    return DraftRecord(row.draft_id,row.external_bank_id,row.mode,row.base_bank_id,
        row.base_source_hash,row.name,row.subject,row.description,row.format_version,
        row.default_time_seconds,row.revision,row.created_at,row.updated_at,
        len(row.questions),len(row.assets))

def _check_revision(row,expected_revision):
    if type(expected_revision) is not int or expected_revision<0:
        raise ValueError('Expected revision must be a nonnegative integer')
    if row.revision!=expected_revision:
        raise StaleDraftRevision('Draft revision changed; reload draft')

def _editable_draft(tx,draft_id,expected_revision):
    _require_schema(tx)
    row=tx.require(tx.models.BankDraft,draft_id)
    _check_revision(row,expected_revision)
    return row

def _advance_revision(tx,row,**values):
    return tx.update(tx.models.BankDraft,row.draft_id,**values,
        revision=row.revision+1,
        updated_at=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f'))

def _metadata_changes(row,changes):
    allowed={'name','subject','description','format_version','default_time_seconds'}
    if not changes or set(changes)-allowed:
        raise ValueError('Supply editable metadata fields only')
    for key,value in changes.items():
        if key=='default_time_seconds':
            if value is not None and (type(value) is not int or value<=0 or value>2**63-1):
                raise ValueError('Default time must be positive integer seconds or None')
            if row.mode=='TRUTH' and value is not None:
                raise ValueError('Truth drafts cannot specify default time')
        elif not isinstance(value,str) or '\x00' in value:
            raise ValueError(f'{key} must be text without NUL characters')
        elif key=='format_version' and value!='1.0':
            raise ValueError('Unsupported format version')
    return changes

@dataclass(frozen=True)
class DraftQuestionRecord:
    draft_question_id: int
    draft_id: int
    position: int
    payload: object

def _question_record(row):
    return DraftQuestionRecord(row.draft_question_id,row.draft_id,row.position,
        MappingProxyType(json.loads(row.payload_json)))

def _question_row(tx,draft_id,question_id):
    row=tx.require(tx.models.DraftQuestion,question_id)
    if row.draft_id!=draft_id:
        raise RecordNotFound('Question does not belong to draft')
    return row

def _question_payload(mode,changes,base=None):
    payload=dict(schema_version=1,question_id='',question_type='VERBAL' if mode=='TRUTH' else 'FRQ',
        topic='',prompt='',option_a=None,option_b=None,option_c=None,option_d=None,
        correct_answer=None,worked_solution='',prompt_image=None,solution_image=None,
        exemplar_file=None,time_seconds=None)
    if base is not None:
        if set(base)!=set(payload) or type(base['schema_version']) is not int or base['schema_version']!=1:
            raise ValueError('Unsupported question payload')
        payload.update(base)
    if set(changes)-set(payload) or 'schema_version' in changes:
        raise ValueError('Supply editable question fields only')
    payload.update(changes)
    for key,value in payload.items():
        if key=='schema_version':
            continue
        if key=='time_seconds':
            if value is not None and (type(value) is not int or not 0<value<=2**63-1):
                raise ValueError('Time must be positive integer seconds or None')
        elif value is None and key not in ('question_id','question_type','topic','prompt','worked_solution'):
            continue
        elif not isinstance(value,str) or '\x00' in value:
            raise ValueError(f'{key} must be text without NUL characters')
    if payload['question_type'] not in (('VERBAL',) if mode=='TRUTH' else ('MCQ','FRQ')):
        raise ValueError('Question type does not match bank mode')
    if mode=='TRUTH' and any(payload[k] not in (None,'') for k in
            ('option_a','option_b','option_c','option_d','correct_answer','worked_solution',
             'solution_image','exemplar_file','time_seconds')):
        raise ValueError('Truth question contains Dare-only fields')
    return payload

def _encode_question(payload):
    return json.dumps(payload,ensure_ascii=False,sort_keys=True)

class DraftStore:
    def __init__(self,database):
        self.database=database

    def get_draft(self,draft_id):
        with self.database.transaction() as tx:
            _require_schema(tx)
            return _record(tx.require(tx.models.BankDraft,draft_id))

    def list_drafts(self,*,mode=None):
        filters={} if mode is None else {'mode':_catalog_mode(mode)}
        with self.database.transaction() as tx:
            _require_schema(tx)
            rows=tx.list(tx.models.BankDraft,filters=filters)
            return tuple(sorted((_record(r) for r in rows),
                key=lambda r:(r.mode,r.external_bank_id)))

    def open_draft(self,external_id,mode):
        """Resume an existing draft, or create from the latest published bank."""
        external_id,mode=_identity(external_id,mode)
        with management_transaction(self.database) as tx:
            _require_schema(tx)
            m=tx.models
            rows=tx.list(m.BankDraft,filters={'external_bank_id':external_id,'mode':mode})
            if rows:
                return _record(rows[0])
            catalog=tx.get(m.BankCatalog,(external_id,mode))
            values=dict(external_bank_id=external_id,mode=mode)
            if catalog is None:
                return _record(tx.add(m.BankDraft,**values))
            if not catalog.versions:
                raise ValueError('Catalog has no published versions')
            bank=catalog.versions[-1]
            questions,assets=QuestionBankStore(self.database)._read(tx,bank)
            values.update(base_bank_id=bank.bank_id,base_source_hash=bank.source_hash,
                name=bank.name,subject=bank.subject,description=bank.description or '',
                format_version=bank.format_version,default_time_seconds=bank.default_time_seconds)
            draft=tx.add(m.BankDraft,**values)
            did=draft.draft_id
            for position,q in enumerate(questions,1):
                item=bank.ordered_items[position-1].item
                raw=tx.require(m.Question,item.question_id)
                if raw.code!=q.code:
                    raise ValueError('Cannot copy inactive or inconsistent bank membership')
                payload=dict(schema_version=1,question_id=q.code,
                    question_type=raw.question_type,topic=getattr(q,'topic',''),
                    prompt=q.prompt,correct_answer=getattr(q,'correct_answer',None),
                    worked_solution=getattr(q,'worked_solution',''),
                    prompt_image=getattr(q,'prompt_image',None),
                    solution_image=getattr(q,'solution_image',None),
                    exemplar_file=getattr(q,'exemplar_file',None),time_seconds=raw.time_seconds)
                for i,label in enumerate('abcd'):
                    payload['option_'+label]=q.options[i] if i<len(q.options) else None
                tx.add(m.DraftQuestion,draft_id=did,position=position,
                    payload_json=json.dumps(payload,ensure_ascii=False,sort_keys=True))
            if len(questions)!=len(bank.ordered_items):
                raise ValueError('Cannot copy inactive bank membership')
            for path,content in assets.items():
                tx.add(m.DraftAsset,draft_id=did,relative_path=path,content=content)
            return _record(tx.require(m.BankDraft,did))

    def update_metadata(self,draft_id,*,expected_revision,**changes):
        """Save a partial metadata update using the caller's last revision."""
        with management_transaction(self.database) as tx:
            row=_editable_draft(tx,draft_id,expected_revision)
            values=_metadata_changes(row,changes)
            return _record(_advance_revision(tx,row,**values))

    def list_questions(self,draft_id):
        with self.database.transaction() as tx:
            _require_schema(tx)
            row=tx.require(tx.models.BankDraft,draft_id)
            return tuple(_question_record(q) for q in sorted(row.questions,key=lambda q:q.position))

    def get_question(self,draft_id,question_id):
        with self.database.transaction() as tx:
            _require_schema(tx)
            return _question_record(_question_row(tx,draft_id,question_id))

    def add_question(self,draft_id,*,expected_revision,**fields):
        with management_transaction(self.database) as tx:
            draft=_editable_draft(tx,draft_id,expected_revision)
            payload=_question_payload(draft.mode,fields)
            return self._append_question(tx,draft,payload)

    @staticmethod
    def _append_question(tx,draft,payload):
        position=max((q.position for q in draft.questions),default=0)+1
        q=tx.add(tx.models.DraftQuestion,draft_id=draft.draft_id,position=position,
                 payload_json=_encode_question(payload))
        result=_question_record(q)
        return _record(_advance_revision(tx,draft)),result

    def update_question(self,draft_id,question_id,*,expected_revision,**fields):
        if not fields:
            raise ValueError('Supply question changes')
        with management_transaction(self.database) as tx:
            draft=_editable_draft(tx,draft_id,expected_revision)
            q=_question_row(tx,draft_id,question_id)
            payload=_question_payload(draft.mode,fields,json.loads(q.payload_json))
            q=tx.update(tx.models.DraftQuestion,question_id,payload_json=_encode_question(payload))
            result=_question_record(q)
            return _record(_advance_revision(tx,draft)),result

    def duplicate_question(self,draft_id,question_id,*,expected_revision,new_code=''):
        with management_transaction(self.database) as tx:
            draft=_editable_draft(tx,draft_id,expected_revision)
            q=_question_row(tx,draft_id,question_id)
            payload=_question_payload(draft.mode,{'question_id':new_code},json.loads(q.payload_json))
            return self._append_question(tx,draft,payload)

    def move_question(self,draft_id,question_id,*,expected_revision,direction):
        """Swap with the adjacent question; boundary moves are read-only no-ops."""
        if direction not in ('up','down'):
            raise ValueError('Direction must be up or down')
        with management_transaction(self.database) as tx:
            draft=_editable_draft(tx,draft_id,expected_revision)
            q=_question_row(tx,draft_id,question_id)
            ordered=sorted(draft.questions,key=lambda r:r.position)
            if [r.position for r in ordered]!=list(range(1,len(ordered)+1)):
                raise ValueError('Draft question positions must be contiguous')
            position=q.position
            target=position+(-1 if direction=='up' else 1)
            if not 1<=target<=len(ordered):
                return _record(draft),_question_record(q)
            neighbor_id=ordered[target-1].draft_question_id
            model=tx.models.DraftQuestion
            # SQLite checks UNIQUE immediately, so use a free positive slot.
            tx.update(model,question_id,position=len(ordered)+1)
            tx.update(model,neighbor_id,position=position)
            moved=tx.update(model,question_id,position=target)
            result=_question_record(moved)
            return _record(_advance_revision(tx,draft)),result

    def delete_question(self,draft_id,question_id,*,expected_revision,confirmed=False):
        if confirmed is not True:
            raise ValueError('Explicit question deletion confirmation required')
        with management_transaction(self.database) as tx:
            draft=_editable_draft(tx,draft_id,expected_revision)
            q=_question_row(tx,draft_id,question_id)
            position=q.position
            following=[(r.draft_question_id,r.position) for r in draft.questions if r.position>position]
            tx.delete(tx.models.DraftQuestion,question_id)
            for key,old_position in sorted(following,key=lambda item:item[1]):
                tx.update(tx.models.DraftQuestion,key,position=old_position-1)
            return _record(_advance_revision(tx,draft))

    def discard_draft(self,draft_id,*,expected_revision,confirmed=False):
        if confirmed is not True:
            raise ValueError('Explicit discard confirmation required')
        with management_transaction(self.database) as tx:
            _editable_draft(tx,draft_id,expected_revision)
            tx.delete(tx.models.BankDraft,draft_id)
