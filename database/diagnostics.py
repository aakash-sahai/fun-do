"""Read-only SQLite diagnostics; no application initialization or writes."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3
import sys
import time

from config import DB_PATH


CHECKS = {
    'Session lifecycle': """SELECT session_id FROM game_sessions s
        WHERE (status='ACTIVE' AND ended_at IS NOT NULL)
        OR (status<>'ACTIVE' AND (ended_at IS NULL OR EXISTS
          (SELECT 1 FROM game_rounds r WHERE r.session_id=s.session_id
           AND r.phase IN ('SPINNING','RESPONDING','VOTING'))))""",
    'Round lifecycle': """SELECT round_id FROM game_rounds
        WHERE phase IN ('SCORED','SKIPPED','GHOST_COMPLETE','VOID')
        AND (draft_up_count<>0 OR draft_neutral_count<>0 OR draft_down_count<>0)""",
    'Timer state': """SELECT round_id FROM game_rounds WHERE
        (phase='RESPONDING' AND ((timer_deadline_utc IS NULL) =
          (paused_remaining_seconds IS NULL) OR revealed_at IS NULL))
        OR (phase<>'RESPONDING' AND (timer_deadline_utc IS NOT NULL
          OR paused_remaining_seconds IS NOT NULL))""",
    'Vote registration': """SELECT r.round_id FROM game_rounds r
        LEFT JOIN round_votes v USING(round_id)
        WHERE (r.phase='SCORED' AND (v.round_id IS NULL OR v.voided_at IS NOT NULL))
        OR (r.phase='VOID' AND (v.round_id IS NULL OR v.voided_at IS NULL))
        OR (r.phase NOT IN ('SCORED','VOID') AND v.round_id IS NOT NULL)""",
    'Round numbering': """SELECT s.session_id FROM game_sessions s
        WHERE next_round_number <> 1+(SELECT COUNT(*) FROM game_rounds r
          WHERE r.session_id=s.session_id)
        OR next_round_number <> 1+COALESCE((SELECT MAX(round_number)
          FROM game_rounds r WHERE r.session_id=s.session_id),0)""",
}


V4_CHECKS = {
    'Missing bank catalog': """SELECT b.bank_id FROM question_banks b
        LEFT JOIN bank_catalog c ON c.external_bank_id=b.external_bank_id AND c.mode=b.mode
        WHERE c.external_bank_id IS NULL""",
    'Missing bank order': """SELECT i.bank_id,i.question_id FROM question_bank_items i
        LEFT JOIN bank_item_order o ON o.bank_id=i.bank_id AND o.question_id=i.question_id
        WHERE o.position IS NULL""",
    'Noncontiguous bank order': """SELECT bank_id FROM bank_item_order GROUP BY bank_id
        HAVING min(position)<>1 OR max(position)<>count(*)""",
    'Missing session preferences': """SELECT 1 WHERE NOT EXISTS
        (SELECT 1 FROM session_preferences WHERE settings_id=1)""",
    'Draft base identity': """SELECT d.draft_id FROM bank_drafts d
        JOIN question_banks b ON b.bank_id=d.base_bank_id
        WHERE d.external_bank_id<>b.external_bank_id OR d.mode<>b.mode""",
}


def table(conn, sql, params=()):
    cursor = conn.execute(sql, params)
    headers = [d[0] for d in cursor.description]
    rows = [[str(v) if v is not None else '-' for v in row] for row in cursor]
    if not rows:
        return '(none)'
    # Prevent database text from injecting terminal control sequences.
    rows = [[''.join(c if c.isprintable() else '?' for c in v) for v in row] for row in rows]
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i,h in enumerate(headers)]
    return '\n'.join('  '.join(v.ljust(w) for v,w in zip(row,widths)).rstrip()
                     for row in [headers, ['-'*w for w in widths], *rows])


def report(path, *, section='all', session_id=None):
    path = Path(path).resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if version not in (2,3,4):
            raise ValueError('Diagnostics require schema version 2, 3 or 4')
        lines = ['Math Truth or Dare | Database diagnostics', str(path),
                 datetime.now(timezone.utc).isoformat(timespec='seconds')]
        ok = True
        if section in ('all','audit'):
            lines.append('\nINTEGRITY AUDIT (all sessions)')
            checks = [('SQLite integrity', [r for r in conn.execute('PRAGMA integrity_check') if r != ('ok',)]),
                      ('Foreign key integrity', list(conn.execute('PRAGMA foreign_key_check')))]
            checks.extend((name,list(conn.execute(sql))) for name,sql in CHECKS.items())
            if version >= 3:
                checks.append(('Runtime acknowledgement',list(conn.execute("""SELECT t.session_id
                    FROM session_runtime t JOIN game_sessions s USING(session_id)
                    WHERE t.last_acknowledged_round NOT IN (s.next_round_number-1,s.next_round_number-2)
                    OR EXISTS(SELECT 1 FROM game_rounds r WHERE r.session_id=t.session_id
                      AND r.round_number<=t.last_acknowledged_round
                      AND r.phase IN ('SPINNING','RESPONDING','VOTING'))"""))))
            if version == 4:
                checks.extend((name,list(conn.execute(sql))) for name,sql in V4_CHECKS.items())
            for name, failures in checks:
                lines.append(f"{'FAIL' if failures else 'PASS'}  {name}" +
                             (f' ({len(failures)} violations): {failures[:10]!r}' if failures else ''))
                ok = ok and not failures
        if session_id is None:
            row = conn.execute("SELECT session_id FROM game_sessions ORDER BY (status='ACTIVE') DESC,session_id DESC LIMIT 1").fetchone()
            session_id = row[0] if row else None
        elif not conn.execute('SELECT 1 FROM game_sessions WHERE session_id=?',(session_id,)).fetchone():
            raise ValueError(f'Unknown session ID: {session_id}')
        if section in ('all','sessions'):
            lines.extend(['\nRECENT SESSIONS',table(conn,"""SELECT session_id AS id,
                class_name_snapshot AS class,period_snapshot AS period,status,started_at,ended_at
                FROM game_sessions ORDER BY session_id DESC LIMIT 10""")])
        if section not in ('audit','sessions'):
            lines.append(f'\nSELECTED SESSION: {session_id if session_id is not None else "none"}')
        if section in ('all','rounds'):
            lines.extend(['\nROUND HISTORY (latest 20)',table(conn,"""SELECT r.round_number AS round,
                COALESCE(p.display_name_snapshot,'Ghost') AS student,r.mode,
                json_extract(r.question_snapshot_json,'$.code') AS question,r.phase,
                r.effective_seconds AS seconds,r.timer_source AS source,
                v.up_count AS up,v.neutral_count AS neutral,v.down_count AS down,v.score_delta AS score
                FROM game_rounds r LEFT JOIN session_participants p
                ON p.session_id=r.session_id AND p.student_id=r.student_id
                LEFT JOIN round_votes v USING(round_id) WHERE r.session_id=?
                ORDER BY r.round_number DESC LIMIT 20""",(session_id,))])
        if section in ('all','timer') and version>=3:
            lines.extend(['\nSESSION RUNTIME',table(conn,"""SELECT truth_sectors,truth_seconds,
                dare_seconds,override_dare,last_acknowledged_round,updated_at
                FROM session_runtime WHERE session_id=?""",(session_id,))])
        if section in ('all','timer'):
            lines.extend(['\nLATEST ROUND TIMER AND PERSISTED DRAFTS',table(conn,"""SELECT round_number AS round,phase,
                timer_total_seconds AS total,timer_deadline_utc AS deadline_utc,
                paused_remaining_seconds AS paused_seconds,
                draft_up_count AS up,draft_neutral_count AS neutral,draft_down_count AS down
                FROM game_rounds WHERE session_id=? ORDER BY round_number DESC LIMIT 1""",(session_id,))])
        if section in ('all','leaderboard'):
            lines.extend(['\nPERSISTED LEADERBOARD',table(conn,"""SELECT display_name AS student,
                CASE present WHEN 1 THEN 'Yes' ELSE 'No' END AS present,
                total_score AS score,scored_rounds FROM leaderboard WHERE session_id=?
                ORDER BY total_score DESC,display_name""",(session_id,))])
        if section in ('all','audit'):
            lines.append('\nAUDIT: '+('PASS' if ok else 'FAIL'))
        return '\n'.join(lines), ok


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DB_PATH)
    parser.add_argument('--session-id',type=int)
    parser.add_argument('--watch',action='store_true')
    parser.add_argument('--interval',type=float,default=1.0)
    group = parser.add_mutually_exclusive_group()
    for section in ('sessions','rounds','timer','leaderboard','audit'):
        group.add_argument('--'+section,dest='section',action='store_const',const=section)
    parser.set_defaults(section='all')
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error('--interval must be positive and finite')
    try:
        while True:
            try:
                output, ok = report(args.db,section=args.section,session_id=args.session_id)
                status = 0 if ok else 1
            except (sqlite3.Error, ValueError, OSError) as exc:
                output, status = f'Diagnostics error: {exc}', 2
            if args.watch and sys.stdout.isatty():
                print('\033[2J\033[H',end='')
            print(output,flush=True)
            if not args.watch:
                return status
            print('\nRefreshing automatically; Ctrl-C to stop.',flush=True)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
