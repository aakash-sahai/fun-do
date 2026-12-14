import pytest
from test_bank_catalog import context
from database.roster import RosterStore
from database.student_merge import preview_merge,commit_merge
from database.roster_import import parse_roster
from database.roster_preview import preview_import

def test_merge_preserves_enrollment_and_import_identity(context):
    _,db,_=context
    store=RosterStore(db)
    a=store.create_class('A','1')
    b=store.create_class('B','2')
    target=store.create_student('Carly')
    source=store.create_student('Carly',external_id='123')
    store.enroll(a,target)
    store.enroll(b,source)
    plan=preview_merge(db,source,target)
    with pytest.raises(ValueError):
        commit_merge(db,plan)
    commit_merge(db,plan,confirmed=True)
    assert store.get_student(source).display_name=='Carly'
    assert store.get_student(target).external_id=='123'
    assert not store.get_enrollment(b,source).active
    assert store.roster(b)[0].student_id==target
    assert [s.student_id for s in store.search_students('Carly')]==[target]
    with pytest.raises(ValueError):
        store.reactivate_enrollment(b,source)
    with db.transaction() as tx:
        assert tx.require(tx.models.StudentMerge,source).target_id==target

def test_conflict_and_stale_preview(context):
    _,db,_=context
    store=RosterStore(db)
    a=store.create_student('Alex',external_id='1')
    b=store.create_student('Alex',external_id='2')
    with pytest.raises(ValueError):
        preview_merge(db,a,b)
    c=store.create_student('Alex')
    plan=preview_merge(db,c,a)
    store.edit_student(c,display_name='Changed')
    with pytest.raises(ValueError):
        commit_merge(db,plan,confirmed=True)
    assert len(store.search_students('Changed'))==1

def test_completed_game_history_unchanged(context):
    _,db,banks=context
    store=RosterStore(db)
    cid=store.create_class('History','1')
    source=store.create_student('Carly')
    target=store.create_student('Carly retained')
    store.enroll(cid,source)
    store.enroll(cid,target)
    truth,dare=banks.seed_builtin()
    with db.transaction() as tx:
        m=tx.models
        session=tx.add(m.GameSession,class_id=cid,class_name_snapshot='History',
            period_snapshot='1',truth_bank_id=truth,dare_bank_id=dare,
            truth_seconds=60,dare_seconds=180,override_dare=0,truth_sectors=8,
            repeat_students=1,repeat_questions=1)
        sid=session.session_id
        for student,label in ((source,'Carly'),(target,'Carly retained')):
            tx.add(m.SessionParticipant,session_id=sid,class_id=cid,student_id=student,
                   display_name_snapshot=label)
        q=tx.list(m.QuestionBankItem,filters={'bank_id':truth})[0]
        round_id=tx.add(m.GameRound,session_id=sid,round_number=1,student_id=source,
            mode='TRUTH',bank_id=truth,question_id=q.question_id,
            question_snapshot_json='{}',effective_seconds=60,timer_total_seconds=60,
            timer_source='TRUTH_GLOBAL',student_index=0,mode_index=0,question_slot=0,
            wheel_labels_json='["Carly","Carly retained"]',truth_sectors=8,eligible_voters=1).round_id
        tx.update(m.GameRound,round_id,phase='RESPONDING')
        tx.update(m.GameRound,round_id,phase='VOTING')
        tx.add(m.RoundVote,round_id=round_id,evaluation_source='CLASS',
               eligible_voters=1,up_count=1,neutral_count=0,down_count=0,score_delta=100)
        tx.update(m.GameSession,sid,next_round_number=2)
    plan=preview_merge(db,source,target)
    from database.management import ManagementLocked
    with pytest.raises(ManagementLocked):
        commit_merge(db,plan,confirmed=True)
    with db.transaction() as tx:
        tx.update(tx.models.GameSession,sid,status='ENDED',ended_at='2026-12-14T12:00:00Z')
    def history():
        with db.transaction() as tx:
            m=tx.models
            return {model.__name__:sorted(
                [tuple(getattr(row,col.name) for col in model.__table__.columns)
                 for row in tx.list(model)],key=repr)
                for model in (m.GameSession,m.SessionParticipant,m.GameRound,
                              m.RoundAttendance,m.RoundVote,m.LeaderboardEntry)}
    before=history()
    commit_merge(db,plan,confirmed=True)
    assert history()==before
    assert [s.student_id for s in store.roster(cid)]==[target]
    assert not store.get_enrollment(cid,source).active

def test_merge_reimport_and_chain(context):
    _,db,_=context
    store=RosterStore(db)
    cid=store.create_class('Import','1')
    a=store.create_student('Carly')
    b=store.create_student('Carly')
    c=store.create_student('Carly')
    store.enroll(cid,a)
    commit_merge(db,preview_merge(db,a,b),confirmed=True)
    commit_merge(db,preview_merge(db,b,c),confirmed=True)
    with pytest.raises(ValueError):
        preview_merge(db,c,a)
    rows=parse_roster(b'display_name\nCarly\n',filename='roster.csv')
    plan=preview_import(db,cid,rows)
    assert plan.can_commit
    assert plan.rows[0].action=='UNCHANGED'
    assert plan.rows[0].student.student_id==c


def test_merge_rolls_back_after_audit_insert(context,monkeypatch):
    from database.repository import UnitOfWork
    _,db,_=context
    store=RosterStore(db)
    a=store.create_class('Rollback A','1')
    b=store.create_class('Rollback B','2')
    source=store.create_student('Duplicate',external_id='rollback-id')
    target=store.create_student('Primary')
    store.enroll(a,source)
    store.enroll(b,source)
    store.enroll(b,target)
    plan=preview_merge(db,source,target)

    def snapshot():
        with db.transaction() as tx:
            m=tx.models
            return {model.__name__:sorted(
                [tuple(getattr(row,col.name) for col in model.__table__.columns)
                 for row in tx.list(model)],key=repr)
                for model in (m.Student,m.ClassEnrollment,m.StudentMerge)}

    before=snapshot()
    original=UnitOfWork.add
    def fail_after_audit(tx,model,**values):
        record=original(tx,model,**values)
        if model is tx.models.StudentMerge:
            assert tx.require(tx.models.Student,source).external_id is None
            assert tx.require(tx.models.Student,target).external_id=='rollback-id'
            assert not tx.require(tx.models.ClassEnrollment,(a,source)).active
            assert tx.require(tx.models.ClassEnrollment,(a,target)).active
            assert tx.require(tx.models.StudentMerge,source).target_id==target
            raise RuntimeError('Injected failure after audit insert')
        return record

    with monkeypatch.context() as patch:
        patch.setattr(UnitOfWork,'add',fail_after_audit)
        with pytest.raises(RuntimeError,match='Injected failure after audit insert'):
            commit_merge(db,plan,confirmed=True)
    assert snapshot()==before
    assert preview_merge(db,source,target)==plan
    commit_merge(db,plan,confirmed=True)
    assert store.get_student(target).external_id=='rollback-id'
    assert [s.student_id for s in store.roster(a)]==[target]
    assert [s.student_id for s in store.roster(b)]==[target]
