from contextlib import closing
from pathlib import Path
import sqlite3
import pytest
from database.connection import make_engine
from database.repository import Database, ConstraintViolation, RecordNotFound

@pytest.fixture
def database(tmp_path):
    path=tmp_path/'v2.db'
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(Path('database/schema_v2.sql').read_text())
    engine=make_engine(path)
    try:
        yield Database(engine)
    finally:
        engine.dispose()

def test_commit_and_crud(database):
    m=database.models
    with database.transaction() as tx:
        row=tx.add(m.Student,display_name='A')
        key=row.student_id
    with database.transaction() as tx:
        assert tx.require(m.Student,key).display_name=='A'
        tx.update(m.Student,key,display_name='B')
        assert tx.list(m.Student,filters={'display_name':'B'})[0].student_id==key
    with database.transaction() as tx:
        tx.delete(m.Student,key)
    with database.transaction() as tx:
        assert tx.get(m.Student,key) is None
        with pytest.raises(RecordNotFound):
            tx.require(m.Student,key)

def test_rollback_on_application_error(database):
    m=database.models
    with pytest.raises(ValueError):
        with database.transaction() as tx:
            tx.add(m.Student,display_name='A')
            raise ValueError('cancel')
    with database.transaction() as tx:
        assert tx.list(m.Student)==[]

def test_rollback_on_constraint(database):
    m=database.models
    with pytest.raises(ConstraintViolation):
        with database.transaction() as tx:
            tx.add(m.ClassRoom,class_id=1,class_name='APPC',period='2')
            tx.add(m.ClassEnrollment,class_id=1,student_id=999)
    with database.transaction() as tx:
        assert tx.list(m.ClassRoom)==[]

def test_composite_identity(database):
    m=database.models
    with database.transaction() as tx:
        tx.add(m.ClassRoom,class_id=1,class_name='APPC',period='2')
        tx.add(m.Student,student_id=1,display_name='A')
        tx.add(m.ClassEnrollment,class_id=1,student_id=1)
        assert tx.require(m.ClassEnrollment,(1,1)).active==1

def test_readonly_and_key_guard(database):
    m=database.models
    with database.transaction() as tx:
        tx.add(m.Student,student_id=1,display_name='A')
        with pytest.raises(ValueError):
            tx.update(m.Student,1,student_id=2)
        with pytest.raises(ValueError):
            tx.add(m.LeaderboardEntry,session_id=1,student_id=1)

def test_trigger_refresh(database):
    m=database.models
    with database.transaction() as tx:
        tx.add(m.ClassRoom,class_id=1,class_name='APPC',period='2')
        tx.add(m.Student,student_id=1,display_name='A')
        tx.add(m.ClassEnrollment,class_id=1,student_id=1)
        for key,mode in [(1,'TRUTH'),(2,'DARE')]:
            tx.add(m.QuestionBank,bank_id=key,name=mode,mode=mode,external_bank_id=mode,subject='Math')
            tx.add(m.Question,question_id=key,code=mode,mode=mode,question_type='VERBAL' if key==1 else 'FRQ',prompt='Prompt')
            tx.add(m.QuestionBankItem,bank_id=key,question_id=key,mode=mode)
        tx.add(m.GameSession,session_id=1,class_id=1,class_name_snapshot='APPC',period_snapshot='2',truth_bank_id=1,dare_bank_id=2,truth_seconds=60,dare_seconds=180,override_dare=0,truth_sectors=4,repeat_students=1,repeat_questions=1)
        tx.add(m.SessionParticipant,session_id=1,class_id=1,student_id=1,display_name_snapshot='A')
        r=tx.add(m.GameRound,round_id=1,session_id=1,round_number=1,student_id=1,mode='TRUTH',bank_id=1,question_id=1,question_snapshot_json='{}',effective_seconds=60,student_index=0,mode_index=0,question_slot=0,wheel_labels_json='["A","Ghost"]',truth_sectors=4,timer_total_seconds=60,timer_source='TRUTH_GLOBAL',eligible_voters=1)
        tx.update(m.GameRound,1,phase='RESPONDING')
        tx.update(m.GameRound,1,phase='VOTING')
        entry=tx.require(m.LeaderboardEntry,(1,1))
        assert entry.total_score==0
        tx.add(m.RoundVote,round_id=1,evaluation_source='TEACHER',eligible_voters=1,up_count=1,neutral_count=0,down_count=0,score_delta=100)
        assert r.phase=='SCORED'
        assert entry.total_score==100
        assert len(r.attendance)==2
    with database.transaction() as tx:
        assert tx.require(m.LeaderboardEntry,(1,1)).total_score==100

def test_foreign_keys_each_connection(database):
    with database.engine.connect() as a, database.engine.connect() as b:
        assert a.exec_driver_sql('PRAGMA foreign_keys').scalar_one()==1
        assert b.exec_driver_sql('PRAGMA foreign_keys').scalar_one()==1
