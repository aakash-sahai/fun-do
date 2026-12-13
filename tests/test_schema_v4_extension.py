"""Exercise the v4 extension independently of initializer and ORM integration."""
import sqlite3
from pathlib import Path
from contextlib import closing
import pytest
from database.initialize_v3 import initialize_v3
from database.connection import connect

EXTENSION = Path(__file__).resolve().parents[1]/'database'/'schema_v4_extension.sql'

@pytest.fixture
def conn(tmp_path):
    with closing(connect(initialize_v3(tmp_path/'game.db'))) as c:
        c.execute("INSERT INTO classes(class_id,class_name,period) VALUES(1,'APPC','2')")
        c.execute("INSERT INTO question_banks(bank_id,name,mode,external_bank_id,subject) VALUES(1,'Truth','TRUTH','__builtin_truth__','School'),(2,'Dare','DARE','math','Math')")
        c.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(9,'D2','DARE','FRQ','Second'),(3,'D1','DARE','FRQ','First')")
        c.execute("INSERT INTO question_bank_items VALUES(2,9,'DARE'),(2,3,'DARE')")
        c.execute("INSERT INTO game_sessions(session_id,class_id,class_name_snapshot,period_snapshot,truth_bank_id,dare_bank_id,truth_seconds,dare_seconds,override_dare,truth_sectors,repeat_students,repeat_questions) VALUES(1,1,'APPC','2',1,2,60,180,0,4,1,1)")
        c.commit()
        before={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in ('classes','question_banks','questions','question_bank_items','game_sessions','session_runtime','leaderboard')}
        c.executescript('BEGIN IMMEDIATE;\n'+EXTENSION.read_text()+'\nCOMMIT;')
        assert before=={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in before}
        yield c

def test_backfill(conn):
    assert [tuple(r) for r in conn.execute('SELECT bank_id,question_id,position FROM bank_item_order ORDER BY position')]==[(2,3,1),(2,9,2)]
    assert [tuple(r) for r in conn.execute('SELECT external_bank_id,mode,active FROM bank_catalog ORDER BY external_bank_id')]==[('__builtin_truth__','TRUTH',1),('math','DARE',1)]
    assert tuple(conn.execute('SELECT class_id,truth_external_id,dare_external_id FROM session_preferences').fetchone())==(None,None,None)
    assert not conn.execute('PRAGMA foreign_key_check').fetchall()
    assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert conn.execute('PRAGMA user_version').fetchone()[0]==3

@pytest.mark.parametrize('statement',[
    "UPDATE bank_catalog SET active=0 WHERE external_bank_id='__builtin_truth__'",
    "DELETE FROM bank_catalog WHERE external_bank_id='math'",
    "UPDATE bank_catalog SET external_bank_id='other' WHERE external_bank_id='math'",
    "DELETE FROM session_preferences",
    "UPDATE session_preferences SET truth_external_id='math'",
    "UPDATE session_preferences SET class_id=99",
    "INSERT INTO question_banks(name,mode,external_bank_id,subject) VALUES('X','DARE','missing','Math')",
    "UPDATE bank_item_order SET position=3 WHERE bank_id=2 AND question_id=3",
    "DELETE FROM bank_item_order WHERE bank_id=2 AND question_id=3",
    "INSERT INTO bank_item_order VALUES(2,999,3)",
    "INSERT INTO bank_drafts(external_bank_id,mode) VALUES('__builtin_truth__','TRUTH')",
    "INSERT INTO bank_drafts(external_bank_id,mode,base_bank_id) VALUES('other','DARE',2)",
    "INSERT INTO bank_drafts(external_bank_id,mode,default_time_seconds) VALUES('x','TRUTH',60)",
])
def test_constraints(conn,statement):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(statement)

def test_draft_isolation_and_cascade(conn):
    conn.execute("INSERT INTO bank_drafts(draft_id,external_bank_id,mode,base_bank_id) VALUES(1,'math','DARE',2)")
    conn.execute("INSERT INTO draft_questions(draft_id,position,payload_json) VALUES(1,1,'{}')")
    conn.execute("INSERT INTO draft_assets VALUES(1,'images/a.png',X'0102')")
    for statement in (
        "INSERT INTO bank_drafts(external_bank_id,mode) VALUES('math','DARE')",
        "INSERT INTO draft_questions(draft_id,position,payload_json) VALUES(1,2,'[]')",
        "INSERT INTO draft_questions(draft_id,position,payload_json) VALUES(1,2,'invalid')",
        "INSERT INTO draft_questions(draft_id,position,payload_json) VALUES(1,1,'{}')",
        "INSERT INTO draft_assets VALUES(1,'images/b.png','text')",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(statement)
    conn.execute('DELETE FROM bank_drafts WHERE draft_id=1')
    assert not conn.execute('SELECT * FROM draft_questions').fetchall()
    assert not conn.execute('SELECT * FROM draft_assets').fetchall()
    assert conn.execute('SELECT count(*) FROM questions').fetchone()[0]==2

def test_unused_order_constraints(conn):
    conn.execute("INSERT INTO bank_catalog(external_bank_id,mode) VALUES('new','DARE')")
    conn.execute("INSERT INTO question_banks(bank_id,name,mode,external_bank_id,subject) VALUES(3,'New','DARE','new','Math')")
    conn.execute("INSERT INTO question_bank_items VALUES(3,3,'DARE'),(3,9,'DARE')")
    conn.execute("INSERT INTO bank_item_order VALUES(3,3,1)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO bank_item_order VALUES(3,9,1)")
    conn.execute("INSERT INTO bank_item_order VALUES(3,9,2)")
    conn.execute("DELETE FROM question_bank_items WHERE bank_id=3 AND question_id=9")
    assert conn.execute('SELECT count(*) FROM bank_item_order WHERE bank_id=3').fetchone()[0]==1
