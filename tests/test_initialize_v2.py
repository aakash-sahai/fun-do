import sqlite3
from contextlib import closing
from pathlib import Path
import pytest
from database.initialize import initialize
from database.initialize_v2 import initialize_v2, MigrationRequired
from database.connection import connect

def version(path):
    with closing(connect(path)) as db:
        return db.execute('PRAGMA user_version').fetchone()[0]

def test_fresh(tmp_path):
    p=tmp_path/'new.db'
    assert initialize_v2(p)==p
    assert version(p)==2
    assert initialize_v2(p)==p

def test_explicit_migration(tmp_path):
    p=initialize(tmp_path/'old.db')
    with pytest.raises(MigrationRequired):
        initialize_v2(p)
    assert version(p)==1

def test_master_migration(tmp_path):
    p=initialize(tmp_path/'old.db')
    with closing(connect(p)) as db, db:
        db.execute("INSERT INTO classes(class_id,class_name,period) VALUES(1,'APPC','2')")
        db.execute("INSERT INTO students(student_id,display_name) VALUES(1,'A')")
        db.execute("INSERT INTO class_enrollments VALUES(1,1,1)")
        db.execute("INSERT INTO question_banks(bank_id,name,mode) VALUES(1,'Dare','DARE')")
        db.execute("INSERT INTO questions(question_id,code,mode,question_type,prompt,category,time_minutes) VALUES(1,'D1','DARE','FRQ','Solve','Logs',1.5)")
        db.execute("INSERT INTO question_bank_items VALUES(1,1,'DARE')")
    initialize_v2(p,migrate=True)
    assert version(p)==2
    assert version(p.with_name(p.name+'.v1.bak'))==1
    with closing(connect(p)) as db:
        assert tuple(db.execute('SELECT topic,time_seconds FROM questions').fetchone())==('Logs',90)
        assert db.execute('SELECT count(*) FROM class_enrollments').fetchone()[0]==1
        assert tuple(db.execute('SELECT truth_seconds,dare_seconds,truth_sectors FROM app_settings').fetchone())==(60,180,4)
    initialize_v2(p,migrate=True)

@pytest.mark.parametrize('sql',[
    "UPDATE app_settings SET truth_probability=.3",
    "UPDATE app_settings SET truth_minutes=.01",
    "INSERT INTO questions(question_id,code,mode,question_type,prompt) VALUES(1,'D1','DARE','FRQ','Solve'); INSERT INTO question_assets(question_id,relative_path) VALUES(1,'images/a.png')",
])
def test_failed_migration_preserves_source(tmp_path,sql):
    p=initialize(tmp_path/'old.db')
    with closing(connect(p)) as db:
        db.executescript(sql)
    before=p.read_bytes()
    with pytest.raises(MigrationRequired):
        initialize_v2(p,migrate=True)
    assert p.read_bytes()==before
    assert version(p.with_name(p.name+'.v1.bak'))==1
    assert not list(tmp_path.glob('*.tmp'))

def test_backup_not_overwritten(tmp_path):
    p=initialize(tmp_path/'old.db')
    backup=p.with_name(p.name+'.v1.bak')
    backup.write_bytes(b'previous backup')
    with pytest.raises(FileExistsError):
        initialize_v2(p,migrate=True)
    assert backup.read_bytes()==b'previous backup'
    assert version(p)==1

def test_unknown_version(tmp_path):
    p=tmp_path/'unknown.db'
    with closing(sqlite3.connect(p)) as db:
        db.execute('PRAGMA user_version=99')
    with pytest.raises(MigrationRequired):
        initialize_v2(p,migrate=True)
    assert version(p)==99
