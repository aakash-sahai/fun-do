-- Math Truth or Dare | SQLite schema v0.2 candidate | M6.1
-- Enable foreign keys on EVERY connection (including SQLAlchemy connections).
PRAGMA foreign_keys = ON;
BEGIN;
CREATE TABLE classes (
 class_id INTEGER PRIMARY KEY, class_name TEXT NOT NULL CHECK(trim(class_name)<>''),
 period TEXT NOT NULL CHECK(trim(period)<>''), academic_year TEXT NOT NULL DEFAULT '',
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), UNIQUE(class_name,period,academic_year)
);
CREATE TABLE students (
 student_id INTEGER PRIMARY KEY, external_id TEXT UNIQUE, first_name TEXT, last_name TEXT,
 display_name TEXT NOT NULL CHECK(trim(display_name)<>'')
);
CREATE TABLE class_enrollments (
 class_id INTEGER REFERENCES classes, student_id INTEGER REFERENCES students,
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 PRIMARY KEY(class_id,student_id)
) WITHOUT ROWID;
CREATE TABLE question_banks (
 bank_id INTEGER PRIMARY KEY, name TEXT NOT NULL CHECK(trim(name)<>''),
 mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')), description TEXT, external_bank_id TEXT NOT NULL, subject TEXT NOT NULL, format_version TEXT NOT NULL DEFAULT '1.0',
 bank_version INTEGER NOT NULL DEFAULT 1 CHECK(bank_version>0), source_hash TEXT, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 default_time_seconds INTEGER CHECK(default_time_seconds IS NULL OR (default_time_seconds>0 AND typeof(default_time_seconds)='integer')), 
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), UNIQUE(bank_id,mode), UNIQUE(external_bank_id,mode,bank_version)
);
CREATE TABLE questions (
 question_id INTEGER PRIMARY KEY, code TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')),
 question_type TEXT NOT NULL, prompt TEXT NOT NULL CHECK(trim(prompt)<>''), topic TEXT,
 correct_answer TEXT, worked_solution TEXT, hint TEXT, learning_objective TEXT, difficulty TEXT,
 calculator_allowed INTEGER CHECK(calculator_allowed IN (0,1)),
 time_seconds INTEGER CHECK(time_seconds IS NULL OR (time_seconds>0 AND typeof(time_seconds)='integer')), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 CHECK((mode='TRUTH' AND question_type='VERBAL' AND time_seconds IS NULL) OR (mode='DARE' AND question_type IN ('MCQ','FRQ'))),
 UNIQUE(question_id,mode)
);
CREATE TABLE question_options (
 question_id INTEGER REFERENCES questions, option_label TEXT NOT NULL, option_text TEXT NOT NULL,
 is_correct INTEGER NOT NULL DEFAULT 0 CHECK(is_correct IN (0,1)), position INTEGER NOT NULL CHECK(position>0),
 PRIMARY KEY(question_id,option_label), UNIQUE(question_id,position)
) WITHOUT ROWID;
CREATE TABLE question_bank_items (
 bank_id INTEGER NOT NULL, question_id INTEGER NOT NULL, mode TEXT NOT NULL,
 PRIMARY KEY(bank_id,question_id), UNIQUE(bank_id,question_id,mode),
 FOREIGN KEY(bank_id,mode) REFERENCES question_banks(bank_id,mode),
 FOREIGN KEY(question_id,mode) REFERENCES questions(question_id,mode)
) WITHOUT ROWID;
CREATE TABLE question_assets (
 asset_id INTEGER PRIMARY KEY, question_id INTEGER NOT NULL REFERENCES questions,
 relative_path TEXT NOT NULL, content BLOB NOT NULL CHECK(typeof(content)='blob'), asset_role TEXT NOT NULL CHECK(asset_role IN ('PROMPT_IMAGE','SOLUTION_IMAGE','EXEMPLAR','EXEMPLAR_IMAGE')), alt_text TEXT, position INTEGER NOT NULL DEFAULT 1,
 audience TEXT NOT NULL DEFAULT 'PUBLIC' CHECK(audience IN ('PUBLIC','ADMIN')), CHECK((asset_role='PROMPT_IMAGE' AND audience='PUBLIC') OR (asset_role<>'PROMPT_IMAGE' AND audience='ADMIN')), UNIQUE(question_id,relative_path,asset_role)
);
CREATE TABLE app_settings (
 settings_id INTEGER PRIMARY KEY CHECK(settings_id=1), truth_seconds INTEGER NOT NULL DEFAULT 60 CHECK(truth_seconds>0 AND typeof(truth_seconds)='integer'),
 dare_seconds INTEGER NOT NULL DEFAULT 180 CHECK(dare_seconds>0 AND typeof(dare_seconds)='integer'), override_dare INTEGER NOT NULL DEFAULT 0 CHECK(override_dare IN (0,1)),
 truth_sectors INTEGER NOT NULL DEFAULT 4 CHECK(typeof(truth_sectors)='integer' AND truth_sectors BETWEEN 0 AND 8),
 repeat_students INTEGER NOT NULL DEFAULT 1 CHECK(repeat_students IN (0,1)), repeat_questions INTEGER NOT NULL DEFAULT 1 CHECK(repeat_questions IN (0,1))
);
INSERT INTO app_settings(settings_id) VALUES(1);
CREATE TABLE game_sessions (
 session_id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes,
 class_name_snapshot TEXT NOT NULL, period_snapshot TEXT NOT NULL,
 truth_bank_id INTEGER NOT NULL, dare_bank_id INTEGER NOT NULL,
 truth_mode TEXT NOT NULL DEFAULT 'TRUTH' CHECK(truth_mode='TRUTH'), dare_mode TEXT NOT NULL DEFAULT 'DARE' CHECK(dare_mode='DARE'),
 truth_seconds INTEGER NOT NULL CHECK(truth_seconds>0 AND typeof(truth_seconds)='integer'), dare_seconds INTEGER NOT NULL CHECK(dare_seconds>0 AND typeof(dare_seconds)='integer'),
 override_dare INTEGER NOT NULL CHECK(override_dare IN (0,1)), truth_sectors INTEGER NOT NULL CHECK(typeof(truth_sectors)='integer' AND truth_sectors BETWEEN 0 AND 8),
 repeat_students INTEGER NOT NULL CHECK(repeat_students IN (0,1)), repeat_questions INTEGER NOT NULL CHECK(repeat_questions IN (0,1)),
 status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','ENDED','ABANDONED')),
 started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, ended_at TEXT, next_round_number INTEGER NOT NULL DEFAULT 1 CHECK(next_round_number>0),
 UNIQUE(session_id,class_id), FOREIGN KEY(truth_bank_id,truth_mode) REFERENCES question_banks(bank_id,mode),
 FOREIGN KEY(dare_bank_id,dare_mode) REFERENCES question_banks(bank_id,mode)
);
CREATE UNIQUE INDEX one_active_session ON game_sessions(status) WHERE status='ACTIVE';
CREATE TABLE session_participants (
 session_id INTEGER NOT NULL, class_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
 display_name_snapshot TEXT NOT NULL, present INTEGER NOT NULL DEFAULT 1 CHECK(present IN (0,1)),
 PRIMARY KEY(session_id,student_id), FOREIGN KEY(session_id,class_id) REFERENCES game_sessions(session_id,class_id),
 FOREIGN KEY(class_id,student_id) REFERENCES class_enrollments(class_id,student_id)
) WITHOUT ROWID;
CREATE TABLE game_rounds (
 round_id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, round_number INTEGER NOT NULL CHECK(round_number>0),
 student_id INTEGER, is_ghost INTEGER NOT NULL DEFAULT 0 CHECK(is_ghost IN (0,1)), mode TEXT NOT NULL, bank_id INTEGER NOT NULL, question_id INTEGER NOT NULL,
 question_snapshot_json TEXT NOT NULL CHECK(json_valid(question_snapshot_json)), effective_seconds INTEGER NOT NULL CHECK(effective_seconds>0 AND typeof(effective_seconds)='integer'),
 student_index INTEGER NOT NULL CHECK(student_index>=0 AND typeof(student_index)='integer'), mode_index INTEGER NOT NULL CHECK(mode_index BETWEEN 0 AND 7 AND typeof(mode_index)='integer'), question_slot INTEGER NOT NULL CHECK(question_slot BETWEEN 0 AND 11 AND typeof(question_slot)='integer'), wheel_labels_json TEXT NOT NULL CHECK(json_valid(wheel_labels_json) AND json_type(wheel_labels_json)='array' AND student_index<json_array_length(wheel_labels_json)), truth_sectors INTEGER NOT NULL CHECK(truth_sectors BETWEEN 0 AND 8 AND typeof(truth_sectors)='integer'),
 timer_total_seconds INTEGER NOT NULL CHECK(timer_total_seconds>=effective_seconds AND typeof(timer_total_seconds)='integer'), draft_up_count INTEGER NOT NULL DEFAULT 0 CHECK(draft_up_count>=0 AND typeof(draft_up_count)='integer'), draft_neutral_count INTEGER NOT NULL DEFAULT 0 CHECK(draft_neutral_count>=0 AND typeof(draft_neutral_count)='integer'), draft_down_count INTEGER NOT NULL DEFAULT 0 CHECK(draft_down_count>=0 AND typeof(draft_down_count)='integer'),
 timer_source TEXT NOT NULL CHECK(timer_source IN ('TRUTH_GLOBAL','DARE_GLOBAL','QUESTION','BANK_DEFAULT','OVERRIDE')),
 phase TEXT NOT NULL DEFAULT 'SPINNING' CHECK(phase IN ('SPINNING','RESPONDING','VOTING','SCORED','SKIPPED','VOID','GHOST_COMPLETE')),
 eligible_voters INTEGER NOT NULL CHECK(eligible_voters>=0 AND typeof(eligible_voters)='integer'), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 revealed_at TEXT, timer_deadline_utc TEXT, paused_remaining_seconds REAL CHECK(paused_remaining_seconds>=0), CHECK(timer_deadline_utc IS NULL OR paused_remaining_seconds IS NULL),
 CHECK((is_ghost=1 AND student_id IS NULL AND eligible_voters=0) OR (is_ghost=0 AND student_id IS NOT NULL)), UNIQUE(session_id,round_number), UNIQUE(round_id,session_id),
 FOREIGN KEY(session_id,student_id) REFERENCES session_participants(session_id,student_id),
 FOREIGN KEY(bank_id,question_id,mode) REFERENCES question_bank_items(bank_id,question_id,mode)
);
CREATE UNIQUE INDEX one_open_round ON game_rounds(session_id) WHERE phase IN ('SPINNING','RESPONDING','VOTING');
CREATE TABLE round_attendance (
 round_id INTEGER NOT NULL, session_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
 stage TEXT NOT NULL CHECK(stage IN ('SELECTION','EVALUATION')), present INTEGER NOT NULL CHECK(present IN (0,1)),
 PRIMARY KEY(round_id,student_id,stage),
 FOREIGN KEY(round_id,session_id) REFERENCES game_rounds(round_id,session_id),
 FOREIGN KEY(session_id,student_id) REFERENCES session_participants(session_id,student_id)
) WITHOUT ROWID;
CREATE TABLE round_votes (
 round_id INTEGER PRIMARY KEY REFERENCES game_rounds, evaluation_source TEXT NOT NULL CHECK(evaluation_source IN ('CLASS','TEACHER')), eligible_voters INTEGER NOT NULL CHECK(eligible_voters>0 AND typeof(eligible_voters)='integer'), up_count INTEGER NOT NULL CHECK(up_count>=0 AND typeof(up_count)='integer'),
 neutral_count INTEGER NOT NULL CHECK(neutral_count>=0 AND typeof(neutral_count)='integer'), down_count INTEGER NOT NULL CHECK(down_count>=0 AND typeof(down_count)='integer'),
 score_delta INTEGER NOT NULL CHECK(typeof(score_delta)='integer'), registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 voided_at TEXT, void_reason TEXT,
 CHECK(up_count+neutral_count+down_count BETWEEN 1 AND eligible_voters), CHECK(evaluation_source<>'TEACHER' OR (eligible_voters=1 AND up_count+neutral_count+down_count=1)), CHECK(score_delta BETWEEN -100 AND 100)
);
CREATE TABLE score_adjustments (
 adjustment_id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
 delta INTEGER NOT NULL CHECK(typeof(delta)='integer' AND delta<>0), reason TEXT NOT NULL CHECK(trim(reason)<>''),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(session_id,student_id) REFERENCES session_participants(session_id,student_id)
);
CREATE TRIGGER validate_round BEFORE INSERT ON game_rounds BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM game_sessions s WHERE s.session_id=NEW.session_id AND s.status='ACTIVE' AND NEW.bank_id=CASE NEW.mode WHEN 'TRUTH' THEN s.truth_bank_id ELSE s.dare_bank_id END) THEN RAISE(ABORT,'Invalid session or bank') END;
 SELECT CASE WHEN NEW.is_ghost=1 AND (SELECT count(*) FROM session_participants WHERE session_id=NEW.session_id AND present=1)<>1 THEN RAISE(ABORT,'Ghost requires one present student') END;
 SELECT CASE WHEN NEW.is_ghost=0 AND NOT EXISTS(SELECT 1 FROM session_participants WHERE session_id=NEW.session_id AND student_id=NEW.student_id AND present=1) THEN RAISE(ABORT,'Selected student absent') END;
END;
CREATE TRIGGER validate_vote BEFORE INSERT ON round_votes BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM game_rounds r JOIN session_participants p ON p.session_id=r.session_id AND p.student_id=r.student_id WHERE r.round_id=NEW.round_id AND r.phase='VOTING' AND r.is_ghost=0 AND p.present=1) THEN RAISE(ABORT,'Invalid voting round') END;
 SELECT CASE WHEN NEW.eligible_voters<>(SELECT max(1,count(*)-1) FROM session_participants p JOIN game_rounds r ON r.session_id=p.session_id WHERE r.round_id=NEW.round_id AND p.present=1) THEN RAISE(ABORT,'Invalid eligibility') END;
 SELECT CASE WHEN NEW.evaluation_source<>CASE WHEN (SELECT count(*) FROM session_participants p JOIN game_rounds r ON r.session_id=p.session_id WHERE r.round_id=NEW.round_id AND p.present=1)=1 THEN 'TEACHER' ELSE 'CLASS' END THEN RAISE(ABORT,'Invalid evaluation source') END;
 SELECT CASE WHEN NEW.score_delta<>(SELECT CASE WHEN n<0 THEN -1 ELSE 1 END * ((2*abs(n)+v)/(2*v)) FROM (SELECT CASE WHEN mode='TRUTH' THEN 100*NEW.up_count+50*NEW.neutral_count ELSE 100*(NEW.up_count-NEW.down_count) END AS n, NEW.up_count+NEW.neutral_count+NEW.down_count AS v FROM game_rounds WHERE round_id=NEW.round_id)) THEN RAISE(ABORT,'Invalid normalized score') END;
END;
CREATE TRIGGER register_vote AFTER INSERT ON round_votes BEGIN
 INSERT INTO round_attendance(round_id,session_id,student_id,stage,present)
 SELECT NEW.round_id,p.session_id,p.student_id,'EVALUATION',p.present FROM session_participants p JOIN game_rounds r ON r.session_id=p.session_id WHERE r.round_id=NEW.round_id;
 UPDATE game_rounds SET phase='SCORED',eligible_voters=NEW.eligible_voters,draft_up_count=0,draft_neutral_count=0,draft_down_count=0 WHERE round_id=NEW.round_id;
END;
CREATE TRIGGER snapshot_selection AFTER INSERT ON game_rounds BEGIN
 INSERT INTO round_attendance(round_id,session_id,student_id,stage,present)
 SELECT NEW.round_id,session_id,student_id,'SELECTION',present FROM session_participants WHERE session_id=NEW.session_id;
END;
CREATE TRIGGER unique_bank_code BEFORE INSERT ON question_bank_items BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN questions q ON q.question_id=i.question_id WHERE i.bank_id=NEW.bank_id AND q.code=(SELECT code FROM questions WHERE question_id=NEW.question_id)) THEN RAISE(ABORT,'Duplicate bank question code') END;
END;
CREATE TRIGGER immutable_snapshot BEFORE UPDATE ON round_attendance BEGIN SELECT RAISE(ABORT,'Immutable attendance snapshot'); END;
CREATE TRIGGER no_snapshot_delete BEFORE DELETE ON round_attendance BEGIN SELECT RAISE(ABORT,'Immutable attendance snapshot'); END;
CREATE TRIGGER immutable_vote BEFORE UPDATE ON round_votes WHEN NEW.round_id<>OLD.round_id OR NEW.up_count IS NOT OLD.up_count OR NEW.down_count IS NOT OLD.down_count OR NEW.neutral_count IS NOT OLD.neutral_count OR NEW.evaluation_source IS NOT OLD.evaluation_source OR NEW.eligible_voters IS NOT OLD.eligible_voters OR NEW.score_delta<>OLD.score_delta OR NEW.registered_at<>OLD.registered_at OR OLD.voided_at IS NOT NULL OR NEW.voided_at IS NULL OR coalesce(trim(NEW.void_reason),'')='' BEGIN SELECT RAISE(ABORT,'Only one audited void is allowed'); END;
CREATE TRIGGER void_vote AFTER UPDATE OF voided_at ON round_votes BEGIN UPDATE game_rounds SET phase='VOID' WHERE round_id=NEW.round_id; END;
CREATE TRIGGER no_vote_delete BEFORE DELETE ON round_votes BEGIN SELECT RAISE(ABORT,'Void votes instead of deleting'); END;
CREATE INDEX rounds_participant ON game_rounds(session_id,student_id);
CREATE INDEX bank_items_question ON question_bank_items(question_id);
CREATE VIEW leaderboard AS
 SELECT p.session_id,p.student_id,p.display_name_snapshot AS display_name,p.present,
 coalesce((SELECT sum(v.score_delta) FROM game_rounds r JOIN round_votes v USING(round_id) WHERE r.session_id=p.session_id AND r.student_id=p.student_id AND v.voided_at IS NULL),0)
 +coalesce((SELECT sum(a.delta) FROM score_adjustments a WHERE a.session_id=p.session_id AND a.student_id=p.student_id),0) AS total_score,
 (SELECT count(*) FROM game_rounds r JOIN round_votes v USING(round_id) WHERE r.session_id=p.session_id AND r.student_id=p.student_id AND v.voided_at IS NULL) AS scored_rounds
 FROM session_participants p;

-- A bank version becomes immutable when referenced by any session.
CREATE TRIGGER frozen_bank BEFORE UPDATE ON question_banks
WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=OLD.bank_id OR dare_bank_id=OLD.bank_id)
BEGIN SELECT RAISE(ABORT,'Bank version in use'); END;
CREATE TRIGGER unique_code_update BEFORE UPDATE OF code ON questions
WHEN EXISTS(SELECT 1 FROM question_bank_items a JOIN question_bank_items b ON a.bank_id=b.bank_id JOIN questions q ON q.question_id=b.question_id WHERE a.question_id=OLD.question_id AND b.question_id<>OLD.question_id AND q.code=NEW.code)
BEGIN SELECT RAISE(ABORT,'Duplicate bank question code'); END;
CREATE TRIGGER round_start_phase BEFORE INSERT ON game_rounds
WHEN NEW.phase<>'SPINNING'
BEGIN SELECT RAISE(ABORT,'Round must start spinning'); END;
CREATE TRIGGER round_transition BEFORE UPDATE OF phase ON game_rounds
WHEN NEW.phase<>OLD.phase AND NOT (
 (OLD.phase='SPINNING' AND NEW.phase IN ('RESPONDING','SKIPPED')) OR
 (OLD.phase='RESPONDING' AND (NEW.phase='SKIPPED' OR (NEW.phase='VOTING' AND OLD.is_ghost=0) OR (NEW.phase='GHOST_COMPLETE' AND OLD.is_ghost=1))) OR
 (OLD.phase='VOTING' AND (NEW.phase='SKIPPED' OR (NEW.phase='SCORED' AND EXISTS(SELECT 1 FROM round_votes WHERE round_id=OLD.round_id AND voided_at IS NULL)))) OR
 (OLD.phase='SCORED' AND NEW.phase='VOID' AND EXISTS(SELECT 1 FROM round_votes WHERE round_id=OLD.round_id AND voided_at IS NOT NULL))
)
BEGIN SELECT RAISE(ABORT,'Invalid round transition'); END;
CREATE TRIGGER frozen_round_selection BEFORE UPDATE ON game_rounds
WHEN NEW.round_id IS NOT OLD.round_id OR NEW.session_id IS NOT OLD.session_id OR NEW.round_number IS NOT OLD.round_number OR NEW.student_id IS NOT OLD.student_id OR NEW.is_ghost IS NOT OLD.is_ghost OR NEW.mode IS NOT OLD.mode OR NEW.bank_id IS NOT OLD.bank_id OR NEW.question_id IS NOT OLD.question_id OR NEW.question_snapshot_json IS NOT OLD.question_snapshot_json OR NEW.student_index IS NOT OLD.student_index OR NEW.mode_index IS NOT OLD.mode_index OR NEW.question_slot IS NOT OLD.question_slot OR NEW.wheel_labels_json IS NOT OLD.wheel_labels_json OR NEW.truth_sectors IS NOT OLD.truth_sectors OR NEW.effective_seconds IS NOT OLD.effective_seconds OR NEW.timer_source IS NOT OLD.timer_source
BEGIN SELECT RAISE(ABORT,'Immutable round selection'); END;
CREATE TRIGGER session_close BEFORE UPDATE OF status ON game_sessions
WHEN NEW.status<>OLD.status AND (OLD.status<>'ACTIVE' OR EXISTS(SELECT 1 FROM game_rounds WHERE session_id=OLD.session_id AND phase IN ('SPINNING','RESPONDING','VOTING')))
BEGIN SELECT RAISE(ABORT,'Invalid session closure'); END;
CREATE TRIGGER frozen_session_identity BEFORE UPDATE ON game_sessions
WHEN NEW.session_id IS NOT OLD.session_id OR NEW.class_id IS NOT OLD.class_id OR NEW.truth_bank_id IS NOT OLD.truth_bank_id OR NEW.dare_bank_id IS NOT OLD.dare_bank_id OR NEW.class_name_snapshot IS NOT OLD.class_name_snapshot OR NEW.period_snapshot IS NOT OLD.period_snapshot
BEGIN SELECT RAISE(ABORT,'Immutable session identity'); END;
CREATE TRIGGER freeze_question_bank_items_insert BEFORE INSERT ON question_bank_items WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=NEW.bank_id OR dare_bank_id=NEW.bank_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_bank_items_update BEFORE UPDATE ON question_bank_items WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=OLD.bank_id OR dare_bank_id=OLD.bank_id) OR EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=NEW.bank_id OR dare_bank_id=NEW.bank_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_bank_items_delete BEFORE DELETE ON question_bank_items WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=OLD.bank_id OR dare_bank_id=OLD.bank_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_questions_update BEFORE UPDATE ON questions WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) OR EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=NEW.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_questions_delete BEFORE DELETE ON questions WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_options_insert BEFORE INSERT ON question_options WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=NEW.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_options_update BEFORE UPDATE ON question_options WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) OR EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=NEW.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_options_delete BEFORE DELETE ON question_options WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_assets_insert BEFORE INSERT ON question_assets WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=NEW.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_assets_update BEFORE UPDATE ON question_assets WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) OR EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=NEW.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER freeze_question_assets_delete BEFORE DELETE ON question_assets WHEN EXISTS(SELECT 1 FROM question_bank_items i JOIN game_sessions s ON s.truth_bank_id=i.bank_id OR s.dare_bank_id=i.bank_id WHERE i.question_id=OLD.question_id) BEGIN SELECT RAISE(ABORT,'Bank content in use'); END;
CREATE TRIGGER membership_no_update BEFORE UPDATE ON question_bank_items BEGIN SELECT RAISE(ABORT,'Replace unused membership by delete and insert'); END;
CREATE TRIGGER adjustment_no_update BEFORE UPDATE ON score_adjustments BEGIN SELECT RAISE(ABORT,'Append correction instead'); END;
CREATE TRIGGER adjustment_no_delete BEFORE DELETE ON score_adjustments BEGIN SELECT RAISE(ABORT,'Append correction instead'); END;
PRAGMA user_version=2;
COMMIT;
