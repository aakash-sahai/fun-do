"""Integration across initialization, ORM, repository and durable SQLite state."""
from contextlib import contextmanager, closing
import pytest
from database.initialize import initialize
from database.initialize_v2 import initialize_v2, MigrationRequired
from database.connection import make_engine, connect
from database.repository import Database, ConstraintViolation

@contextmanager
def opened(path):
    engine=make_engine(path)
    try:
        yield Database(engine)
    finally:
        engine.dispose()

def seed(db):
    m=db.models
    with db.transaction() as tx:
        tx.add(m.ClassRoom,class_id=1,class_name='APPC',period='2')
        tx.add(m.Student,student_id=1,display_name='A')
        tx.add(m.ClassEnrollment,class_id=1,student_id=1)
        for key,mode in [(1,'TRUTH'),(2,'DARE')]:
            tx.add(m.QuestionBank,bank_id=key,name=mode,mode=mode,external_bank_id=mode,subject='Math')
            tx.add(m.Question,question_id=key,code=mode,mode=mode,question_type='VERBAL' if key==1 else 'FRQ',prompt='Prompt')
            tx.add(m.QuestionBankItem,bank_id=key,question_id=key,mode=mode)
        tx.add(m.GameSession,session_id=1,class_id=1,class_name_snapshot='APPC',period_snapshot='2',truth_bank_id=1,dare_bank_id=2,truth_seconds=60,dare_seconds=180,override_dare=0,truth_sectors=4,repeat_students=1,repeat_questions=1)
        tx.add(m.SessionParticipant,session_id=1,class_id=1,student_id=1,display_name_snapshot='A')

def voting(db):
    m=db.models
    with db.transaction() as tx:
        r=tx.add(m.GameRound,round_id=1,session_id=1,round_number=1,student_id=1,mode='TRUTH',bank_id=1,question_id=1,question_snapshot_json='{}',effective_seconds=60,student_index=0,mode_index=0,question_slot=0,wheel_labels_json='["A","Ghost"]',truth_sectors=4,timer_total_seconds=60,timer_source='TRUTH_GLOBAL',eligible_voters=1)
        tx.update(m.GameRound,1,phase='RESPONDING')
        tx.update(m.GameRound,1,phase='VOTING')

        tx.update(m.GameRound,1,draft_up_count=1)

def score(tx,m):
    tx.add(m.RoundVote,round_id=1,evaluation_source='TEACHER',eligible_voters=1,up_count=1,neutral_count=0,down_count=0,score_delta=100)

def test_restart_and_audited_score(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    with opened(path) as db:
        seed(db)
        voting(db)
    with opened(path) as db:
        m=db.models
        with db.transaction() as tx:
            r=tx.require(m.GameRound,1)
            assert (r.phase,r.draft_up_count)==('VOTING',1)
            score(tx,m)
            assert (r.phase,r.draft_up_count)==('SCORED',0)
    with opened(path) as db:
        m=db.models
        with db.transaction() as tx:
            assert tx.require(m.LeaderboardEntry,(1,1)).total_score==100
            tx.update(m.RoundVote,1,voided_at='2026-12-13T12:00:00Z',void_reason='Correction')
            assert tx.require(m.GameRound,1).phase=='VOID'
            tx.add(m.ScoreAdjustment,session_id=1,student_id=1,delta=25,reason='Correction')
            tx.update(m.GameSession,1,status='ENDED',ended_at='2026-12-13T12:01:00Z')
    with opened(path) as db:
        m=db.models
        with db.transaction() as tx:
            assert tx.require(m.LeaderboardEntry,(1,1)).total_score==25
            assert tx.require(m.GameSession,1).status=='ENDED'
            assert len(tx.require(m.GameRound,1).attendance)==2

def test_scoring_transaction_rollback(tmp_path):
    path=initialize_v2(tmp_path/'game.db')
    with opened(path) as db:
        seed(db)
        voting(db)
        m=db.models
        with pytest.raises(ConstraintViolation):
            with db.transaction() as tx:
                score(tx,m)
                tx.add(m.ScoreAdjustment,session_id=1,student_id=1,delta=0,reason='Invalid')
    with opened(path) as db:
        m=db.models
        with db.transaction() as tx:
            r=tx.require(m.GameRound,1)
            assert (r.phase,r.draft_up_count)==('VOTING',1)
            assert r.vote is None
            assert len(r.attendance)==1
            assert tx.require(m.LeaderboardEntry,(1,1)).total_score==0

def test_migrated_database_repository(tmp_path):
    path=initialize(tmp_path/'legacy.db')
    with closing(connect(path)) as conn, conn:
        conn.execute("INSERT INTO students(student_id,display_name) VALUES(1,'Legacy')")
        conn.execute("UPDATE app_settings SET truth_minutes=2,truth_probability=.75")
    initialize_v2(path,migrate=True)
    with opened(path) as db:
        m=db.models
        with db.transaction() as tx:
            assert tx.require(m.Student,1).display_name=='Legacy'
            s=tx.require(m.AppSettings,1)
            assert (s.truth_seconds,s.truth_sectors)==(120,6)
            tx.update(m.Student,1,display_name='Updated')
    with closing(connect(path.with_name(path.name+'.v1.bak'))) as conn:
        assert conn.execute('SELECT display_name FROM students').fetchone()[0]=='Legacy'

def test_legacy_session_blocks_migration(tmp_path):
    path=initialize(tmp_path/'legacy.db')
    with closing(connect(path)) as conn, conn:
        conn.execute("INSERT INTO classes(class_id,class_name,period) VALUES(1,'APPC','2')")
        conn.execute("INSERT INTO question_banks(bank_id,name,mode) VALUES(1,'Truth','TRUTH'),(2,'Dare','DARE')")
        conn.execute("INSERT INTO game_sessions(session_id,class_id,class_name_snapshot,period_snapshot,truth_bank_id,dare_bank_id,truth_minutes,dare_minutes,override_dare,truth_probability,repeat_students,repeat_questions) VALUES(1,1,'APPC','2',1,2,1,3,0,.5,1,1)")
    before=path.read_bytes()
    with pytest.raises(MigrationRequired,match='game_sessions'):
        initialize_v2(path,migrate=True)
    assert path.read_bytes()==before
