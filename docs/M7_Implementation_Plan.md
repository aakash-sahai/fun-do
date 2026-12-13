# M7 implementation and acceptance plan

Target v0.7.0. Baseline v0.6.0, e834292, schema v3, 399 accepted tests. Branch feature/m7-management. Requirements approved 2026-12-13.

## Approved decisions
- CSV and XLSX roster import.
- In-app question editing as well as existing imports.
- Per-session class and Truth/Dare bank selection, remember last selection.
- Unique classroom display labels; no stable-ID gameplay refactor required.
- Historical score correction UI deferred.
- Native Panel tabs within /admin; retain /game projection.
- Read-only management while active or awaiting recovery; prohibit mutations at service boundary.
- Additive schema v4, explicit offline migration.
- Persistent SQLite drafts.
- Visual equation editor.
- Compatible Excel/ZIP export.
- Built-in banks read-only; duplicate to edit.
- Move up/down question ordering.

## Invariants
Preserve all M6 gameplay, scoring, transactional integrity, historical snapshots, assets, recovery and question repetition. No historical bank mutation. Keep teacher-only content off game route. Local single-server deployment; no authentication expansion. All existing tests must pass. No destructive deletion of referenced master data. Validate unique gameplay labels and minimum two enrolled students before start. Attendance remains session-specific.

## Architecture to review before DDL
Proposed logical bank catalog keyed by external ID and mode, independent of immutable version availability; session preferences for class and logical bank selection; persistent draft metadata, questions, ordered positions and assets, revision token for stale writes. Exact schema and constraints require review. Preserve v3 active session recovery after migration. Backfill catalog without rewriting historical bank contents. Explicit migration backup, validation and rollback. Review every schema-version consumer including CLI imports and diagnostics. Do not silently substitute demo roster if saved selection is invalid. Decide fallback/empty configuration behavior before implementation.

## Question authoring
Excel/ZIP import and reimport remain the primary question bank acquisition and authoring workflow: Truth XLSX/ZIP and Dare ZIP containing XLSX and assets. In-app creation and editing, including visual equation input, are complementary capabilities, not replacements. Prioritize import accessibility and preserve existing package compatibility. All approved authoring and export requirements remain in scope.
Create/edit/duplicate bank and question, remove from draft, reorder, save/reopen/discard, validate and publish atomically. Truth verbal prompts and prompt images; Dare MCQ four distinct choices and correct choice; Dare FRQ expected answer, worked solution, optional images/exemplar; per-question duration and bank defaults. Reuse domain validators and rendering; teacher/student previews. Built-ins cannot be edited directly. Export existing compatible formats with referenced assets and round-trip validation. Preserve order across publication, load, export and reimport. Publication follows M6 identical-content reuse, unused replacement, referenced-version creation; stale draft publication must not overwrite newer changes. Drafts excluded from gameplay.

Visual equation editor is an approved requirement, not a chosen technology. Investigate native Panel Python controls with structured fraction, exponent, radical, subscript, integral, sum and Greek-symbol insertion and rendered LaTeX; assess cursor/selection editing, nesting and usability. Compare against packaged equation editor integrations if necessary. No handwritten HTML/CSS/JS under existing architecture unless explicitly approved. Obtain acceptance of a working prototype and any dependency or architecture exception before full editor implementation. Persist portable LaTeX, not editor-specific markup.

## Increments
- M7.1.1: requirements plan (this commit); reconcile original design specification if available.
- M7.1.2: schema design and constraints, including draft ordering and migration backfill.
- M7.1.3: v4 initializer, migration, ORM and compatibility tests.
- M7.2: class create/edit/list/archive/restore; student create/edit/search; enrollment activate/deactivate; gameplay label validation.
- M7.3: CSV/XLSX parser and template; preview and identity matching; atomic import and rollback.
- M7.4: logical catalog/version queries; archive/restore; import preview; historical recovery compatibility.
- M7.5.1–8: draft repository; metadata; question CRUD/duplicate; order/assets; validation; atomic publication; duplication/export; stale-write and rollback tests.
- M7.6: preferences; dynamic master-data loading; controller context switching; session setup UI.
- M7.7: class/student/enrollment and roster import panels.
- M7.8: bank catalog/import/preview UI.
- M7.9: equation editor feasibility prototype (may be advanced earlier); bank metadata/navigator; Truth, MCQ, FRQ editors; assets; previews; draft save/validate/publish/discard; browser acceptance.
- M7.10: admin tab integration, backend mutation locks, recovery interaction.
- M7.11: multi-class end-to-end verification, migration/recovery, import/export and draft failures.
- M7.12: release audit, documentation, CI, merge and annotated tag.

Each increment is atomic, inspected against actual source, tested locally and in CI, with browser acceptance where relevant. No merge before final approval.

## Final acceptance
Create two classes, import rosters, import and author banks, persist/reopen drafts, use visual editor for nested mathematical expressions, preview teacher/student content, reorder and publish, export/reimport with equivalent content/order/assets, select class and banks, play and score, switch class with zero scores, interrupt and resume with original snapshots, revise referenced bank and preserve original, archive and restore catalog/class, restart with preferences, verify mutation locks and rollback, migrate v3 including unfinished session, run full regression and diagnostics. Verify no student-facing answers.

## Open design items
Exact DDL, identity matching/import columns, draft revision semantics, visual equation editor implementation, asset limits and export ordering, invalid preference handling. Original overarching specification not located in repository search; reconcile if supplied. Score correction UI, SIS/LMS, multi-user authentication, analytics and M8 polish deferred.
