"""Explicit, offline schema v2 initialization and conservative v1 migration."""
import argparse
import sqlite3
import os
import tempfile
from contextlib import closing
from pathlib import Path
from decimal import Decimal
from config import DB_PATH
from database.connection import connect

SCHEMA_V2 = Path(__file__).with_name('schema_v2.sql')

class MigrationRequired(RuntimeError):
    pass

def validate(conn, version):
    if conn.execute('PRAGMA user_version').fetchone()[0] != version:
        raise MigrationRequired('Unexpected schema version')
    if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        # connect() returns sqlite3.Row, so normalize before comparison.
        if [tuple(r) for r in conn.execute('PRAGMA integrity_check')] != [('ok',)]:
            raise RuntimeError('Database integrity check failed')
    if conn.execute('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('Foreign key check failed')
    conn.execute('SELECT * FROM leaderboard LIMIT 0')

def seconds(value):
    if value is None:
        return None
    n = Decimal(str(value))*60
    if not n.is_finite() or n<=0 or n!=n.to_integral_value():
        raise MigrationRequired('Duration is not a positive whole number of seconds')
    return int(n)

def sectors(value):
    n = Decimal(str(value))*8
    if not n.is_finite() or not 0<=n<=8 or n!=n.to_integral_value():
        raise MigrationRequired('Truth probability cannot be represented by eight sectors')
    return int(n)

def copy_master(source, target):
    for table in ('game_sessions','session_participants','game_rounds','round_votes','score_adjustments','question_assets'):
        if source.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone():
            raise MigrationRequired(f'Nonempty {table}: explicit legacy conversion required')
    def insert(table, row):
        cols=','.join(row)
        marks=','.join('?' for _ in row)
        target.execute(f'INSERT INTO {table} ({cols}) VALUES ({marks})',tuple(row.values()))
    for table in ('classes','students','class_enrollments','question_banks','questions','question_options','question_bank_items'):
        for record in source.execute(f'SELECT * FROM {table}'):
            row=dict(record)
            if table=='question_banks':
                row.update(external_bank_id=f"legacy-{row['bank_id']}",subject='Unspecified')
            if table=='questions':
                row['topic']=row.pop('category')
                row['time_seconds']=seconds(row.pop('time_minutes'))
            insert(table,row)
    row=dict(source.execute('SELECT * FROM app_settings WHERE settings_id=1').fetchone())
    row['truth_seconds']=seconds(row.pop('truth_minutes'))
    row['dare_seconds']=seconds(row.pop('dare_minutes'))
    row['truth_sectors']=sectors(row.pop('truth_probability'))
    target.execute('DELETE FROM app_settings')
    insert('app_settings',row)

def initialize_v2(path=DB_PATH, *, migrate=False):
    """Offline operation. Stop all database users before invoking migration.

    Existing v1 files are never changed in place. Backup is retained even when
    conversion fails. The caller must ensure no concurrent database writers.
    """
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    existing=path.exists()
    backup=path.with_name(path.name+'.v1.bak')
    if existing:
        with closing(connect(path)) as source:
            version=source.execute('PRAGMA user_version').fetchone()[0]
            if version==2:
                validate(source,2)
                return path
            if version!=1 or not migrate:
                raise MigrationRequired('Explicit v1 migration required')
            validate(source,1)
            if any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
                raise MigrationRequired('Close database users and checkpoint journal before migration')
            with backup.open('xb'):
                pass
            try:
                with closing(connect(backup)) as dest:
                    source.backup(dest)
                    validate(dest,1)
            except BaseException:
                backup.unlink()
                raise
    fd,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    os.close(fd)
    temp=Path(name)
    try:
        with closing(connect(temp)) as target:
            target.executescript(SCHEMA_V2.read_text(encoding='utf-8'))
            if existing:
                with closing(connect(backup)) as source, target:
                    copy_master(source,target)
            validate(target,2)
        if existing:
            os.replace(temp,path)
        else:
            # Atomic no-overwrite publication on the same filesystem.
            os.link(temp,path)
        return path
    finally:
        temp.unlink(missing_ok=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DB_PATH)
    parser.add_argument('--migrate',action='store_true')
    args=parser.parse_args()
    print(f'Database ready: {initialize_v2(args.db,migrate=args.migrate)}')
