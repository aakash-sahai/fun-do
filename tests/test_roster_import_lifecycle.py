"""End-to-end roster import acceptance through persistent gameplay."""
from dataclasses import replace
from io import BytesIO
import pytest
from openpyxl import load_workbook
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.roster import RosterStore
from database.roster_template import template_bytes, write_template
from database.roster_import import parse_roster
from database.roster_preview import preview_import
from database.roster_commit import commit_import, ImportResult
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from database.recovery import read_snapshot
from database.diagnostics import report
from engine.randomizer import Randomizer
from engine.session_controller import SessionController

def controller(db,cid=None):
    data=load_startup(db)
    if cid is not None:
        students=RosterStore(db).roster(cid)
        data=replace(data,class_id=cid,student_ids=tuple(s.student_id for s in students),
            randomizer=Randomizer(tuple(s.display_name for s in students),
                data.truth.bank.questions,data.dare.bank.questions))
    return SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))

def apply(db,cid,source,filename=None):
    p=preview_import(db,cid,parse_roster(source,filename=filename))
    assert p.can_commit
    return commit_import(db,p,confirmed=True)

def historical_rows(path,sid):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as conn:
        result=[]
        for table in ('game_sessions','session_participants','game_rounds','leaderboard'):
            result.append(tuple(sorted(conn.execute(
                f'SELECT * FROM {table} WHERE session_id=?',(sid,)).fetchall(),key=repr)))
        for table in ('round_attendance','round_votes'):
            result.append(tuple(sorted(conn.execute(
                f'SELECT * FROM {table} WHERE round_id IN (SELECT round_id FROM game_rounds WHERE session_id=?)',
                (sid,)).fetchall(),key=repr)))
        return tuple(result)

def test_cross_format_import_and_history(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    csv_path=write_template(tmp_path/'roster.csv',sample=True)
    xlsx_path=write_template(tmp_path/'roster.xlsx',sample=True)
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2')
        b=r.create_class('BC','3')
        assert apply(db,a,csv_path)==ImportResult(a,3,0,0,0)
        assert apply(db,b,xlsx_path)==ImportResult(b,1,2,0,0)
        first={s.display_name:s.student_id for s in r.roster(a)}
        second={s.display_name:s.student_id for s in r.roster(b)}
        assert first['Alex L.']==second['Alex L.']
        assert first['Alex M.']==second['Alex M.']
        assert first['Jordan R.']!=second['Jordan R.']
        c=controller(db,a)
        c.start('APPC','2')
        sid=c.session_id
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        c.end()
        old=historical_rows(path,sid)
        r.deactivate_enrollment(a,first['Alex M.'])
        wb=load_workbook(BytesIO(template_bytes('xlsx')))
        try:
            sheet=wb['Roster']
            for i,row in enumerate([('001056','Alexander','Martinez','Alex M.'),
                                    ('001099','Taylor','Lee','Taylor L.')],2):
                for j,value in enumerate(row,1):
                    sheet.cell(i,j,value)
            out=BytesIO()
            wb.save(out)
        finally:
            wb.close()
        assert apply(db,a,out.getvalue(),'update.xlsx')==ImportResult(a,1,0,1,0)
        assert historical_rows(path,sid)==old
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        assert {s.display_name for s in r.roster(a)}=={'Alex L.','Alex M.','Jordan R.','Taylor L.'}
        assert {s.display_name:s.student_id for s in r.roster(b)}==second
        assert apply(db,a,xlsx_path)==ImportResult(a,0,0,0,3)
        assert historical_rows(path,sid)==old
        for cid,name,period in ((a,'APPC','2'),(b,'BC','3')):
            c=controller(db,cid)
            c.start(name,period)
            assert dict(c.state.scores)=={s.display_name:0 for s in r.roster(cid)}
            c.end()
        assert historical_rows(path,sid)==old
        assert report(path)[1]
    finally:
        engine.dispose()

def test_import_pending_recovery_restart(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2')
        apply(db,a,template_bytes('csv',sample=True),'roster.csv')
        c=controller(db,a)
        c.start('APPC','2')
        sid=c.session_id
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        snapshot=read_snapshot(path)
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        rows=parse_roster(b'external_id,display_name\n001099,Taylor L.',filename='update.csv')
        before=path.read_bytes()
        p=preview_import(db,a,rows)
        assert p.can_commit
        with pytest.raises(ManagementLocked):
            commit_import(db,p,confirmed=True)
        assert path.read_bytes()==before
        assert read_snapshot(path)==snapshot
        c=controller(db)
        c.resume_session(sid)
        assert sum(score for _,score in c.state.scores)==100
        assert c.master_data.class_id==a
        c.end()
        old=historical_rows(path,sid)
        assert commit_import(db,p,confirmed=True)==ImportResult(a,1,0,0,0)
        assert historical_rows(path,sid)==old
        assert report(path)[1]
    finally:
        engine.dispose()
