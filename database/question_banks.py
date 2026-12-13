"""Versioned persistence of asset-free built-in question banks."""
from dataclasses import asdict
from decimal import Decimal
import hashlib
import json
from engine.question_bank import Question, DareQuestion, duration_seconds
from engine.demo_data import TRUTH, DEMO_DARE_BANK

class QuestionBankStore:
    def __init__(self, database):
        self.database=database

    def seed_builtin(self):
        """Both banks are seeded atomically; changed content gets a new version."""
        with self.database.transaction() as tx:
            truth=self._seed(tx,'__builtin_truth__','Built-in Truth','TRUTH','School life',TRUTH)
            dare=self._seed(tx,'__builtin_dare__',DEMO_DARE_BANK.bank_name,'DARE',
                            DEMO_DARE_BANK.subject,DEMO_DARE_BANK.questions)
            return truth,dare

    def _seed(self,tx,external_id,name,mode,subject,questions):
        m=tx.models
        payload=json.dumps([name,mode,subject,[asdict(q) for q in questions]],
                           sort_keys=True,ensure_ascii=False)
        digest=hashlib.sha256(payload.encode('utf-8')).hexdigest()
        versions=tx.list(m.QuestionBank,filters={'external_bank_id':external_id,'mode':mode},
                         order_by=(m.QuestionBank.bank_version.desc(),))
        for bank in versions:
            if bank.source_hash==digest:
                return bank.bank_id
        bank=tx.add(m.QuestionBank,external_bank_id=external_id,name=name,mode=mode,
                    subject=subject,source_hash=digest,
                    bank_version=versions[0].bank_version+1 if versions else 1)
        bank_id=bank.bank_id
        for q in questions:
            if q.mode.upper()!=mode:
                raise ValueError('Question mode mismatch')
            values=dict(code=q.code,mode=mode,prompt=q.prompt,question_type='VERBAL')
            if isinstance(q,DareQuestion):
                if any((q.prompt_image,q.solution_image,q.exemplar_file)):
                    raise ValueError('Built-in seeding does not support external assets')
                values.update(question_type=q.question_type,topic=q.topic,
                              correct_answer=q.correct_answer,worked_solution=q.worked_solution,
                              time_seconds=duration_seconds(q.time_minutes))
            row=tx.add(m.Question,**values)
            question_id=row.question_id
            for index,option in enumerate(q.options,1):
                label=chr(64+index)
                tx.add(m.QuestionOption,question_id=question_id,option_label=label,
                       option_text=option,position=index,
                       is_correct=int(label==getattr(q,'correct_answer',None)))
            tx.add(m.QuestionBankItem,bank_id=bank_id,question_id=question_id,mode=mode)
        return bank_id

    def questions(self,bank_id):
        with self.database.transaction() as tx:
            m=tx.models
            bank=tx.require(m.QuestionBank,bank_id)
            if not bank.active:
                return ()
            result=[]
            for item in tx.list(m.QuestionBankItem,filters={'bank_id':bank_id},
                                order_by=(m.QuestionBankItem.question_id,)):
                q=tx.require(m.Question,item.question_id)
                if not q.active:
                    continue
                if tx.list(m.QuestionAsset,filters={'question_id':q.question_id}):
                    raise ValueError('Asset-backed loading is not implemented yet')
                options=tuple(o.option_text for o in tx.list(m.QuestionOption,
                              filters={'question_id':q.question_id},order_by=(m.QuestionOption.position,)))
                if bank.mode=='TRUTH':
                    result.append(Question(q.code,'Truth',q.prompt,options))
                else:
                    result.append(DareQuestion(q.code,'Dare',q.prompt,options,
                        question_type=q.question_type,topic=q.topic or '',
                        correct_answer=q.correct_answer,worked_solution=q.worked_solution or '',
                        time_minutes=Decimal(q.time_seconds)/60 if q.time_seconds is not None else None))
            return tuple(result)
