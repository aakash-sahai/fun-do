-- Math Truth or Dare | SQLite schema v0.1 | design baseline v0.5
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
 mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')), description TEXT,
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), UNIQUE(bank_id,mode)
);
CREATE TABLE questions (
 question_id INTEGER PRIMARY KEY, code TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')),
 question_type TEXT NOT NULL, prompt TEXT NOT NULL CHECK(trim(prompt)<>''), category TEXT,
 correct_answer TEXT, worked_solution TEXT, hint TEXT, learning_objective TEXT, difficulty TEXT,
 calculator_allowed INTEGER CHECK(calculator_allowed IN (0,1)),
 time_minutes REAL CHECK(time_minutes>0), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 CHECK((mode='TRUTH' AND question_type='VERBAL' AND time_minutes IS NULL) OR (mode='DARE' AND question_type IN ('MCQ','FRQ'))),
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
 relative_path TEXT NOT NULL, alt_text TEXT, position INTEGER NOT NULL DEFAULT 1,
 audience TEXT NOT NULL DEFAULT 'PUBLIC' CHECK(audience IN ('PUBLIC','ADMIN')), UNIQUE(question_id,position,audience)
);
CREATE TABLE app_settings (
 settings_id INTEGER PRIMARY KEY CHECK(settings_id=1), truth_minutes REAL NOT NULL DEFAULT 1 CHECK(truth_minutes>0),
 dare_minutes REAL NOT NULL DEFAULT 3 CHECK(dare_minutes>0), override_dare INTEGER NOT NULL DEFAULT 0 CHECK(override_dare IN (0,1)),
 truth_probability REAL NOT NULL DEFAULT .5 CHECK(truth_probability BETWEEN 0 AND 1),
 repeat_students INTEGER NOT NULL DEFAULT 0 CHECK(repeat_students IN (0,1)), repeat_questions INTEGER NOT NULL DEFAULT 0 CHECK(repeat_questions IN (0,1))
);
INSERT INTO app_settings(settings_id) VALUES(1);
CREATE TABLE game_sessions (
 session_id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes,
 class_name_snapshot TEXT NOT NULL, period_snapshot TEXT NOT NULL,
 truth_bank_id INTEGER NOT NULL, dare_bank_id INTEGER NOT NULL,
 truth_mode TEXT NOT NULL DEFAULT 'TRUTH' CHECK(truth_mode='TRUTH'), dare_mode TEXT NOT NULL DEFAULT 'DARE' CHECK(dare_mode='DARE'),
 truth_minutes REAL NOT NULL CHECK(truth_minutes>0), dare_minutes REAL NOT NULL CHECK(dare_minutes>0),
 override_dare INTEGER NOT NULL CHECK(override_dare IN (0,1)), truth_probability REAL NOT NULL CHECK(truth_probability BETWEEN 0 AND 1),
 repeat_students INTEGER NOT NULL CHECK(repeat_students IN (0,1)), repeat_questions INTEGER NOT NULL CHECK(repeat_questions IN (0,1)),
 status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','ENDED','ABANDONED')),
 started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, ended_at TEXT,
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
 student_id INTEGER NOT NULL, mode TEXT NOT NULL, bank_id INTEGER NOT NULL, question_id INTEGER NOT NULL,
 question_snapshot_json TEXT NOT NULL, effective_seconds REAL NOT NULL CHECK(effective_seconds>0),
 timer_source TEXT NOT NULL CHECK(timer_source IN ('TRUTH_GLOBAL','DARE_GLOBAL','QUESTION','OVERRIDE')),
 phase TEXT NOT NULL DEFAULT 'SPINNING' CHECK(phase IN ('SPINNING','RESPONDING','VOTING','SCORED','SKIPPED','VOID')),
 eligible_voters INTEGER NOT NULL CHECK(eligible_voters>=0), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 revealed_at TEXT, timer_deadline_utc TEXT, paused_remaining_seconds REAL CHECK(paused_remaining_seconds>=0),
 UNIQUE(session_id,round_number), UNIQUE(round_id,session_id,student_id),
 FOREIGN KEY(session_id,student_id) REFERENCES session_participants(session_id,student_id),
 FOREIGN KEY(bank_id,question_id,mode) REFERENCES question_bank_items(bank_id,question_id,mode)
);
CREATE UNIQUE INDEX one_open_round ON game_rounds(session_id) WHERE phase IN ('SPINNING','RESPONDING','VOTING');
CREATE TABLE round_votes (
 round_id INTEGER PRIMARY KEY REFERENCES game_rounds, up_count INTEGER CHECK(up_count>=0 AND typeof(up_count)='integer'),
 sideways_count INTEGER CHECK(sideways_count>=0 AND typeof(sideways_count)='integer'), down_count INTEGER CHECK(down_count>=0 AND typeof(down_count)='integer'),
 truth_majority TEXT CHECK(truth_majority IN ('UP','DOWN','TIE')),
 score_delta INTEGER NOT NULL CHECK(typeof(score_delta)='integer'), registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 voided_at TEXT, void_reason TEXT,
 CHECK((up_count IS NULL AND sideways_count IS NULL AND down_count IS NULL) OR (up_count IS NOT NULL AND sideways_count IS NOT NULL AND down_count IS NOT NULL))
);
CREATE TABLE score_adjustments (
 adjustment_id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
 delta INTEGER NOT NULL CHECK(typeof(delta)='integer' AND delta<>0), reason TEXT NOT NULL CHECK(trim(reason)<>''),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(session_id,student_id) REFERENCES session_participants(session_id,student_id)
);
CREATE TRIGGER validate_round BEFORE INSERT ON game_rounds BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM game_sessions s JOIN session_participants p ON p.session_id=s.session_id WHERE s.session_id=NEW.session_id AND s.status='ACTIVE' AND p.student_id=NEW.student_id AND p.present=1 AND NEW.bank_id=CASE NEW.mode WHEN 'TRUTH' THEN s.truth_bank_id ELSE s.dare_bank_id END) THEN RAISE(ABORT,'Invalid session, participant or bank') END;
 SELECT CASE WHEN NEW.eligible_voters<>(SELECT count(*)-1 FROM session_participants WHERE session_id=NEW.session_id AND present=1) THEN RAISE(ABORT,'Invalid eligible voter count') END;
END;
CREATE TRIGGER validate_vote BEFORE INSERT ON round_votes BEGIN
 SELECT CASE WHEN (SELECT phase FROM game_rounds WHERE round_id=NEW.round_id)<>'VOTING' THEN RAISE(ABORT,'Round not voting') END;
 SELECT CASE WHEN coalesce(NEW.up_count+NEW.sideways_count+NEW.down_count,0)>(SELECT eligible_voters FROM game_rounds WHERE round_id=NEW.round_id) THEN RAISE(ABORT,'Too many votes') END;
 SELECT CASE WHEN (SELECT mode FROM game_rounds WHERE round_id=NEW.round_id)='DARE' AND (NEW.truth_majority IS NOT NULL OR NEW.up_count IS NULL OR NEW.score_delta<>NEW.up_count-NEW.down_count) THEN RAISE(ABORT,'Invalid Dare score') END;
 SELECT CASE WHEN (SELECT mode FROM game_rounds WHERE round_id=NEW.round_id)='TRUTH' AND (NEW.truth_majority IS NULL OR NEW.score_delta NOT IN (0,1) OR (NEW.truth_majority='UP' AND NEW.score_delta<>1) OR (NEW.truth_majority='DOWN' AND NEW.score_delta<>0) OR coalesce(NEW.sideways_count,0)<>0 OR (NEW.up_count IS NOT NULL AND NEW.truth_majority<>CASE WHEN NEW.up_count>NEW.down_count THEN 'UP' WHEN NEW.up_count<NEW.down_count THEN 'DOWN' ELSE 'TIE' END)) THEN RAISE(ABORT,'Invalid Truth score') END;
END;
CREATE TRIGGER register_vote AFTER INSERT ON round_votes BEGIN UPDATE game_rounds SET phase='SCORED' WHERE round_id=NEW.round_id; END;
CREATE TRIGGER immutable_vote BEFORE UPDATE ON round_votes WHEN NEW.round_id<>OLD.round_id OR NEW.up_count IS NOT OLD.up_count OR NEW.down_count IS NOT OLD.down_count OR NEW.sideways_count IS NOT OLD.sideways_count OR NEW.truth_majority IS NOT OLD.truth_majority OR NEW.score_delta<>OLD.score_delta OR NEW.registered_at<>OLD.registered_at OR OLD.voided_at IS NOT NULL OR NEW.voided_at IS NULL OR coalesce(trim(NEW.void_reason),'')='' BEGIN SELECT RAISE(ABORT,'Only one audited void is allowed'); END;
CREATE TRIGGER void_vote AFTER UPDATE OF voided_at ON round_votes BEGIN UPDATE game_rounds SET phase='VOID' WHERE round_id=NEW.round_id; END;
CREATE TRIGGER no_vote_delete BEFORE DELETE ON round_votes BEGIN SELECT RAISE(ABORT,'Void votes instead of deleting'); END;
CREATE INDEX rounds_participant ON game_rounds(session_id,student_id);
CREATE INDEX bank_items_question ON question_bank_items(question_id);
CREATE VIEW leaderboard AS
 SELECT p.session_id,p.student_id,p.display_name_snapshot AS display_name,
 coalesce((SELECT sum(v.score_delta) FROM game_rounds r JOIN round_votes v USING(round_id) WHERE r.session_id=p.session_id AND r.student_id=p.student_id AND v.voided_at IS NULL),0)
 +coalesce((SELECT sum(a.delta) FROM score_adjustments a WHERE a.session_id=p.session_id AND a.student_id=p.student_id),0) AS total_score,
 (SELECT count(*) FROM game_rounds r JOIN round_votes v USING(round_id) WHERE r.session_id=p.session_id AND r.student_id=p.student_id AND v.voided_at IS NULL) AS scored_rounds
 FROM session_participants p WHERE p.present=1;
PRAGMA user_version=1;
COMMIT;
