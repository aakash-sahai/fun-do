-- M7.1.3a: additive extension; caller owns transaction and user_version.
CREATE TABLE bank_catalog (
 external_bank_id TEXT NOT NULL CHECK(trim(external_bank_id)<>''),
 mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(external_bank_id,mode),
 CHECK(substr(external_bank_id,1,10)<>'__builtin_' OR active=1)
) WITHOUT ROWID;
INSERT INTO bank_catalog(external_bank_id,mode,active)
 SELECT b.external_bank_id,b.mode,CASE WHEN substr(b.external_bank_id,1,10)='__builtin_' THEN 1 ELSE b.active END
 FROM question_banks b WHERE b.bank_version=(SELECT max(v.bank_version) FROM question_banks v WHERE v.external_bank_id=b.external_bank_id AND v.mode=b.mode);
CREATE TABLE session_preferences (
 settings_id INTEGER PRIMARY KEY CHECK(settings_id=1),
 class_id INTEGER REFERENCES classes(class_id),
 truth_external_id TEXT,
 truth_mode TEXT NOT NULL DEFAULT 'TRUTH' CHECK(truth_mode='TRUTH'),
 dare_external_id TEXT,
 dare_mode TEXT NOT NULL DEFAULT 'DARE' CHECK(dare_mode='DARE'),
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(truth_external_id,truth_mode) REFERENCES bank_catalog(external_bank_id,mode),
 FOREIGN KEY(dare_external_id,dare_mode) REFERENCES bank_catalog(external_bank_id,mode)
);
INSERT INTO session_preferences(settings_id) VALUES(1);
CREATE TABLE bank_item_order (
 bank_id INTEGER NOT NULL, question_id INTEGER NOT NULL,
 position INTEGER NOT NULL CHECK(typeof(position)='integer' AND position>0),
 PRIMARY KEY(bank_id,question_id), UNIQUE(bank_id,position),
 FOREIGN KEY(bank_id,question_id) REFERENCES question_bank_items(bank_id,question_id) ON DELETE CASCADE
) WITHOUT ROWID;
INSERT INTO bank_item_order SELECT bank_id,question_id,row_number() OVER(PARTITION BY bank_id ORDER BY question_id) FROM question_bank_items;
CREATE TABLE bank_drafts (
 draft_id INTEGER PRIMARY KEY,
 external_bank_id TEXT NOT NULL CHECK(trim(external_bank_id)<>'' AND substr(external_bank_id,1,10)<>'__builtin_'),
 mode TEXT NOT NULL CHECK(mode IN ('TRUTH','DARE')),
 base_bank_id INTEGER, base_source_hash TEXT,
 name TEXT NOT NULL DEFAULT '', subject TEXT NOT NULL DEFAULT '',
 description TEXT NOT NULL DEFAULT '', format_version TEXT NOT NULL DEFAULT '1.0',
 default_time_seconds INTEGER CHECK(default_time_seconds IS NULL OR (typeof(default_time_seconds)='integer' AND default_time_seconds>0)),
 revision INTEGER NOT NULL DEFAULT 0 CHECK(typeof(revision)='integer' AND revision>=0),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(external_bank_id,mode),
 FOREIGN KEY(base_bank_id,mode) REFERENCES question_banks(bank_id,mode),
 CHECK(mode='DARE' OR default_time_seconds IS NULL),
 CHECK(base_bank_id IS NOT NULL OR base_source_hash IS NULL)
);
CREATE TABLE draft_questions (
 draft_question_id INTEGER PRIMARY KEY,
 draft_id INTEGER NOT NULL REFERENCES bank_drafts(draft_id) ON DELETE CASCADE,
 position INTEGER NOT NULL CHECK(typeof(position)='integer' AND position>0),
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json) AND json_type(payload_json)='object'),
 UNIQUE(draft_id,position)
);
CREATE TABLE draft_assets (
 draft_id INTEGER NOT NULL REFERENCES bank_drafts(draft_id) ON DELETE CASCADE,
 relative_path TEXT NOT NULL CHECK(trim(relative_path)<>''),
 content BLOB NOT NULL CHECK(typeof(content)='blob'),
 PRIMARY KEY(draft_id,relative_path)
) WITHOUT ROWID;
CREATE TRIGGER catalog_identity_immutable BEFORE UPDATE OF external_bank_id,mode ON bank_catalog
 WHEN NEW.external_bank_id<>OLD.external_bank_id OR NEW.mode<>OLD.mode
 BEGIN SELECT RAISE(ABORT,'Immutable catalog identity'); END;
CREATE TRIGGER catalog_no_delete BEFORE DELETE ON bank_catalog
 BEGIN SELECT RAISE(ABORT,'Archive catalog instead'); END;
CREATE TRIGGER preferences_no_delete BEFORE DELETE ON session_preferences
 BEGIN SELECT RAISE(ABORT,'Preferences singleton required'); END;
CREATE TRIGGER bank_catalog_insert_guard BEFORE INSERT ON question_banks
 WHEN NOT EXISTS(SELECT 1 FROM bank_catalog WHERE external_bank_id=NEW.external_bank_id AND mode=NEW.mode)
 BEGIN SELECT RAISE(ABORT,'Missing bank catalog'); END;
CREATE TRIGGER bank_catalog_identity_guard BEFORE UPDATE OF external_bank_id,mode ON question_banks
 WHEN NEW.external_bank_id<>OLD.external_bank_id OR NEW.mode<>OLD.mode
 BEGIN SELECT RAISE(ABORT,'Immutable published bank identity'); END;
CREATE TRIGGER freeze_bank_order_insert BEFORE INSERT ON bank_item_order
 WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=NEW.bank_id OR dare_bank_id=NEW.bank_id)
 BEGIN SELECT RAISE(ABORT,'Bank order in use'); END;
CREATE TRIGGER freeze_bank_order_update BEFORE UPDATE ON bank_item_order
 WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id IN (OLD.bank_id,NEW.bank_id) OR dare_bank_id IN (OLD.bank_id,NEW.bank_id))
 BEGIN SELECT RAISE(ABORT,'Bank order in use'); END;
CREATE TRIGGER freeze_bank_order_delete BEFORE DELETE ON bank_item_order
 WHEN EXISTS(SELECT 1 FROM game_sessions WHERE truth_bank_id=OLD.bank_id OR dare_bank_id=OLD.bank_id)
 BEGIN SELECT RAISE(ABORT,'Bank order in use'); END;
CREATE TRIGGER draft_base_insert BEFORE INSERT ON bank_drafts
 WHEN NEW.base_bank_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM question_banks WHERE bank_id=NEW.base_bank_id AND mode=NEW.mode AND external_bank_id=NEW.external_bank_id)
 BEGIN SELECT RAISE(ABORT,'Draft base identity mismatch'); END;
CREATE TRIGGER draft_base_update BEFORE UPDATE ON bank_drafts
 WHEN NEW.base_bank_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM question_banks WHERE bank_id=NEW.base_bank_id AND mode=NEW.mode AND external_bank_id=NEW.external_bank_id)
 BEGIN SELECT RAISE(ABORT,'Draft base identity mismatch'); END;

-- M7.7e.2: archived student identities retain all historical references.
CREATE TABLE student_merges (
 source_id INTEGER PRIMARY KEY REFERENCES students(student_id),
 target_id INTEGER NOT NULL REFERENCES students(student_id),
 merged_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(source_id<>target_id)
);
CREATE TRIGGER student_merge_guard BEFORE INSERT ON student_merges
BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM game_sessions WHERE status='ACTIVE') THEN RAISE(ABORT,'Management locked') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM student_merges WHERE source_id=NEW.target_id) THEN RAISE(ABORT,'Target already merged') END;
 SELECT CASE WHEN EXISTS(SELECT 1 FROM class_enrollments WHERE student_id=NEW.source_id AND active=1) THEN RAISE(ABORT,'Source has active enrollments') END;
END;
CREATE TRIGGER student_merge_no_update BEFORE UPDATE ON student_merges BEGIN SELECT RAISE(ABORT,'Immutable merge audit'); END;
CREATE TRIGGER student_merge_no_delete BEFORE DELETE ON student_merges BEGIN SELECT RAISE(ABORT,'Immutable merge audit'); END;
CREATE TRIGGER merged_enrollment_insert BEFORE INSERT ON class_enrollments
 WHEN NEW.active=1 AND EXISTS(SELECT 1 FROM student_merges WHERE source_id=NEW.student_id)
 BEGIN SELECT RAISE(ABORT,'Student is merged'); END;
CREATE TRIGGER merged_enrollment_update BEFORE UPDATE ON class_enrollments
 WHEN NEW.active=1 AND EXISTS(SELECT 1 FROM student_merges WHERE source_id=NEW.student_id)
 BEGIN SELECT RAISE(ABORT,'Student is merged'); END;
CREATE TRIGGER merged_student_update BEFORE UPDATE ON students
 WHEN EXISTS(SELECT 1 FROM student_merges WHERE source_id=OLD.student_id)
 BEGIN SELECT RAISE(ABORT,'Student is merged'); END;
