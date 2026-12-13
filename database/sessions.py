"""Atomic session and participant snapshots; gameplay rounds follow in M6.4."""
from engine.scoring import normalized_score
from datetime import datetime, timezone
from dataclasses import asdict
import json
from decimal import Decimal
from fractions import Fraction


def _snapshot_default(value):
    if isinstance(value, (Decimal,Fraction)):
        return str(value)
    raise TypeError(f'Unsupported question snapshot value: {type(value).__name__}')

OPEN_PHASES = ('SPINNING','RESPONDING','VOTING')

def _skip_values():
    return dict(phase='SKIPPED',timer_deadline_utc=None,paused_remaining_seconds=None,
                draft_up_count=0,draft_neutral_count=0,draft_down_count=0)

class SessionStore:
    def __init__(self,database,master_data):
        self.database=database
        self.master_data=master_data

    def start(self,name,period,state,repeat_questions,*,selected_data=None):
        data=self.master_data if selected_data is None else selected_data
        with self.database.transaction(immediate=hasattr(self.database.models,'BankCatalog')) as tx:
            m=tx.models
            if tx.list(m.GameSession,filters={'status':'ACTIVE'}):
                raise RuntimeError('An unfinished persistent session exists; recovery is not yet available')
            classroom=tx.require(m.ClassRoom,data.class_id)
            if not classroom.active:
                raise ValueError('Inactive class')
            for key,mode in [(data.truth_id,'TRUTH'),(data.dare_id,'DARE')]:
                bank=tx.require(m.QuestionBank,key)
                available=bank.catalog.active if hasattr(m,'BankCatalog') else bank.active
                if not available or bank.mode!=mode:
                    raise ValueError('Invalid session bank')
                if hasattr(m,'BankCatalog'):
                    if bank.bank_version!=bank.catalog.versions[-1].bank_version:
                        raise ValueError('Selected bank version changed; restart application')
                    if len(bank.items)!=len(bank.ordered_items) or [o.position for o in bank.ordered_items]!=list(range(1,len(bank.items)+1)):
                        raise ValueError('Invalid bank order')
            roster=tx.list(m.ClassEnrollment,filters={'class_id':data.class_id,'active':1},
                           order_by=(m.ClassEnrollment.student_id,))
            names=tuple(e.student.display_name for e in roster)
            ids=tuple(e.student_id for e in roster)
            if names!=data.randomizer.students or ids!=data.student_ids:
                raise ValueError('Roster changed; restart application')
            if selected_data is not None:
                from database.question_banks import QuestionBankStore
                store=QuestionBankStore(self.database)
                if not hasattr(m,'SessionPreferences'):
                    raise ValueError('Explicit selection requires schema v4')
                if len(names)<2 or len(set(names))!=len(names):
                    raise ValueError('Invalid classroom roster')
                for key,loaded in ((data.truth_id,data.truth),(data.dare_id,data.dare)):
                    if store._loaded_bank(tx,tx.require(m.QuestionBank,key))!=loaded:
                        raise ValueError('Selected bank content changed; select again')
                name,period=classroom.class_name,classroom.period
                tx.update(m.SessionPreferences,1,class_id=data.class_id,
                    truth_external_id=data.truth.bank.bank_id,
                    dare_external_id=data.dare.bank.bank_id,
                    updated_at=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f'))
            settings=tx.require(m.AppSettings,1)
            session=tx.add(m.GameSession,class_id=data.class_id,class_name_snapshot=name,
                period_snapshot=period,truth_bank_id=data.truth_id,dare_bank_id=data.dare_id,
                truth_seconds=state.truth_duration,dare_seconds=state.dare_duration,
                override_dare=int(state.override_dare_duration),truth_sectors=state.truth_sectors,
                repeat_students=settings.repeat_students,repeat_questions=int(repeat_questions))
            key=session.session_id
            for student_id,label in zip(ids,names):
                tx.add(m.SessionParticipant,session_id=key,class_id=data.class_id,
                       student_id=student_id,display_name_snapshot=label)
            return (key,name,period) if selected_data is not None else key

    def end(self,session_id):
        with self.database.transaction() as tx:
            row=tx.require(tx.models.GameSession,session_id)
            if row.status!='ACTIVE':
                raise RuntimeError('Session is not active')
            if any(r.phase in OPEN_PHASES for r in tx.list(tx.models.GameRound,filters={'session_id':session_id})):
                raise RuntimeError('Cannot end session with an unfinished round')
            tx.update(tx.models.GameSession,session_id,status='ENDED',
                      ended_at=datetime.now(timezone.utc).isoformat())

    def unfinished(self):
        with self.database.transaction() as tx:
            rows=tx.list(tx.models.GameSession,filters={'status':'ACTIVE'})
            if not rows:
                return None
            row=rows[0]
            return (row.session_id,row.class_name_snapshot,row.period_snapshot,row.started_at)

    def abandon(self,session_id):
        with self.database.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameSession,session_id)
            if row.status!='ACTIVE':
                raise RuntimeError('Session is no longer active')
            for round_row in tx.list(m.GameRound,filters={'session_id':session_id}):
                if round_row.phase in OPEN_PHASES:
                    tx.update(m.GameRound,round_row.round_id,**_skip_values())
            tx.update(m.GameSession,session_id,status='ABANDONED',
                      ended_at=datetime.now(timezone.utc).isoformat())

    def save_configuration(self,session_id,**changes):
        if not changes or not changes.keys() <= {'truth_sectors','truth_seconds','dare_seconds','override_dare'}:
            raise ValueError('Invalid session configuration')
        with self.database.transaction() as tx:
            m=tx.models
            session=tx.require(m.GameSession,session_id)
            if session.status!='ACTIVE':
                raise RuntimeError('Session is not active')
            if hasattr(m,'SessionRuntime'):
                tx.update(m.SessionRuntime,session_id,**changes,
                          updated_at=datetime.now(timezone.utc).isoformat())
            tx.update(m.AppSettings,1,**changes)

    def acknowledge_round(self,session_id,round_id,number):
        with self.database.transaction() as tx:
            m=tx.models
            if not hasattr(m,'SessionRuntime'):
                return
            session=tx.require(m.GameSession,session_id)
            row=tx.require(m.GameRound,round_id)
            runtime=tx.require(m.SessionRuntime,session_id)
            if (session.status!='ACTIVE' or row.session_id!=session_id
                    or row.round_number!=number or session.next_round_number!=number+1
                    or row.phase not in ('SCORED','SKIPPED','GHOST_COMPLETE','VOID')
                    or runtime.last_acknowledged_round!=number-1):
                raise RuntimeError('Invalid round acknowledgement')
            tx.update(m.SessionRuntime,session_id,last_acknowledged_round=number,
                      updated_at=datetime.now(timezone.utc).isoformat())

    def set_present(self,session_id,student_ids):
        ids=tuple(student_ids)
        if any(type(key) is not int for key in ids) or len(set(ids))!=len(ids):
            raise ValueError('Invalid attendance student IDs')
        present=set(ids)
        with self.database.transaction() as tx:
            m=tx.models
            session=tx.require(m.GameSession,session_id)
            if session.status!='ACTIVE':
                raise RuntimeError('Session is not active')
            rows=tx.list(m.SessionParticipant,filters={'session_id':session_id},
                         order_by=(m.SessionParticipant.student_id,))
            if not present <= {row.student_id for row in rows}:
                raise ValueError('Unknown session participant')
            for row in rows:
                value=int(row.student_id in present)
                if row.present!=value:
                    tx.update(m.SessionParticipant,(session_id,row.student_id),present=value)

    def create_round(self,session_id,state,selection,seconds,source):
        with self.database.transaction() as tx:
            m=tx.models
            session=tx.require(m.GameSession,session_id)
            if session.status!='ACTIVE' or session.next_round_number!=state.round_number:
                raise RuntimeError('Invalid session or round number')
            mode=selection.mode.upper()
            bank_id=session.truth_bank_id if mode=='TRUTH' else session.dare_bank_id
            items=tx.list(m.QuestionBankItem,filters={'bank_id':bank_id})
            matches=[i.question_id for i in items if i.question.code==selection.question.code]
            if len(matches)!=1:
                raise ValueError('Selected question not in session bank')
            rows=tx.list(m.SessionParticipant,filters={'session_id':session_id},
                         order_by=(m.SessionParticipant.student_id,))
            present=tuple(r.display_name_snapshot for r in rows if r.present)
            if present!=state.present:
                raise RuntimeError('Attendance changed')
            student_id=None if selection.is_ghost else next(
                r.student_id for r in rows if r.display_name_snapshot==selection.student)
            row=tx.add(m.GameRound,session_id=session_id,round_number=state.round_number,
                student_id=student_id,is_ghost=int(selection.is_ghost),mode=mode,
                bank_id=bank_id,question_id=matches[0],
                question_snapshot_json=json.dumps(asdict(selection.question),ensure_ascii=False,default=_snapshot_default),
                effective_seconds=seconds,timer_total_seconds=seconds,timer_source=source,
                student_index=selection.student_index,mode_index=selection.mode_index,
                question_slot=selection.question_slot,wheel_labels_json=json.dumps(state.wheel_labels),
                truth_sectors=state.truth_sectors,
                eligible_voters=0 if selection.is_ghost else max(1,len(present)-1))
            key=row.round_id
            tx.update(m.GameSession,session_id,next_round_number=state.round_number+1)
            return key

    def transition_round(self,round_id,phase,**values):
        with self.database.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameRound,round_id)
            session=tx.require(m.GameSession,row.session_id)
            allowed={'SPINNING':('SKIPPED',), 'RESPONDING':('SKIPPED','GHOST_COMPLETE' if row.is_ghost else 'VOTING'), 'VOTING':('SKIPPED',)}
            if session.status!='ACTIVE' or phase not in allowed.get(row.phase,()):
                raise RuntimeError('Invalid round termination or transition')
            values.update(timer_deadline_utc=None,paused_remaining_seconds=None)
            if phase in ('SKIPPED','GHOST_COMPLETE'):
                values.update(draft_up_count=0,draft_neutral_count=0,draft_down_count=0)
            tx.update(m.GameRound,round_id,phase=phase,**values)

    def save_timer(self,round_id,total,deadline,paused,*,revealed_at=None):
        with self.database.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameRound,round_id)
            session=tx.require(m.GameSession,row.session_id)
            expected='SPINNING' if revealed_at is not None else 'RESPONDING'
            if session.status!='ACTIVE' or row.phase!=expected:
                raise RuntimeError('Round is not in the expected timer phase')
            if (deadline is None)==(paused is None):
                raise ValueError('Exactly one timer representation is required')
            values=dict(timer_total_seconds=total,timer_deadline_utc=deadline,
                        paused_remaining_seconds=paused)
            if revealed_at is not None:
                values.update(phase='RESPONDING',revealed_at=revealed_at)
            tx.update(m.GameRound,round_id,**values)

    def save_draft(self,round_id,counts):
        counts=tuple(counts)
        if len(counts)!=3 or any(type(n) is not int or not 0<=n<=2**63-1 for n in counts):
            raise ValueError('Invalid draft vote counts')
        with self.database.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameRound,round_id)
            session=tx.require(m.GameSession,row.session_id)
            if session.status!='ACTIVE' or row.phase!='VOTING' or row.is_ghost:
                raise RuntimeError('Round is not open for voting')
            tx.update(m.GameRound,round_id,draft_up_count=counts[0],
                      draft_neutral_count=counts[1],draft_down_count=counts[2])

    def score_round(self,round_id,state,counts,delta):
        counts=tuple(counts)
        if len(counts)!=3 or type(delta) is not int:
            raise ValueError('Invalid vote registration')
        with self.database.transaction() as tx:
            m=tx.models
            row=tx.require(m.GameRound,round_id)
            session=tx.require(m.GameSession,row.session_id)
            if session.status!='ACTIVE' or row.phase!='VOTING' or row.is_ghost:
                raise RuntimeError('Round is not open for voting')
            participants=tx.list(m.SessionParticipant,filters={'session_id':row.session_id},
                                 order_by=(m.SessionParticipant.student_id,))
            present=tuple(p.display_name_snapshot for p in participants if p.present)
            selected=next((p for p in participants if p.student_id==row.student_id),None)
            if (selected is None or not selected.present or state.selection is None
                    or state.selection.student!=selected.display_name_snapshot
                    or state.selection.mode.upper()!=row.mode
                    or state.round_number!=row.round_number or state.present!=present):
                raise RuntimeError('Voting state or attendance changed')
            eligible=max(1,len(present)-1)
            teacher=len(present)==1
            if state.eligible_voters!=eligible or state.teacher_evaluation!=teacher:
                raise RuntimeError('Voting eligibility changed')
            expected=normalized_score(row.mode.title(),*counts,eligible)
            if delta!=expected:
                raise ValueError('Invalid normalized score')
            tx.add(m.RoundVote,round_id=round_id,
                evaluation_source='TEACHER' if state.teacher_evaluation else 'CLASS',
                eligible_voters=state.eligible_voters,up_count=counts[0],
                neutral_count=counts[1],down_count=counts[2],score_delta=delta)

            return self._leaderboard(tx,session.session_id)

    def _leaderboard(self,tx,session_id):
        m=tx.models
        rows=tx.list(m.LeaderboardEntry,filters={'session_id':session_id},
                     order_by=(m.LeaderboardEntry.student_id,))
        scores=tuple((r.display_name,r.total_score) for r in rows)
        if tuple(name for name,_ in scores)!=self.master_data.randomizer.students:
            raise RuntimeError('Leaderboard roster mismatch')
        return scores

    def leaderboard(self,session_id):
        with self.database.transaction() as tx:
            tx.require(tx.models.GameSession,session_id)
            return self._leaderboard(tx,session_id)
