"""Explicit offline v4 initialization and v3 migration."""
import argparse
import os
import tempfile
from contextlib import closing
from pathlib import Path
from config import DB_PATH
from database.connection import connect
from database.initialize_v2 import MigrationRequired, validate, SCHEMA_V2

from database.initialize_v3 import upgrade as upgrade_v3
from database.diagnostics import V4_CHECKS

EXTENSION = Path(__file__).with_name('schema_v4_extension.sql')

def validate_v4(conn):
    validate(conn,4)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='student_merges'").fetchone():
        raise MigrationRequired('Obsolete v4 schema; initialize a fresh database')
    for table in ('session_runtime','bank_catalog','session_preferences','bank_item_order','bank_drafts','draft_questions','draft_assets'):
        conn.execute('SELECT * FROM '+table+' LIMIT 0')
    for message,sql in V4_CHECKS.items():
        if conn.execute(sql).fetchone():
            raise RuntimeError(message)

def upgrade(conn):
    conn.executescript('BEGIN IMMEDIATE;\n'+EXTENSION.read_text(encoding='utf-8')+
                       '\nPRAGMA user_version=4;\nCOMMIT;')
    validate_v4(conn)

def initialize_v4(path=DB_PATH, *, migrate=False):
    """Stop all database users before migration; never overwrite a backup."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    existing=path.exists()
    backup=path.with_name(path.name+'.v3.bak')
    if existing:
        if any(Path(str(path)+s).exists() for s in ('-wal','-shm','-journal')):
            raise MigrationRequired('Close database users and checkpoint journal before initialization')
        with closing(connect(path)) as source:
            version=source.execute('PRAGMA user_version').fetchone()[0]
            if version==4:
                validate_v4(source)
                return path
            if version!=3 or not migrate:
                raise MigrationRequired('Explicit v3 migration required (upgrade older schemas first): python -m database.initialize_v4 --migrate')
            validate(source,3)
            source.execute('SELECT * FROM session_runtime LIMIT 0')
            with backup.open('xb'):
                pass
            try:
                with closing(connect(backup)) as dest:
                    source.backup(dest)
                    validate(dest,3)
            except BaseException:
                backup.unlink()
                raise
    fd,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    os.close(fd)
    temp=Path(name)
    try:
        with closing(connect(temp)) as target:
            if existing:
                with closing(connect(backup)) as source:
                    source.backup(target)
            else:
                target.executescript(SCHEMA_V2.read_text(encoding='utf-8'))
                upgrade_v3(target)
            upgrade(target)
        if existing:
            os.replace(temp,path)
        else:
            os.link(temp,path)
        return path
    finally:
        temp.unlink(missing_ok=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DB_PATH)
    parser.add_argument('--migrate',action='store_true')
    args=parser.parse_args()
    print(f'Database ready: {initialize_v4(args.db,migrate=args.migrate)}')
