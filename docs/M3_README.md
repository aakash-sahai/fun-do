# M3 — Shared session controller

Apply from repository root with unzip -o. Run python -m pytest -v (67 tests expected), then python app.py. Open /admin and /game on localhost:5006 in separate windows. Start session, configure odds, spin, enter temporary integer score, complete, next round. Refresh /game during and after spin; verify outcome and scores remain. Close /game during spin and reopen after five seconds. Verify negative scores, duplicate command rejection, n=0 and n=8. End session clears scores. Server restart clears all state.

Single process, localhost only; no authentication, real roster import, timer, voting or persistence yet. The server owns the outcome and five-second reveal deadline; each browser reconstructs the animation from elapsed monotonic time using M1 geometry/easing. Fixed 3/4/5 second durations and 30 FPS. Synthetic roster and banks copied from M2. Existing M2 prototype remains unchanged. Panel browser integration requires local validation.
