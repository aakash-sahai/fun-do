# Fun-Do (M8 development)

The new Fun-Do runtime is being built separately from the accepted Truth or Dare application. For current M8.2c setup and acceptance, see [Challenge catalog](docs/M8.2c_Challenge_Catalog.md). [M8.2b roster management](docs/M8.2b_Roster_Management.md) is accepted. The [M8.2a module contracts](docs/M8.2a_Module_Contracts.md) are accepted. M8.1 is accepted: [foundation](docs/M8.1a_Foundation.md), [authentication and connections](docs/M8.1b_Authentication_and_Connections.md), and [JSON Lines audit archives](docs/M8.1c_Audit_JSONL.md). The instructions below describe the unchanged legacy runtime; do not use the Fun-Do database with it.

---

# Math Truth or Dare — v0.6.0

See [M6 release notes](docs/M6_Release_Notes.md) and [database design history](docs/M6_Database_Design.md). Release v0.6.0.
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
Browser refresh does not reset the session. After a server restart, explicitly resume or abandon the unfinished session from the admin page. Running timers account for downtime; paused timers retain their remaining time. Interrupted spins reveal the saved selection.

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

## Truth question banks

Generate and import a sample workbook (stop the server before standalone imports):

```sh
python -m engine.truth_bank_loader /tmp/Truth_Sample.xlsx --sample
python -m database.import_truth /tmp/Truth_Sample.xlsx
python app.py --truth-bank-id TRUTH_SENIORS
```

Truth supports XLSX or ZIP with QuestionBank.xlsx and prompt images. Use --truth-bank or --dare-bank to import at startup, or --truth-bank-id / --dare-bank-id to select a persisted external bank ID. Each mode's import and ID options are mutually exclusive. Bank selections apply per launch; historical sessions recover their original internal bank versions.

## Database and migration

The application initializes schema v3 automatically for a new database at data/math_truth_or_dare.db (or --db PATH). Canonical current DDL is database/schema_v2.sql plus database/schema_v3_extension.sql. The original schema.sql and initialize module are legacy.

For an existing v2 database, stop all database users, then run:

```sh
python -m database.initialize_v3 --migrate
```

For an existing v1 database, first run python -m database.initialize_v2 --migrate, then the v3 migration. Use the same --db PATH on every command for a custom database. Migration retains .v1.bak and .v2.bak backups and refuses to overwrite them. V1 conversion rejects legacy gameplay and asset history that cannot be safely converted. Legacy active v2 sessions may be abandoned but not resumed. Do not delete backups or journal files to bypass migration errors.

Inspect persistence without writing:

```sh
python -m database.diagnostics --audit
python -m database.diagnostics --watch
python -m database.recovery
```

Use --db PATH for a separate test database. Keep student data, database backups and exports out of Git. Back up offline before upgrades.

## Current limitations

Single local server process, loopback only, no administrator authentication. Startup uses the demo roster; editable class and period are display labels. Roster and bank management and score correction UI are deferred to M7 or later. Duplicate display names are unsupported in gameplay. Recovered SKIPPED rounds use a neutral completion display because abort and skip share a persisted phase. UI polish is deferred to M8.
