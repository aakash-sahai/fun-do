"""M8.1a tests use independent temporary Fun-Do DBs only."""

import sqlite3
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, StatementError

from fundo.app import build_routes
from fundo.core.types import ActivityState, ExecutionMode, SessionState
from fundo.database.demo import DEMO_CLASS_ID, seed_demo
from fundo.database.models import (
    ActivityExecution, Base, Classroom, Credential, Enrollment, PlanRevision,
    PlannedActivity, Principal, SessionExecution, SessionPlan, Student,
)
from fundo.database.store import (
    APPLICATION_ID, SCHEMA_VERSION, Database, DatabaseError, initialize_database,
    verify_database,
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "fun-do.db"
    initialize_database(path)
    database = Database(path)
    try:
        yield database
    finally:
        database.close()


def test_fresh_and_repeat_initialization(tmp_path):
    path = tmp_path / "nested" / "fun-do.db"
    assert initialize_database(path)
    before = path.read_bytes()
    assert verify_database(path) == SCHEMA_VERSION
    assert not initialize_database(path)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        assert tables == set(Base.metadata.tables)
        assert not any("audit" in table for table in tables)


@pytest.mark.parametrize("kind", ["legacy", "empty", "garbage", "future", "missing_table", "missing_column"])
def test_database_rejection_is_non_destructive(tmp_path, kind):
    path = tmp_path / "existing.db"
    if kind == "empty":
        path.touch()
    elif kind == "garbage":
        path.write_bytes(b"not a database")
    elif kind == "legacy":
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE old_results (score INTEGER)")
            conn.execute("INSERT INTO old_results VALUES (100)")
    else:
        initialize_database(path)
        with sqlite3.connect(path) as conn:
            if kind == "future":
                conn.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}")
            elif kind == "missing_table":
                conn.execute("DROP TABLE credential")
            else:
                conn.execute("ALTER TABLE classroom RENAME COLUMN period TO wrong_name")
    before = path.read_bytes()
    with pytest.raises(DatabaseError):
        initialize_database(path)
    with pytest.raises(DatabaseError):
        Database(path)
    assert path.read_bytes() == before


def test_launch_never_creates_missing_database(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(DatabaseError, match="init-db"):
        build_routes(path)
    assert not path.exists()


def test_demo_seed_idempotent_and_persistent(db):
    assert seed_demo(db)
    assert not seed_demo(db)
    db.close()
    reopened = Database(db.path)
    try:
        with reopened.transaction() as tx:
            assert tx.get(Classroom, DEMO_CLASS_ID).name == "Demo Classroom"
            assert tx.scalar(select(func.count()).select_from(Student)) == 3
            assert tx.scalar(select(func.count()).select_from(Enrollment)) == 3
            assert tx.scalar(select(func.count()).select_from(Principal)) == 0
            assert tx.scalar(select(func.count()).select_from(Credential)) == 0
            assert tx.scalar(select(func.count()).select_from(SessionExecution)) == 0
            tx.get(Classroom, DEMO_CLASS_ID).name = "Edited demo"
        assert not seed_demo(reopened)
        with reopened.transaction() as tx:
            assert tx.get(Classroom, DEMO_CLASS_ID).name == "Edited demo"
    finally:
        reopened.close()


def test_foreign_keys_and_atomic_rollback(db):
    with pytest.raises(IntegrityError):
        with db.transaction() as tx:
            assert tx.execute(text("PRAGMA foreign_keys")).scalar() == 1
            tx.add(Classroom(id="new", name="Test"))
            tx.flush()
            tx.add(Enrollment(classroom_id="new", student_id="missing"))
    with db.transaction() as tx:
        assert tx.get(Classroom, "new") is None


def test_duplicate_enrollment_rejected(db):
    seed_demo(db)
    with db.transaction() as tx:
        classroom_id, student_id = tx.execute(
            select(Enrollment.classroom_id, Enrollment.student_id)
        ).first()
    with pytest.raises(IntegrityError):
        with db.transaction() as tx:
            tx.add(Enrollment(classroom_id=classroom_id, student_id=student_id))


def test_single_admin_and_optional_student_identity(db):
    seed_demo(db)
    with db.transaction() as tx:
        tx.add(Principal(id="teacher", role="ADMIN"))
        student_id = tx.scalars(select(Student.id)).first()
        tx.add(Principal(id="student-login", role="STUDENT", student_id=student_id))
    for principal in [
        Principal(role="ADMIN"),
        Principal(role="ADMIN", student_id=student_id),
        Principal(role="STUDENT"),
        Principal(role="STUDENT", student_id=student_id),
        Principal(role="UNKNOWN"),
    ]:
        with pytest.raises(IntegrityError):
            with db.transaction() as tx:
                tx.add(principal)


def _make_execution(db, mode=ExecutionMode.LIVE):
    seed_demo(db)
    with db.transaction() as tx:
        tx.add(SessionPlan(id="plan", name="Sample", classroom_id=DEMO_CLASS_ID))
        tx.flush()
        tx.add(PlanRevision(id="rev", plan_id="plan", number=1, config_json={"team_count": 2}))
        tx.flush()
        tx.add(PlannedActivity(
            plan_revision_id="rev", position=1, activity_key="synthetic",
            module_version="0.1", config_json={"board": [1, 2, 3]},
        ))
        tx.add(SessionExecution(id="session", plan_revision_id="rev", mode=mode))
        tx.flush()
        tx.add(ActivityExecution(
            id="activity", session_id="session", position=1, activity_key="synthetic",
            module_version="0.1", config_json={"board": [1, 2, 3]},
            state_json={"players": {"one": {"position": 0}}, "rolls": []},
        ))


def test_json_config_and_state_round_trip(db):
    _make_execution(db, ExecutionMode.MOCK)
    with db.transaction() as tx:
        activity = tx.get(ActivityExecution, "activity")
        assert activity.state_json["players"]["one"]["position"] == 0
        activity.state_json = {"players": {"one": {"position": 2}}, "rolls": [2]}
        activity.revision += 1
    db.close()
    reopened = Database(db.path)
    try:
        with reopened.transaction() as tx:
            activity = tx.get(ActivityExecution, "activity")
            assert activity.state_json == {"players": {"one": {"position": 2}}, "rolls": [2]}
            assert activity.config_json == {"board": [1, 2, 3]}
            assert activity.state_schema_version == 1
            assert activity.revision == 1
            execution = tx.get(SessionExecution, "session")
            assert execution.mode == ExecutionMode.MOCK
            assert execution.state == SessionState.RECONFIGURE
            assert tx.get(PlanRevision, "rev").config_json == {"team_count": 2}
    finally:
        reopened.close()


@pytest.mark.parametrize("invalid", [[], "not-an-object", None, {"nan": float("nan")}])
def test_activity_state_must_be_valid_json_object(db, invalid):
    _make_execution(db)
    with pytest.raises((IntegrityError, StatementError)):
        with db.transaction() as tx:
            tx.get(ActivityExecution, "activity").state_json = invalid
    with db.transaction() as tx:
        assert tx.get(ActivityExecution, "activity").state_json["rolls"] == []


def test_only_one_unfinished_session(db):
    _make_execution(db)
    with pytest.raises(IntegrityError):
        with db.transaction() as tx:
            tx.add(SessionExecution(plan_revision_id="rev", mode=ExecutionMode.MOCK))
    with db.transaction() as tx:
        tx.get(SessionExecution, "session").state = SessionState.ENDED
        tx.flush()
        tx.add(SessionExecution(plan_revision_id="rev", mode=ExecutionMode.MOCK))


def test_only_one_active_activity_per_session(db):
    _make_execution(db)
    with db.transaction() as tx:
        tx.get(ActivityExecution, "activity").state = ActivityState.ACTIVE
    with pytest.raises(IntegrityError):
        with db.transaction() as tx:
            tx.add(ActivityExecution(
                session_id="session", position=2, activity_key="another",
                module_version="0.1", state=ActivityState.ACTIVE,
            ))


def test_route_shells_are_distinct_and_do_not_expose_students(db):
    import panel as pn

    seed_demo(db)
    before = db.path.read_bytes()
    routes = build_routes(db.path)
    assert set(routes) == {"admin", "live", "student"}
    for route, factory in routes.items():
        first, second = factory(), factory()
        assert first is not second
        assert first[0] is not second[0]
        copy = " ".join(str(p.object) for p in first.select(pn.pane.Markdown))
        assert "Foundation ready" in copy
        assert "Demo Student" not in copy
        assert "Demo Classroom" not in copy
        assert route.title() in copy
        assert not first.select(pn.widgets.Button)
    tabs = routes["admin"]().select(pn.Tabs)
    assert len(tabs) == 1
    assert len(tabs[0]) == 4
    assert db.path.read_bytes() == before


def test_cli_init_seed_and_reject_legacy(tmp_path):
    root = Path(__file__).resolve().parents[1]
    path = tmp_path / "cli.db"

    def cli(*args):
        return subprocess.run(
            [sys.executable, "-m", "fundo", *args, "--db", str(path)],
            cwd=root, capture_output=True, text=True, timeout=20,
        )

    assert cli("seed-demo").returncode != 0
    assert not path.exists()
    assert cli("init-db").returncode == 0
    assert cli("init-db").returncode == 0
    assert cli("seed-demo").returncode == 0
    assert cli("seed-demo").returncode == 0
    assert verify_database(path) == SCHEMA_VERSION
    legacy = tmp_path / "legacy.db"
    legacy.touch()
    failed = subprocess.run(
        [sys.executable, "-m", "fundo", "init-db", "--db", str(legacy)],
        cwd=root, capture_output=True, text=True, timeout=20,
    )
    assert failed.returncode != 0
    assert "Not a Fun-Do database" in failed.stderr
    assert legacy.read_bytes() == b""
