"""Integrated roster lifecycle; explicit session context is a test adapter until M7.6."""
from dataclasses import replace
import pytest
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.roster import RosterStore
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from database.recovery import read_snapshot
from database.diagnostics import report
from engine.randomizer import Randomizer
from engine.session_controller import SessionController

def context_for(db,class_id):
    base=load_startup(db)
    students=RosterStore(db).roster(class_id)
    return replace(base,class_id=class_id,
        student_ids=tuple(s.student_id for s in students),
        randomizer=Randomizer(tuple(s.display_name for s in students),
            base.truth.bank.questions,base.dare.bank.questions))

def controller(db,data):
    return SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))

def history(db,sid):
    with db.transaction() as tx:
        m=tx.models
        session=tx.require(m.GameSession,sid)
        participants=tx.list(m.SessionParticipant,filters={'session_id':sid},
            order_by=(m.SessionParticipant.student_id,))
        scores=tx.list(m.LeaderboardEntry,filters={'session_id':sid},
            order_by=(m.LeaderboardEntry.student_id,))
        return (session.class_id,session.class_name_snapshot,session.period_snapshot,session.status,
            tuple((p.student_id,p.display_name_snapshot,p.present) for p in participants),
            tuple((s.student_id,s.total_score) for s in scores))

def test_roster_history_and_restart(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2','2026-27')
        b=r.create_class('BC','3','2026-27')
        s=r.create_student('Alex',external_id='001')
        t=r.create_student('Sam')
        u=r.create_student('Jordan')
        for cid,ids in ((a,(s,t)),(b,(s,u))):
            for student in ids:
                r.enroll(cid,student)
        c=controller(db,context_for(db,a))
        c.start('APPC','2')
        sid=c.session_id
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        c.end()
        original=history(db,sid)
        assert sum(score for _,score in original[-1])==100
        r.edit_class(a,'Precalculus','4','2026-27')
        r.edit_student(s,display_name='Alex L.')
        r.deactivate_enrollment(a,t)
        r.enroll(a,u)
        r.archive_class(a)
        assert history(db,sid)==original
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        assert not r.get_class(a).active
        assert r.get_student(s).external_id=='001'
        assert r.roster(a)==()
        assert not r.get_enrollment(a,t).active
        assert r.get_enrollment(b,s).active
        assert history(db,sid)==original
        r.restore_class(a)
        for cid,name,period in ((a,'Precalculus','4'),(b,'BC','3')):
            data=context_for(db,cid)
            c=controller(db,data)
            c.start(name,period)
            assert dict(c.state.scores)=={'Alex L.':0,'Jordan':0}
            c.end()
        assert history(db,sid)==original
        assert report(path)[1]
    finally:
        engine.dispose()

def test_pending_recovery_locks_all_roster_services(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2')
        s=r.create_student('Alex')
        t=r.create_student('Sam')
        r.enroll(a,s)
        r.enroll(a,t)
        c=controller(db,context_for(db,a))
        c.start('APPC','2')
        sid=c.session_id
        snapshot=read_snapshot(path)
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        r=RosterStore(db)
        before=path.read_bytes()
        for action in (lambda:r.edit_class(a,'Other','3'),
                       lambda:r.archive_class(a),
                       lambda:r.edit_student(s,display_name='Other'),
                       lambda:r.deactivate_enrollment(a,s)):
            with pytest.raises(ManagementLocked):
                action()
        assert path.read_bytes()==before
        assert read_snapshot(path)==snapshot
        restored=controller(db,load_startup(db))
        restored.resume_session(sid)
        assert restored.master_data.class_id==a
        assert dict(restored.state.scores)=={'Alex':0,'Sam':0}
        restored.end()
        r.edit_student(s,display_name='Alex L.')
        r.archive_class(a)
        assert report(path)[1]
    finally:
        engine.dispose()

def test_stale_context_rejected(tmp_path):
    engine=make_engine(initialize_v4(tmp_path/'game.db'))
    try:
        db=Database(engine)
        r=RosterStore(db)
        a=r.create_class('APPC','2')
        s=r.create_student('Alex')
        t=r.create_student('Sam')
        r.enroll(a,s)
        r.enroll(a,t)
        data=context_for(db,a)
        c=controller(db,data)
        r.edit_student(s,display_name='Alex L.')
        with pytest.raises(ValueError,match='Roster changed'):
            c.start('APPC','2')
        assert SessionStore(db,data).unfinished() is None
        r.archive_class(a)
        with pytest.raises(ValueError,match='Inactive class'):
            c.start('APPC','2')
        r.restore_class(a)
        fresh=controller(db,context_for(db,a))
        fresh.start('APPC','2')
        fresh.end()
    finally:
        engine.dispose()
