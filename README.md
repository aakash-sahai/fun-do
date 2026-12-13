# Math Truth or Dare — M4 gameplay

Design specification v0.8. Target release v0.4.0 (pending local acceptance).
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
3. The response countdown starts automatically (Truth 60 s, Dare 180 s).
   Pause, resume, extend by 30 s or end the response early as needed.
4. Enter class votes. The selected student is excluded from eligible voters.
   Submit votes to award points, or skip scoring. Ghost turns bypass voting.
5. Advance to the next round or stop the session. Abort an unfinished round if needed.

Truth scores weight up/neutral/down as 100/50/0; Dare as 100/0/−100.
Scores are averaged over votes cast and rounded to the nearest integer, ties away from zero.
Both interfaces share server-owned state, including draft votes and cumulative scores.
Browser refresh does not reset the session; server restart does.

## Current limitations

The roster and question banks are demo data. Full Dare content, answer keys and per-question timing are M5 work. SQLite persistence is M6; roster and bank management are M7. Panel sizing warnings and further UI polish are deferred to M8.

## Database

`database/schema.sql` is the canonical preliminary DDL. Optional initialization:
`python -m database.initialize` (or `--db data/test.db` for a separate database).
Gameplay does not yet use SQLite. Keep student data and exports out of Git.
