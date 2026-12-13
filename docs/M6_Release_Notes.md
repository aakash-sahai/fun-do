# M6 — v0.6.0 release candidate

Status: final release acceptance pending. Accepted gameplay baseline bea9c2a: 396 local tests, CI successful, 20 recovery browser checks.

## Implemented
- M6.1–M6.2: SQLite schema, constraints, ORM, transactional repository and explicit offline migration.
- M6.3: persisted settings, demo roster, built-in and imported versioned Truth/Dare banks, question repetition policy.
- M6.4–M6.5: durable sessions, attendance, selections, timers, drafts, atomic votes and authoritative leaderboard.
- M6.6: schema v3 runtime settings and acknowledgement, read-only recovery validation, explicit resume/abandon, historical context and repetition restoration, recovery lifecycle verification.
- M6.7: schema v3 standalone Truth import compatibility, migration backup ignore rules and current operator documentation.

## Upgrade and operation
Follow README.md. Stop all database users before migration or standalone import. Preserve backups. No automatic legacy migration. Fresh databases use v3; v1 conversion is conservative and v2 active legacy sessions are abandonment-only.

## Known limitations
Single process and loopback only; no admin authentication. Demo roster only at startup, unique display names required. Bank management, roster management and score correction UI deferred. SKIPPED recovery cannot distinguish abort from skip-scoring; neutral completion does not change history or scores. Running timer recovery uses UTC and caps remaining time at total on backwards clock changes. Question bank selection is per launch. No automatic retry of failed timer writes. UI sizing polish deferred.

## Release gate
Run full local regression and Python 3.11/3.12 CI, verify standalone import smoke test, then approve main merge and tag v0.6.0.
