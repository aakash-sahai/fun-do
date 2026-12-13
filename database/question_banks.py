"""Versioned persistence of asset-free built-in question banks."""
from dataclasses import asdict, dataclass
from database.management import management_transaction, require_management_unlocked
from decimal import Decimal
from datetime import datetime, timezone
import hashlib
import json
import re
import posixpath
from types import MappingProxyType
from engine.question_bank_loader import load_bank, LoadedBank, _validate_assets
from engine.question_bank import QuestionBank, TruthBank, TruthQuestion
from engine.truth_bank_loader import load_truth_bank
from engine.question_bank import Question, DareQuestion, duration_seconds, minutes_from_seconds
from fractions import Fraction
from engine.demo_data import TRUTH, DEMO_DARE_BANK

@dataclass(frozen=True)
class BankVersionRecord:
    bank_id: int
    external_bank_id: str
    mode: str
    bank_version: int
    name: str
    subject: str
    description: str | None
    format_version: str
    source_hash: str | None
    imported_at: str
    default_time_seconds: int | None
    question_count: int
    session_count: int

@dataclass(frozen=True)
class BankCatalogRecord:
    external_bank_id: str
    mode: str
    active: bool
    builtin: bool
    latest: BankVersionRecord
    version_count: int

@dataclass(frozen=True)
class BankImportPreview:
    loaded: LoadedBank
    mode: str
    source_hash: str
    action: str
    current: BankVersionRecord | None
    proposed_version: int
    active: bool

class StaleBankPreview(ValueError):
    """Publication state changed after preview."""

@dataclass(frozen=True)
class BankPublicationResult:
    action: str
    catalog: BankCatalogRecord

def _catalog_mode(mode):
    if not isinstance(mode,str) or mode.upper() not in ('TRUTH','DARE'):
        raise ValueError('Mode must be TRUTH or DARE')
    return mode.upper()

class QuestionBankStore:
    def __init__(self, database):
        self.database=database

    @staticmethod
    def _require_catalog(tx):
        if not hasattr(tx.models,'BankCatalog'):
            raise ValueError('Catalog inspection requires schema v4')

    @staticmethod
    def _version_record(tx,bank):
        m=tx.models
        count=len(tx.list(m.QuestionBankItem,filters={'bank_id':bank.bank_id}))
        references=len(tx.list(m.GameSession,filters={
            'truth_bank_id' if bank.mode=='TRUTH' else 'dare_bank_id':bank.bank_id}))
        return BankVersionRecord(bank.bank_id,bank.external_bank_id,bank.mode,
            bank.bank_version,bank.name,bank.subject,bank.description,bank.format_version,
            bank.source_hash,bank.imported_at,bank.default_time_seconds,count,references)

    def _catalog_record(self,tx,catalog):
        versions=catalog.versions
        if not versions:
            raise ValueError('Catalog has no published versions')
        return BankCatalogRecord(catalog.external_bank_id,catalog.mode,bool(catalog.active),
            catalog.external_bank_id.startswith('__builtin_'),
            self._version_record(tx,versions[-1]),len(versions))

    def list_catalog(self, *, mode=None, include_archived=False):
        if type(include_archived) is not bool:
            raise ValueError('include_archived must be boolean')
        filters={} if mode is None else {'mode':_catalog_mode(mode)}
        if not include_archived:
            filters['active']=1
        with self.database.transaction() as tx:
            self._require_catalog(tx)
            records=[self._catalog_record(tx,c) for c in tx.list(tx.models.BankCatalog,filters=filters)]
            return tuple(sorted(records,key=lambda c:(c.mode,c.latest.name.casefold(),c.external_bank_id)))

    def get_catalog(self,external_id,mode):
        with self.database.transaction() as tx:
            self._require_catalog(tx)
            return self._catalog_record(tx,tx.require(tx.models.BankCatalog,(external_id,_catalog_mode(mode))))

    def list_versions(self,external_id,mode):
        with self.database.transaction() as tx:
            self._require_catalog(tx)
            catalog=tx.require(tx.models.BankCatalog,(external_id,_catalog_mode(mode)))
            return tuple(self._version_record(tx,b) for b in reversed(catalog.versions))

    def get_version(self,bank_id):
        with self.database.transaction() as tx:
            self._require_catalog(tx)
            return self._version_record(tx,tx.require(tx.models.QuestionBank,bank_id))

    def archive_bank(self,external_id,mode):
        return self._set_catalog_active(external_id,mode,False)

    def restore_bank(self,external_id,mode):
        return self._set_catalog_active(external_id,mode,True)

    def _set_catalog_active(self,external_id,mode,active):
        identity=(external_id,_catalog_mode(mode))
        with management_transaction(self.database) as tx:
            self._require_catalog(tx)
            model=tx.models.BankCatalog
            catalog=tx.require(model,identity)
            if not active and catalog.external_bank_id.startswith('__builtin_'):
                raise ValueError('Built-in banks cannot be archived')
            if bool(catalog.active)!=active:
                catalog=tx.update(model,identity,active=int(active),
                    updated_at=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))
            return self._catalog_record(tx,catalog)

    def seed_builtin(self):
        """Both banks are seeded atomically; changed content gets a new version."""
        with self.database.transaction(immediate=hasattr(self.database.models,'BankCatalog')) as tx:
            truth=self._seed(tx,'__builtin_truth__','Built-in Truth','TRUTH','School life',TRUTH)
            dare=self._seed(tx,'__builtin_dare__',DEMO_DARE_BANK.bank_name,'DARE',
                            DEMO_DARE_BANK.subject,DEMO_DARE_BANK.questions)
            return truth,dare

    @staticmethod
    def _content_hash(name,mode,subject,questions,imported=None):
        def encode_minutes(value):
            if isinstance(value,(Decimal,Fraction)):
                seconds=duration_seconds(value)
                if seconds%60==0:
                    return seconds//60
                candidate=float(value)
                try:
                    if duration_seconds(candidate)==seconds:
                        return candidate
                except ValueError:
                    pass
                return {'exact_seconds':seconds}
            raise TypeError('Unsupported bank content value')
        payload=json.dumps([name,mode,subject,[asdict(q) for q in questions]],
                           sort_keys=True,ensure_ascii=False,default=encode_minutes)
        if imported is not None:
            payload=json.dumps([payload, imported.bank.description, imported.bank.format_version,
                duration_seconds(imported.bank.default_time_minutes),
                sorted((p,hashlib.sha256(b).hexdigest()) for p,b in imported.assets.items())])
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    def _publication_decision(self,tx,external_id,mode,digest):
        m=tx.models
        versions=tx.list(m.QuestionBank,filters={'external_bank_id':external_id,'mode':mode},
                         order_by=(m.QuestionBank.bank_version.desc(),))
        current=versions[0] if versions else None
        if current is None:
            return None,'CREATE'
        if current.source_hash==digest:
            return current,'REUSE'
        return current,'NEW_VERSION' if self._used(tx,current.bank_id) else 'REPLACE'

    def _seed(self,tx,external_id,name,mode,subject,questions, *, imported=None):
        m=tx.models
        digest=self._content_hash(name,mode,subject,questions,imported)
        current,action=self._publication_decision(tx,external_id,mode,digest)
        if action=='REUSE':
            return current.bank_id
        if hasattr(m,'BankCatalog'):
            require_management_unlocked(tx)
            if tx.get(m.BankCatalog,(external_id,mode)) is None:
                tx.add(m.BankCatalog,external_bank_id=external_id,mode=mode)
        metadata=dict(name=name,subject=subject,source_hash=digest,
                      description=imported.bank.description if imported else None,
                      default_time_seconds=duration_seconds(imported.bank.default_time_minutes) if imported else None)
        if action=='REPLACE':
            bank_id=current.bank_id
            self._clear(tx,bank_id)
            tx.update(m.QuestionBank,bank_id,**metadata)
        else:
            bank=tx.add(m.QuestionBank,external_bank_id=external_id,mode=mode,
                        bank_version=current.bank_version+1 if current else 1,**metadata)
            bank_id=bank.bank_id
        for position_in_bank,q in enumerate(questions,1):
            if q.mode.upper()!=mode:
                raise ValueError('Question mode mismatch')
            values=dict(code=q.code,mode=mode,prompt=q.prompt,question_type='VERBAL')
            if isinstance(q,DareQuestion):
                if imported is None and any((q.prompt_image,q.solution_image,q.exemplar_file)):
                    raise ValueError('Built-in seeding does not support external assets')
                values.update(question_type=q.question_type,topic=q.topic,
                              correct_answer=q.correct_answer,worked_solution=q.worked_solution,
                              time_seconds=duration_seconds(q.time_minutes))
            if isinstance(q,TruthQuestion):
                values['topic']=q.topic
            row=tx.add(m.Question,**values)
            question_id=row.question_id
            for index,option in enumerate(q.options,1):
                label=chr(64+index)
                tx.add(m.QuestionOption,question_id=question_id,option_label=label,
                       option_text=option,position=index,
                       is_correct=int(label==getattr(q,'correct_answer',None)))
            tx.add(m.QuestionBankItem,bank_id=bank_id,question_id=question_id,mode=mode)
            if hasattr(m,'BankItemOrder'):
                tx.add(m.BankItemOrder,bank_id=bank_id,question_id=question_id,position=position_in_bank)
            if imported is not None:
                for position,(path,role) in enumerate(self._asset_roles(q,imported.assets),1):
                    tx.add(m.QuestionAsset,question_id=question_id,relative_path=path,
                           content=imported.assets[path],asset_role=role,position=position,
                           audience='PUBLIC' if role=='PROMPT_IMAGE' else 'ADMIN')
        return bank_id

    @staticmethod
    def _used(tx,bank_id):
        m=tx.models
        return bool(tx.list(m.GameSession,filters={'truth_bank_id':bank_id})
                    or tx.list(m.GameSession,filters={'dare_bank_id':bank_id}))

    @staticmethod
    def _clear(tx,bank_id):
        m=tx.models
        ids=[item.question_id for item in tx.list(m.QuestionBankItem,filters={'bank_id':bank_id})]
        for qid in ids:
            tx.delete(m.QuestionBankItem,(bank_id,qid))
            if tx.list(m.QuestionBankItem,filters={'question_id':qid}):
                continue
            for asset in tx.list(m.QuestionAsset,filters={'question_id':qid}):
                tx.delete(m.QuestionAsset,asset.asset_id)
            for option in tx.list(m.QuestionOption,filters={'question_id':qid}):
                tx.delete(m.QuestionOption,(qid,option.option_label))
            tx.delete(m.Question,qid)

    def current_id(self,external_id,mode):
        """Resolve the latest version, without mutating historical records."""
        with self.database.transaction() as tx:
            m=tx.models
            versions=tx.list(m.QuestionBank,filters={'external_bank_id':external_id,'mode':mode.upper()},
                             order_by=(m.QuestionBank.bank_version.desc(),))
            if hasattr(m,'BankCatalog'):
                catalog=tx.get(m.BankCatalog,(external_id,mode.upper()))
                return versions[0].bank_id if versions and catalog and catalog.active else None
            if not versions or not versions[0].active:
                return None
            return versions[0].bank_id

    @staticmethod
    def _asset_roles(q,assets):
        if isinstance(q,TruthQuestion):
            return ((q.prompt_image,'PROMPT_IMAGE'),) if q.prompt_image else ()
        roles=[]
        for path,role in ((q.prompt_image,'PROMPT_IMAGE'),(q.solution_image,'SOLUTION_IMAGE'),
                          (q.exemplar_file,'EXEMPLAR')):
            if path:
                roles.append((path,role))
        if q.exemplar_file:
            for link in re.findall(r'!\[[^\]\n]*\]\(([^)\n]+)\)',assets[q.exemplar_file].decode('utf-8')):
                path=posixpath.normpath(posixpath.join(posixpath.dirname(q.exemplar_file),link))
                roles.append((path,'EXEMPLAR_IMAGE'))
        return tuple(dict.fromkeys(roles))

    def import_package(self,source):
        return self._import_loaded(load_bank(source),'DARE')

    def import_truth(self,source):
        return self._import_loaded(load_truth_bank(source),'TRUTH')

    def _prepare_import(self,loaded,mode):
        bank=loaded.bank
        if bank.bank_id.startswith('__builtin_'):
            raise ValueError('Reserved built-in bank identifier')
        # Persist only referenced assets; unused ZIP entries are not bank content.
        paths={p for q in bank.questions for p,_ in self._asset_roles(q,loaded.assets)}
        loaded=LoadedBank(bank,MappingProxyType({p:loaded.assets[p] for p in paths}))
        if any(q.mode.upper()!=mode for q in bank.questions):
            raise ValueError('Question mode mismatch')
        return loaded

    def preview_import(self,source,mode):
        mode=_catalog_mode(mode)
        loaded=self._prepare_import(load_truth_bank(source) if mode=='TRUTH' else load_bank(source),mode)
        with self.database.transaction() as tx:
            return self._plan_import(tx,loaded,mode)

    def _plan_import(self,tx,loaded,mode):
        self._require_catalog(tx)
        bank=loaded.bank
        digest=self._content_hash(bank.bank_name,mode,bank.subject,bank.questions,loaded)
        current,action=self._publication_decision(tx,bank.bank_id,mode,digest)
        catalog=tx.get(tx.models.BankCatalog,(bank.bank_id,mode))
        version=current.bank_version if current else 1
        if action=='NEW_VERSION':
            version+=1
        return BankImportPreview(loaded,mode,digest,action,
            self._version_record(tx,current) if current else None,
            version,bool(catalog.active) if catalog else True)

    def commit_import(self,preview,*,confirmed=False):
        """Publish reviewed content atomically, without reopening the package."""
        if confirmed is not True:
            raise ValueError('Explicit import confirmation required')
        if not isinstance(preview,BankImportPreview):
            raise ValueError('Valid bank import preview required')
        mode=_catalog_mode(preview.mode)
        loaded=self._prepare_import(preview.loaded,mode)
        bank=loaded.bank
        with management_transaction(self.database) as tx:
            current=self._plan_import(tx,loaded,mode)
            if current!=preview:
                raise StaleBankPreview('Bank import preview changed; preview again')
            key=self._seed(tx,bank.bank_id,bank.bank_name,mode,bank.subject,
                           bank.questions,imported=loaded)
            catalog=self._catalog_record(tx,tx.require(tx.models.BankCatalog,(bank.bank_id,mode)))
            if (catalog.latest.bank_id!=key or catalog.latest.bank_version!=current.proposed_version
                    or catalog.latest.source_hash!=current.source_hash or catalog.active!=current.active):
                raise ValueError('Publication result differs from confirmed preview')
            result=BankPublicationResult(current.action,catalog)
        return result

    def _import_loaded(self,loaded,mode):
        loaded=self._prepare_import(loaded,mode)
        bank=loaded.bank
        with management_transaction(self.database) as tx:
            return self._seed(tx,bank.bank_id,bank.bank_name,mode,bank.subject,
                              bank.questions,imported=loaded)

    def _read(self,tx,bank):
        m=tx.models
        result=[]
        assets={}
        if hasattr(m,'BankItemOrder'):
            items=[o.item for o in bank.ordered_items]
            if len(items)!=len(bank.items) or [o.position for o in bank.ordered_items]!=list(range(1,len(items)+1)):
                raise ValueError('Invalid bank order')
        else:
            if not bank.active:
                return (),assets
            items=tx.list(m.QuestionBankItem,filters={'bank_id':bank.bank_id},
                          order_by=(m.QuestionBankItem.question_id,))
        for item in items:
            q=tx.require(m.Question,item.question_id)
            if not q.active:
                continue
            roles={}
            for asset in tx.list(m.QuestionAsset,filters={'question_id':q.question_id},
                                 order_by=(m.QuestionAsset.position,)):
                path=asset.relative_path
                if path in assets and assets[path]!=asset.content:
                    raise ValueError('Conflicting asset content')
                assets[path]=asset.content
                if asset.asset_role!='EXEMPLAR_IMAGE':
                    if asset.asset_role in roles:
                        raise ValueError('Multiple assets for single role')
                    roles[asset.asset_role]=path
            options=tuple(o.option_text for o in tx.list(m.QuestionOption,
                          filters={'question_id':q.question_id},order_by=(m.QuestionOption.position,)))
            if bank.mode=='TRUTH':
                if bank.external_bank_id=='__builtin_truth__':
                    result.append(Question(q.code,'Truth',q.prompt,options))
                else:
                    result.append(TruthQuestion(q.code,'Truth',q.prompt,options,topic=q.topic or '',prompt_image=roles.get('PROMPT_IMAGE')))
            else:
                question=DareQuestion(q.code,'Dare',q.prompt,options,
                    question_type=q.question_type,topic=q.topic or '',
                    correct_answer=q.correct_answer,worked_solution=q.worked_solution or '',
                    prompt_image=roles.get('PROMPT_IMAGE'),solution_image=roles.get('SOLUTION_IMAGE'),
                    exemplar_file=roles.get('EXEMPLAR'),
                    time_minutes=minutes_from_seconds(q.time_seconds))
                _validate_assets(question,assets)
                result.append(question)
        return tuple(result),assets

    def questions(self,bank_id):
        with self.database.transaction() as tx:
            return self._read(tx,tx.require(tx.models.QuestionBank,bank_id))[0]

    def export_bank(self,bank_id):
        """Return an import-compatible package for a selected published version."""
        from engine.bank_export import export_loaded
        return export_loaded(self.loaded_bank(bank_id))

    def loaded_bank(self,bank_id):
        with self.database.transaction() as tx:
            return self._loaded_bank(tx,tx.require(tx.models.QuestionBank,bank_id))

    def _loaded_bank(self,tx,bank):
        questions,assets=self._read(tx,bank)
        if bank.mode=='TRUTH':
            questions=tuple(q if isinstance(q,TruthQuestion) else TruthQuestion(q.code,q.mode,q.prompt,q.options) for q in questions)
            return LoadedBank(TruthBank(bank.external_bank_id,bank.name,questions,
                description=bank.description or '',format_version=bank.format_version,subject=bank.subject),MappingProxyType(assets))
        domain=QuestionBank(bank.external_bank_id,bank.name,bank.subject,questions,
            description=bank.description or '',format_version=bank.format_version,
            default_time_minutes=minutes_from_seconds(bank.default_time_seconds))
        return LoadedBank(domain,MappingProxyType(assets))
