# M5 implementation addendum and v0.5.0 release candidate

Status: awaiting integration acceptance and release approval.
Baseline: 018dd26 (179 tests passed locally, teacher UI accepted).

## Implemented
- M5.1: immutable MCQ/FRQ question bank model and Excel authoring template.
- M5.2: validated atomic ZIP import at startup, sample bank, CLI validation.
- M5.3: public prompt graphics and teacher-only answers/worked exemplars.
- M5.4: server-owned Truth and Dare timer configuration; question and bank defaults; override; active-round lock.
- M5.4.1: teacher evaluation when the selected student is the sole present student; Ghost never scores.

## Acceptance procedure
1. Install requirements-dev.txt and run python -m pytest -v.
2. Launch with no bank argument, then repeat with the sample bank.
3. Open admin and game; start a session, select attendance, exercise Truth and Dare, verify countdown, votes, leaderboard and next round.
4. With sample bank, verify MCQ/FRQ labels, prompt image, answer key and external exemplar. Confirm no answer or exemplar on game screen.
5. Verify question-specific, bank-default, fallback and override timing; pause, resume, extend, refresh and expiry.
6. With one student present, exercise teacher evaluation and Ghost; verify score, skip, and return to multiplayer.
7. Abort an active round; stop and restart session; confirm scores reset and timer configuration persists until server restart.
8. Confirm invalid bank fails startup. Review CI results before release.

## Deferred
SQLite persistence (M6), roster and bank management (M7), sizing warnings and UI polish (M8). Admin is not authenticated; loopback deployment only. No full Markdown renderer for exemplars. Release tag and main merge require approval.
