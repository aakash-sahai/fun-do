CREATE TABLE session_runtime (
 session_id INTEGER PRIMARY KEY REFERENCES game_sessions(session_id),
 truth_sectors INTEGER NOT NULL CHECK(typeof(truth_sectors)='integer' AND truth_sectors BETWEEN 0 AND 8),
 truth_seconds INTEGER NOT NULL CHECK(typeof(truth_seconds)='integer' AND truth_seconds>0),
 dare_seconds INTEGER NOT NULL CHECK(typeof(dare_seconds)='integer' AND dare_seconds>0),
 override_dare INTEGER NOT NULL CHECK(typeof(override_dare)='integer' AND override_dare IN (0,1)),
 last_acknowledged_round INTEGER NOT NULL DEFAULT 0 CHECK(typeof(last_acknowledged_round)='integer' AND last_acknowledged_round>=0),
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TRIGGER create_session_runtime AFTER INSERT ON game_sessions BEGIN
 INSERT INTO session_runtime(session_id,truth_sectors,truth_seconds,dare_seconds,override_dare)
 VALUES(NEW.session_id,NEW.truth_sectors,NEW.truth_seconds,NEW.dare_seconds,NEW.override_dare);
END;
