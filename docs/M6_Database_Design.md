# M6.1 — Schema v2 candidate

The existing schema.sql and initializer remain unchanged until M6.2. No production migration is performed.

## ER diagram
```mermaid
erDiagram
 classes ||--o{ class_enrollments : contains
 students ||--o{ class_enrollments : enrolls
 classes ||--o{ game_sessions : hosts
 class_enrollments ||--o{ session_participants : snapshots
 game_sessions ||--o{ session_participants : includes
 game_sessions ||--o{ game_rounds : contains
 question_banks ||--o{ question_bank_items : contains
 questions ||--o{ question_bank_items : belongs
 questions ||--o{ question_options : offers
 questions ||--o{ question_assets : owns
 question_bank_items ||--o{ game_rounds : selects
 session_participants o|--o{ game_rounds : responds
 game_rounds ||--o{ round_attendance : snapshots
 session_participants ||--o{ round_attendance : records
 game_rounds ||--o| round_votes : evaluates
 session_participants ||--o{ score_adjustments : receives
```

## Data dictionary
| Table | Key | Meaning |
|---|---|---|
| classes | class_id | Class name, period, academic year, active status |
| students | student_id | Stable identity, optional external ID, names |
| class_enrollments | class_id, student_id | Membership and active flag |
| question_banks | bank_id | External ID, version, subject, format, mode, default seconds, hash |
| questions | question_id | Code, type, prompt, topic, answers, solution, optional duration |
| question_options | question_id, option_label | Ordered MCQ choices |
| question_bank_items | bank_id, question_id | Mode-consistent membership |
| question_assets | asset_id | Relative path, BLOB, role, audience, position |
| app_settings | settings_id | Singleton defaults; integer seconds and Truth sectors |
| game_sessions | session_id | Class and bank snapshots, current settings, status, next round |
| session_participants | session_id, student_id | Roster snapshot and current presence |
| game_rounds | round_id | Frozen selection, wheel indices, prompt snapshot, timer, drafts, phase |
| round_attendance | round_id, student_id, stage | Selection and evaluation attendance snapshots |
| round_votes | round_id | Evaluation source, eligibility, counts, integer score, audited void |
| score_adjustments | adjustment_id | Signed correction and reason |
| leaderboard (view) | session_id, student_id | All participants, presence, computed score and scored rounds |

## Design contracts
- New bank versions are immutable once used; repository must enforce versioning and bank-local question code uniqueness. Assets are stored as BLOBs with public/admin roles.
- Ghost is virtual: nullable student_id and is_ghost flag. No Ghost vote.
- Current attendance determines eligibility at submission; snapshot selection and evaluation in the same transactions as their respective transitions.
- Truth uses 100/50/0 and Dare 100/0/-100, averaged over cast votes, exact integer rounding away from zero at ties. SQL trigger independently validates the engine result.
- Store integer duration seconds; UTC deadline and fractional paused remaining time support restart. Teacher chooses resume or abandon. Interrupted spin reveals saved selection; expired countdown advances to evaluation or Ghost completion.
- Repository must atomically commit before publishing controller state. Persist next round number; derive READY versus completed from session and round records. Never overwrite historical bank content.
- Audited voids and adjustments retained; UI for corrections deferred. Repetition settings reserved, defaults match current engine.
- M6.2 must implement migrations, transaction boundaries, full constraints and tests; M6.3+ implement stable IDs, imports, snapshots, recovery. Candidate DDL does not itself enforce every lifecycle or import invariant.
