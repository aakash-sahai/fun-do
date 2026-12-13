"""Integrated gameplay persistence with a real, reopened SQLite database."""
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from database.connection import make_engine
from database.initialize_v2 import initialize_v2
from database.repository import Database
from database.sessions import SessionStore
from database.startup import load_startup
from engine.session_controller import SessionController
from engine.state import Phase
from engine.truth_bank_loader import write_template


class DeterministicRng:
    def __init__(self):
        self.ghost = False
    def randrange(self, n):
        return 1 if self.ghost and n == 2 else 0
    def choice(self, items):
        return items[0]


def make_controller(db, data):
    now = [0.0]
    callbacks = []
    epoch = datetime(2026, 12, 13, tzinfo=timezone.utc)
    data.randomizer.rng = DeterministicRng()
    c = SessionController(data.randomizer, lambda delay, fn: callbacks.append(fn),
        clock=lambda: now[0], wall_clock=lambda: epoch+timedelta(seconds=now[0]),
        session_store=SessionStore(db, data))
    c.loaded_truth_bank = data.truth
    c.loaded_dare_bank = data.dare
    return c, now, callbacks


def audit(db):
    with db.engine.connect() as conn:
        assert conn.execute(text("PRAGMA integrity_check")).scalar() == 'ok'
        assert not conn.execute(text("PRAGMA foreign_key_check")).all()
        assert not conn.execute(text("""
            SELECT r.round_id FROM game_rounds r JOIN game_sessions s USING(session_id)
            WHERE (s.status <> 'ACTIVE' AND r.phase IN ('SPINNING','RESPONDING','VOTING'))
            OR (r.phase IN ('SCORED','SKIPPED','GHOST_COMPLETE','VOID')
                AND (r.timer_deadline_utc IS NOT NULL OR r.paused_remaining_seconds IS NOT NULL
                OR r.draft_up_count <> 0 OR r.draft_neutral_count <> 0 OR r.draft_down_count <> 0))
        """)).all()


def test_imported_banks_complete_session(tmp_path):
    path = initialize_v2(tmp_path/'game.db')
    truth = tmp_path/'truth.xlsx'
    write_template(truth, sample=True)
    dare = Path('tests/fixtures/APPC_Sample_QB.zip')
    engine = make_engine(path)
    try:
        db = Database(engine)
        data = load_startup(db, truth_package=truth, dare_package=dare)
        c, now, callbacks = make_controller(db, data)
        c.configure_repetition(False)
        c.start('APPC','2')
        sid = c.session_id
        c.configure(8)
        c.set_present(data.randomizer.students[:-1])
        c.spin()
        truth_key = c.round_id
        callbacks[-1]()
        c.set_present(data.randomizer.students[:-2])
        c.end_response()
        c.complete_votes(1,1,0)
        c.advance()
        c.configure(0)
        c.configure_timers(1,2,True)
        c.spin()
        dare_key = c.round_id
        callbacks[-1]()
        assert c.state.timer.total == 120
        now[0] = 10
        c.pause_timer()
        c.extend_timer()
        c.resume_timer()
        now[0] = c.state.timer.deadline
        callbacks[-1]()
        assert c.state.phase == Phase.VOTING
        c.complete_votes(0,0,1)
        c.advance()
        c.set_present(data.randomizer.students[:1])
        c.randomizer.rng.ghost = True
        c.spin()
        ghost_key = c.round_id
        callbacks[-1]()
        c.end_response()
        assert c.state.phase == Phase.ROUND_COMPLETE
        expected_scores = dict(c.state.scores)
        c.end()
        ids = (data.truth_id,data.dare_id)
        assets = dict(data.dare.assets)
        assert assets
        audit(db)
    finally:
        engine.dispose()
    engine = make_engine(path)
    try:
        db = Database(engine)
        data = load_startup(db, truth_bank_id='TRUTH_SENIORS', dare_bank_id=data.dare.bank.bank_id)
        assert (data.truth_id,data.dare_id) == ids
        assert dict(data.dare.assets) == assets
        with db.transaction() as tx:
            m = tx.models
            session = tx.require(m.GameSession,sid)
            assert session.status == 'ENDED' and session.next_round_number == 4
            rows = [tx.require(m.GameRound,key) for key in (truth_key,dare_key,ghost_key)]
            assert [r.phase for r in rows] == ['SCORED','SCORED','GHOST_COMPLETE']
            assert [r.round_number for r in rows] == [1,2,3]
            assert json.loads(rows[0].question_snapshot_json)['prompt'] == data.truth.bank.questions[0].prompt
            assert json.loads(rows[1].question_snapshot_json)['code'] == data.dare.bank.questions[0].code
            assert (rows[1].effective_seconds,rows[1].timer_total_seconds,rows[1].timer_source) == (120,150,'OVERRIDE')
            assert rows[2].student_id is None and rows[2].is_ghost == 1
            assert tx.get(m.RoundVote,ghost_key) is None
            assert tx.require(m.RoundVote,truth_key).score_delta == 75
            assert tx.require(m.RoundVote,dare_key).score_delta == -100
            snapshots = tx.list(m.RoundAttendance,filters={'round_id':truth_key})
            assert sum(a.present for a in snapshots if a.stage=='SELECTION') == len(data.student_ids)-1
            assert sum(a.present for a in snapshots if a.stage=='EVALUATION') == len(data.student_ids)-2
            assert {r.display_name:r.total_score for r in tx.list(m.LeaderboardEntry,filters={'session_id':sid})} == expected_scores
        assert make_controller(db,data)[0].unfinished_session is None
        audit(db)
    finally:
        engine.dispose()


@pytest.mark.parametrize('phase',['SPINNING','RUNNING','PAUSED','VOTING'])
def test_reopen_interrupted_session(tmp_path,phase):
    path = initialize_v2(tmp_path/'game.db')
    engine = make_engine(path)
    try:
        db = Database(engine)
        data = load_startup(db)
        c,now,callbacks = make_controller(db,data)
        c.start('APPC','2')
        c.configure(8)
        sid = c.session_id
        c.spin()
        scored = c.round_id
        callbacks[-1]()
        c.end_response()
        c.complete_votes(1,0,0)
        c.advance()
        c.spin()
        interrupted = c.round_id
        if phase != 'SPINNING':
            callbacks[-1]()
        if phase == 'PAUSED':
            c.pause_timer()
        if phase == 'VOTING':
            c.end_response()
    finally:
        engine.dispose()
    engine = make_engine(path)
    try:
        db = Database(engine)
        data = load_startup(db)
        c,now,callbacks = make_controller(db,data)
        assert c.unfinished_session[0] == sid
        c.abandon_previous(sid,confirmed=True)
        c.start('APPC','3')
        assert c.state.round_number == 1 and all(v==0 for _,v in c.state.scores)
        c.end()
        with db.transaction() as tx:
            m = tx.models
            assert tx.require(m.GameSession,sid).status == 'ABANDONED'
            assert tx.require(m.GameRound,scored).phase == 'SCORED'
            assert tx.require(m.RoundVote,scored).score_delta == 100
            assert tx.require(m.GameRound,interrupted).phase == 'SKIPPED'
            assert tx.get(m.RoundVote,interrupted) is None
        audit(db)
    finally:
        engine.dispose()
