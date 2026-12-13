# Math Truth or Dare — M5 release candidate

Design specification v0.8 with [M5 implementation addendum](docs/M5_Release_Notes.md). Target release v0.5.0 (pending acceptance).
Python 3.11 or 3.12 recommended. Run commands from the project root.

## Setup and launch

### macOS / Linux
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -v
python app.py
```

### Windows PowerShell
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5006/admin for teacher controls and
http://127.0.0.1:5006/game for projection. Stop the server with Ctrl+C.
The server binds to loopback; the admin route is not authenticated.

## Classroom workflow

1. Enter class and period, start a session, set attendance and Truth sectors (0–8).
2. Spin; the student, mode and question wheels stop at 3, 4 and 5 seconds.
3. The response countdown starts automatically. Configure Truth and Dare durations before or between rounds; defaults are 60 s and 180 s.
   Pause, resume, extend by 30 s or end the response early as needed.
4. Enter class votes. The selected student is excluded from eligible voters.
   Submit votes to award points, or skip scoring. With only the selected student present, the teacher evaluates directly. Ghost turns bypass voting.
5. Advance to the next round or stop the session. Abort an unfinished round if needed.

Truth scores weight up/neutral/down as 100/50/0; Dare as 100/0/−100.
Scores are averaged over votes cast and rounded to the nearest integer, ties away from zero.
Both interfaces share server-owned state, including draft votes and cumulative scores.
Browser refresh does not reset the session; server restart does.

## Dare question banks

Validate and launch the included sample:

```sh
python -m engine.question_bank_loader data/dare_qb/APPC_Sample_QB.zip
python app.py --dare-bank data/dare_qb/APPC_Sample_QB.zip
```

Use `data/dare_qb/QuestionBank_Template.xlsx` to author a bank. Package the
workbook as `QuestionBank.xlsx` at the ZIP root, with optional `images/`
and `exemplars/` directories. Invalid imports prevent startup.
MCQ and FRQ prompts, graphics and choices appear on both screens; answers
and worked exemplars appear only in the admin interface.

Dare duration precedence: enabled teacher override, individual question
duration, bank default, then configured teacher default. Truth uses its own
configured duration. Settings are locked during active rounds.

## Current limitations

The roster and Truth bank are demo data. Dare banks can be imported at startup. SQLite persistence is M6; roster and bank management are M7. Panel sizing warnings and further UI polish are deferred to M8.

## Database

`database/schema.sql` is the canonical preliminary DDL. Optional initialization:
`python -m database.initialize` (or `--db data/test.db` for a separate database).
Gameplay does not yet use SQLite. Keep student data and exports out of Git.
