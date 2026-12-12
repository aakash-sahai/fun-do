# Math Truth or Dare — Milestone 0
Design baseline v0.5; SQLite schema v0.1. Python 3.11 or 3.12 recommended. Run commands from this directory.

## Windows PowerShell
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m database.initialize
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe app.py
```
## macOS / Linux
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m database.initialize
python -m pytest
python app.py
```
Open http://127.0.0.1:5006/game and http://127.0.0.1:5006/admin in separate windows. Stop the server with Ctrl+C. Both are placeholder screens, not synchronized gameplay. The server binds to loopback only.

## Database
`database/schema.sql` is the canonical DDL; `data/math_truth_or_dare.db` is the supplied initialized database. Initialization validates an existing DB and does not rerun DDL over it. To create a separate fresh DB: `python -m database.initialize --db data/test.db`. Back up the runtime DB and question assets before schema changes. No migrations are implemented yet. Keep student data and exports out of Git.

## Next milestone
See `prototypes/milestone_01/README.md`. Reusable wheel and animation modules are placeholders. ORM, repository, session controller and gameplay are intentionally unimplemented. Dependency ranges are provisional; resolve and pin versions after testing on the target machine.
