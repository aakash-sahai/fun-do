"""Immutable, read-only session recovery inspection."""
from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from datetime import datetime
import argparse
import json
import math
import sqlite3
from config import DB_PATH
from database.diagnostics import CHECKS, V4_CHECKS
from engine.randomizer import mode_labels
from engine.scoring import normalized_score

class RecoveryError(RuntimeError):
    pass

@dataclass(frozen=True)
class RoundSnapshot:
    record: Mapping
    attendance: tuple
    vote: Mapping | None

@dataclass(frozen=True)
class RecoverySnapshot:
    session: Mapping
    runtime: Mapping | None
    participants: tuple
    banks: tuple
    rounds: tuple
    leaderboard: tuple
    adjustments: tuple
    phase: str

def require(condition, message):
    if not condition:
        raise RecoveryError(message)

def read_snapshot(path=DB_PATH):
    """Read a consistent snapshot without initializing or writing the database."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        version=conn.execute('PRAGMA user_version').fetchone()[0]
        require(version in (2,3,4),'Unsupported schema')
        def rows(sql,*args):
            return tuple(MappingProxyType(dict(r)) for r in conn.execute(sql,args))
        active=rows("SELECT * FROM game_sessions WHERE status='ACTIVE'")
        require(len(active)<=1,'Multiple active sessions')
        if not active:
            return None
        session=active[0]
        sid=session['session_id']
        runtime=rows('SELECT * FROM session_runtime WHERE session_id=?',sid) if version>=3 else ()
        if not runtime:
            return RecoverySnapshot(session,None,(),(),(),(),(),'LEGACY')
        runtime=runtime[0]
        require(not conn.execute('PRAGMA foreign_key_check').fetchone(),'Foreign key violation')
        for name,sql in CHECKS.items():
            require(not conn.execute(sql).fetchone(),name)
        if version==4:
            for name,sql in V4_CHECKS.items():
                require(not conn.execute(sql).fetchone(),name)
        participants=rows('SELECT * FROM session_participants WHERE session_id=? ORDER BY student_id',sid)
        names={p['student_id']:p['display_name_snapshot'] for p in participants}
        require(len(names)>=2 and len(set(names.values()))==len(names),'Invalid participant roster')
        banks=[]
        for mode in ('TRUTH','DARE'):
            bank=rows('SELECT * FROM question_banks WHERE bank_id=?',session[mode.lower()+'_bank_id'])
            require(len(bank)==1 and bank[0]['mode']==mode,'Invalid historical bank')
            require(bool(rows('SELECT question_id FROM question_bank_items WHERE bank_id=?',bank[0]['bank_id'])),'Empty historical bank')
            banks.append(bank[0])
        records=rows('SELECT * FROM game_rounds WHERE session_id=? ORDER BY round_number',sid)
        n=len(records)
        ack=runtime['last_acknowledged_round']
        require(session['next_round_number']==n+1 and ack in (n,n-1) and ack>=0,'Invalid acknowledgement')
        rounds=[]
        for i,r in enumerate(records,1):
            require(r['round_number']==i,'Invalid round sequence')
            phase=r['phase']
            require(phase not in ('SPINNING','RESPONDING','VOTING') or (i==n and ack==n-1),'Open round acknowledged or not latest')
            require(r['bank_id']==session[r['mode'].lower()+'_bank_id'],'Round bank mismatch')
            question=rows('SELECT q.* FROM questions q JOIN question_bank_items b USING(question_id) WHERE b.bank_id=? AND q.question_id=?',r['bank_id'],r['question_id'])
            require(len(question)==1,'Missing round question')
            q=json.loads(r['question_snapshot_json'])
            labels=json.loads(r['wheel_labels_json'])
            require(isinstance(q,dict) and q.get('code')==question[0]['code'] and q.get('prompt')==question[0]['prompt'] and str(q.get('mode','')).upper()==r['mode'],'Question snapshot mismatch')
            attendance=rows('SELECT * FROM round_attendance WHERE round_id=? ORDER BY stage,student_id',r['round_id'])
            selection={a['student_id']:a['present'] for a in attendance if a['stage']=='SELECTION'}
            require(set(selection)==set(names),'Incomplete selection attendance')
            expected=[name for key,name in names.items() if selection[key]]
            if len(expected)==1:
                expected.append('Ghost')
            require(labels==expected and 0<=r['student_index']<len(labels),'Invalid wheel labels')
            require(labels[r['student_index']]==('Ghost' if r['is_ghost'] else names.get(r['student_id'])),'Selected student mismatch')
            require(mode_labels(r['truth_sectors'])[r['mode_index']].upper()==r['mode'],'Selected mode mismatch')
            if r['revealed_at'] is not None:
                datetime.fromisoformat(r['revealed_at'])
            require(phase not in ('RESPONDING','VOTING','SCORED','VOID','GHOST_COMPLETE') or r['revealed_at'] is not None,'Missing reveal timestamp')
            require(phase!='SPINNING' or r['revealed_at'] is None,'Premature reveal')
            if r['timer_deadline_utc'] is not None:
                require(datetime.fromisoformat(r['timer_deadline_utc']).utcoffset() is not None,'Deadline lacks timezone')
            paused=r['paused_remaining_seconds']
            require(paused is None or (math.isfinite(paused) and 0<=paused<=r['timer_total_seconds']),'Invalid paused timer')
            require(phase=='VOTING' or not any(r[k] for k in ('draft_up_count','draft_neutral_count','draft_down_count')),'Unexpected draft votes')
            require(not r['is_ghost'] or phase not in ('VOTING','SCORED','VOID'),'Ghost voting')
            votes=rows('SELECT * FROM round_votes WHERE round_id=?',r['round_id'])
            vote=votes[0] if votes else None
            evaluation={a['student_id']:a['present'] for a in attendance if a['stage']=='EVALUATION'}
            if vote:
                require(set(evaluation)==set(names) and evaluation.get(r['student_id'])==1,'Invalid evaluation attendance')
                count=sum(evaluation.values())
                require(vote['eligible_voters']==max(1,count-1) and vote['evaluation_source']==('TEACHER' if count==1 else 'CLASS'),'Invalid vote eligibility')
                require(normalized_score(r['mode'].title(),vote['up_count'],vote['neutral_count'],vote['down_count'],vote['eligible_voters'])==vote['score_delta'],'Invalid vote score')
            else:
                require(not evaluation,'Unexpected evaluation attendance')
            rounds.append(RoundSnapshot(r,attendance,vote))
        leaderboard=rows('SELECT * FROM leaderboard WHERE session_id=? ORDER BY student_id',sid)
        require(tuple(p['student_id'] for p in participants)==tuple(p['student_id'] for p in leaderboard),'Leaderboard roster mismatch')
        adjustments=rows('SELECT * FROM score_adjustments WHERE session_id=? ORDER BY adjustment_id',sid)
        phase='READY' if ack==n else records[-1]['phase']
        if phase in ('SCORED','SKIPPED','VOID','GHOST_COMPLETE'):
            phase='ROUND_COMPLETE'
        return RecoverySnapshot(session,runtime,participants,tuple(banks),tuple(rounds),leaderboard,adjustments,phase)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DB_PATH)
    args=parser.parse_args(argv)
    try:
        snapshot=read_snapshot(args.db)
    except (RecoveryError,sqlite3.Error,ValueError,OSError) as exc:
        print(f'RECOVERY REJECTED: {exc}')
        return 1
    if snapshot is None:
        print('NO ACTIVE SESSION')
    elif snapshot.phase=='LEGACY':
        print('LEGACY: abandonment only')
    else:
        print(f'RECOVERY VALID: session {snapshot.session["session_id"]} | {snapshot.phase} | rounds {len(snapshot.rounds)} | acknowledged {snapshot.runtime["last_acknowledged_round"]}')
    return 0



def restore_selection(data, row):
    """Validate every serialized question field against the historical bank."""
    from dataclasses import asdict
    from fractions import Fraction
    from engine.randomizer import Selection
    from database.sessions import _snapshot_default
    mode=row['mode'].title()
    saved=json.loads(row['question_snapshot_json'])
    matches=[q for q in data.randomizer.banks[mode] if q.code==saved.get('code')]
    require(len(matches)==1,'Historical question missing')
    question=matches[0]
    expected=json.loads(json.dumps(asdict(question),default=_snapshot_default))
    # Decimal minute strings and numeric minutes represent the same duration.
    if expected.get('time_minutes') is not None and saved.get('time_minutes') is not None:
        try:
            require(Fraction(str(expected['time_minutes']))==Fraction(str(saved['time_minutes'])),'Question duration mismatch')
        except (ArithmeticError,ValueError) as exc:
            raise RecoveryError('Invalid question duration') from exc
        expected['time_minutes']=saved['time_minutes']
    require(expected==saved,'Full question snapshot mismatch')
    labels=json.loads(row['wheel_labels_json'])
    return Selection(labels[row['student_index']],mode,question,row['student_index'],
                     row['mode_index'],row['question_slot'],bool(row['is_ghost']))

if __name__=='__main__':
    raise SystemExit(main())
