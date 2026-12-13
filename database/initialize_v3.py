"""Explicit offline v3 initialization and v2 migration."""
import argparse
import os
import tempfile
from contextlib import closing
from pathlib import Path
from config import DB_PATH
from database.connection import connect
from database.initialize_v2 import MigrationRequired, validate, SCHEMA_V2

EXTENSION = Path(__file__).with_name('schema_v3_extension.sql')

def upgrade(conn):
    conn.executescript('BEGIN IMMEDIATE;\n'+EXTENSION.read_text(encoding='utf-8')+
                       '\nPRAGMA user_version=3;\nCOMMIT;')
    validate(conn,3)
    conn.execute('SELECT * FROM session_runtime LIMIT 0')

def initialize_v3(path=DB_PATH, *, migrate=False):
    """Stop all database users before migration; never overwrite a backup."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    existing=path.exists()
    backup=path.with_name(path.name+'.v2.bak')
    if existing:
        if any(Path(str(path)+s).exists() for s in ('-wal','-shm','-journal')):
            raise MigrationRequired('Close database users and checkpoint journal before initialization')
        with closing(connect(path)) as source:
            version=source.execute('PRAGMA user_version').fetchone()[0]
            if version==3:
                validate(source,3)
                source.execute('SELECT * FROM session_runtime LIMIT 0')
                return path
            if version!=2 or not migrate:
                raise MigrationRequired('Explicit v2 migration required: python -m database.initialize_v3 --migrate')
            validate(source,2)
            with backup.open('xb'):
                pass
            try:
                with closing(connect(backup)) as dest:
                    source.backup(dest)
                    validate(dest,2)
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
    print(f'Database ready: {initialize_v3(args.db,migrate=args.migrate)}')
