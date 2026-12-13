import sqlite3
from pathlib import Path
from contextlib import closing
import pytest
from engine.scoring import normalized_score

@pytest.fixture
def db():
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.executescript(Path('database/schema_v2.sql').read_text())
        conn.executescript("""
        INSERT INTO classes(class_id,class_name,period) VALUES(1,'APPC','2');
        INSERT INTO students(student_id,display_name) VALUES(1,'A'),(2,'B'),(3,'C'),(4,'D'),(5,'E'),(6,'F'),(7,'G'),(8,'H'),(9,'I');
        INSERT INTO class_enrollments(class_id,student_id) SELECT 1,student_id FROM students;
        INSERT INTO question_banks(bank_id,name,mode,external_bank_id,subject) VALUES(1,'Truth','TRUTH','T','School'),(2,'Dare','DARE','D','Math');
        INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(1,'T1','TRUTH','VERBAL','Prompt'),(2,'D1','DARE','FRQ','Prompt');
        INSERT INTO question_bank_items VALUES(1,1,'TRUTH'),(2,2,'DARE');
        INSERT INTO game_sessions(session_id,class_id,class_name_snapshot,period_snapshot,truth_bank_id,dare_bank_id,truth_seconds,dare_seconds,override_dare,truth_sectors,repeat_students,repeat_questions)
        VALUES(1,1,'APPC','2',1,2,60,180,0,4,1,1);
        INSERT INTO session_participants(session_id,class_id,student_id,display_name_snapshot) SELECT 1,1,student_id,display_name FROM students;
        """)
        yield conn

def round_(db, mode='TRUTH', ghost=False):
    bank = 1 if mode == 'TRUTH' else 2
    db.execute("""INSERT INTO game_rounds(round_id,session_id,round_number,student_id,is_ghost,mode,bank_id,question_id,question_snapshot_json,effective_seconds,student_index,mode_index,question_slot,wheel_labels_json,truth_sectors,timer_total_seconds,timer_source,phase,eligible_voters)
    VALUES(1,1,1,?,?,?,?,?,'{}',60,0,0,0,'["A","Ghost"]',4,60,?,'SPINNING',?)""",
    (None if ghost else 1,int(ghost),mode,bank,bank,'TRUTH_GLOBAL' if bank==1 else 'DARE_GLOBAL',0 if ghost else 8))
    db.execute("UPDATE game_rounds SET phase='RESPONDING' WHERE round_id=1")
    if not ghost:
        db.execute("UPDATE game_rounds SET phase='VOTING' WHERE round_id=1")

def vote(db, source, eligible, counts, score):
    db.execute("INSERT INTO round_votes(round_id,evaluation_source,eligible_voters,up_count,neutral_count,down_count,score_delta) VALUES(1,?,?,?,?,?,?)",(source,eligible,*counts,score))

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_scoring_parity(db,mode):
    round_(db,mode)
    for u in range(9):
        for n in range(9-u):
            for d in range(9-u-n):
                if not u+n+d:
                    continue
                score=normalized_score(mode.title(),u,n,d,8)
                db.execute('SAVEPOINT trial')
                try:
                    vote(db,'CLASS',8,(u,n,d),score)
                    assert db.execute('SELECT total_score FROM leaderboard WHERE student_id=1').fetchone()==(score,)
                finally:
                    db.execute('ROLLBACK TO trial')
                    db.execute('RELEASE trial')
                with pytest.raises(sqlite3.IntegrityError):
                    vote(db,'CLASS',8,(u,n,d),score+1)

@pytest.mark.parametrize('mode,counts,score',[
    ('TRUTH',(1,0,0),100),('TRUTH',(0,1,0),50),('TRUTH',(0,0,1),0),
    ('DARE',(1,0,0),100),('DARE',(0,1,0),0),('DARE',(0,0,1),-100)])
def test_teacher(db,mode,counts,score):
    round_(db,mode)
    db.execute('UPDATE session_participants SET present=0 WHERE student_id<>1')
    vote(db,'TEACHER',1,counts,score)
    assert db.execute('SELECT count(*) FROM leaderboard').fetchone()==(9,)
    assert db.execute("SELECT count(*) FROM round_attendance WHERE stage='SELECTION' AND present=1").fetchone()==(9,)
    assert db.execute("SELECT count(*) FROM round_attendance WHERE stage='EVALUATION' AND present=1").fetchone()==(1,)
    with pytest.raises(sqlite3.IntegrityError):
        vote(db,'TEACHER',1,counts,score)

def test_ghost(db):
    with pytest.raises(sqlite3.IntegrityError):
        round_(db,ghost=True)
    db.execute('UPDATE session_participants SET present=0 WHERE student_id<>1')
    round_(db,ghost=True)
    with pytest.raises(sqlite3.IntegrityError):
        vote(db,'TEACHER',1,(1,0,0),100)

@pytest.mark.parametrize('source,eligible,counts,score',[
    ('CLASS',8,(0,0,0),0),('CLASS',8,(9,0,0),100),
    ('CLASS',7,(1,0,0),100),('TEACHER',1,(1,0,0),100),
    ('CLASS',8,(-1,2,0),0),('CLASS',8,(0.5,1,0),50)])
def test_invalid_votes(db,source,eligible,counts,score):
    round_(db)
    with pytest.raises(sqlite3.IntegrityError):
        vote(db,source,eligible,counts,score)

def test_void(db):
    round_(db)
    vote(db,'CLASS',8,(1,0,0),100)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute('DELETE FROM round_votes')
    db.execute("UPDATE round_votes SET voided_at=CURRENT_TIMESTAMP,void_reason='Correction'")
    assert db.execute('SELECT total_score FROM leaderboard WHERE student_id=1').fetchone()==(0,)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE round_votes SET void_reason='Changed'")

def test_duplicate_code(db):
    db.execute('DELETE FROM session_participants')
    db.execute('DELETE FROM game_sessions')
    db.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(3,'D1','DARE','FRQ','Other')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO question_bank_items VALUES(2,3,'DARE')")

def test_foreign_key(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute('INSERT INTO class_enrollments(class_id,student_id) VALUES(1,999)')

@pytest.mark.parametrize('table,column', [('question_banks','default_time_seconds'),('questions','time_seconds')])
def test_optional_duration(db,table,column):
    db.execute('DELETE FROM session_participants')
    db.execute('DELETE FROM game_sessions')
    key = 'bank_id' if table == 'question_banks' else 'question_id'
    for value in (None,90):
        db.execute(f'UPDATE {table} SET {column}=? WHERE {key}=2',(value,))
        assert db.execute(f'SELECT {column} FROM {table} WHERE {key}=2').fetchone()==(value,)
    for value in (0,-1,1.5,'invalid'):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f'UPDATE {table} SET {column}=? WHERE {key}=2',(value,))

@pytest.mark.parametrize('sql',[
    "UPDATE question_banks SET name='Changed' WHERE bank_id=2",
    "UPDATE questions SET prompt='Changed' WHERE question_id=2",
    "DELETE FROM question_bank_items WHERE bank_id=2",
    "INSERT INTO question_assets(question_id,relative_path,content,asset_role) VALUES(2,'images/a.png',X'01','PROMPT_IMAGE')",
    "INSERT INTO question_options(question_id,option_label,option_text,position) VALUES(2,'A','Choice',1)",
])
def test_frozen_bank(db,sql):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql)

def test_new_bank_version(db):
    db.execute("INSERT INTO question_banks(name,mode,external_bank_id,subject,bank_version) VALUES('New','DARE','D','Math',2)")
    assert db.execute("SELECT count(*) FROM question_banks WHERE external_bank_id='D'").fetchone()==(2,)

@pytest.mark.parametrize('sql',[
    "UPDATE game_rounds SET phase='SPINNING'",
    "UPDATE game_rounds SET phase='SCORED'",
    "UPDATE game_rounds SET phase='GHOST_COMPLETE'",
    "UPDATE game_rounds SET question_snapshot_json='{\"changed\":1}'",
    "UPDATE game_sessions SET status='ENDED'",
    "UPDATE game_sessions SET dare_bank_id=1",
    "UPDATE game_rounds SET timer_deadline_utc='2026-12-13T00:00:00Z',paused_remaining_seconds=10",
])
def test_lifecycle_rejection(db,sql):
    round_(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql)

def test_close_after_skip(db):
    round_(db)
    db.execute("UPDATE game_rounds SET phase='SKIPPED'")
    db.execute("UPDATE game_sessions SET status='ENDED'")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE game_sessions SET status='ACTIVE'")

def test_ghost_completion(db):
    db.execute('UPDATE session_participants SET present=0 WHERE student_id<>1')
    round_(db,ghost=True)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE game_rounds SET phase='VOTING'")
    db.execute("UPDATE game_rounds SET phase='GHOST_COMPLETE'")
    assert db.execute('SELECT sum(total_score) FROM leaderboard').fetchone()==(0,)

def test_duplicate_code_update(db):
    db.execute('DELETE FROM session_participants')
    db.execute('DELETE FROM game_sessions')
    db.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(3,'D2','DARE','FRQ','Other')")
    db.execute("INSERT INTO question_bank_items VALUES(2,3,'DARE')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE questions SET code='D1' WHERE question_id=3")

def test_adjustment_append_only(db):
    db.execute("INSERT INTO score_adjustments(session_id,student_id,delta,reason) VALUES(1,1,10,'Correction')")
    for sql in ('UPDATE score_adjustments SET delta=20','DELETE FROM score_adjustments'):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)
    assert db.execute('SELECT total_score FROM leaderboard WHERE student_id=1').fetchone()==(10,)
