"""Atomic session and participant snapshots; gameplay rounds follow in M6.4."""
from datetime import datetime, timezone

class SessionStore:
    def __init__(self,database,master_data):
        self.database=database
        self.master_data=master_data

    def start(self,name,period,state,repeat_questions):
        data=self.master_data
        with self.database.transaction() as tx:
            m=tx.models
            if tx.list(m.GameSession,filters={'status':'ACTIVE'}):
                raise RuntimeError('An unfinished persistent session exists; recovery is not yet available')
            classroom=tx.require(m.ClassRoom,data.class_id)
            if not classroom.active:
                raise ValueError('Inactive class')
            for key,mode in [(data.truth_id,'TRUTH'),(data.dare_id,'DARE')]:
                bank=tx.require(m.QuestionBank,key)
                if not bank.active or bank.mode!=mode:
                    raise ValueError('Invalid session bank')
            roster=tx.list(m.ClassEnrollment,filters={'class_id':data.class_id,'active':1},
                           order_by=(m.ClassEnrollment.student_id,))
            names=tuple(e.student.display_name for e in roster)
            ids=tuple(e.student_id for e in roster)
            if names!=data.randomizer.students or ids!=data.student_ids:
                raise ValueError('Roster changed; restart application')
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
            return key

    def end(self,session_id):
        with self.database.transaction() as tx:
            row=tx.require(tx.models.GameSession,session_id)
            if row.status!='ACTIVE':
                raise RuntimeError('Session is not active')
            tx.update(tx.models.GameSession,session_id,status='ENDED',
                      ended_at=datetime.now(timezone.utc).isoformat())
