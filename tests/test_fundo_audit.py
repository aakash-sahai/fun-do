"""M8.1c append-only audit service, archive viewer and noncritical failures."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
import sqlite3

import panel as pn
import pytest

from fundo.__main__ import main
from fundo.core.types import ExecutionMode
from fundo.database.store import Database, initialize_database
from fundo.services.audit import (
    AuditError, AuditService, AuditStore, SessionAuditTarget, audit_directory, make_event,
)
from fundo.services.auth import AuthService, AuthenticationError, set_admin_password
from fundo.services.foundation import get_foundation_status
from fundo.ui.audit_viewer import build_audit_viewer
from fundo.ui.shells import admin_shell


def session(mode=ExecutionMode.LIVE, identifier="e-123"):
    return SessionAuditTarget(identifier, date(2026, 12, 17), "APPC / Period 2",
                              "Unit 6: Intro", mode)


def test_session_files_stable_and_separate(tmp_path):
    service = AuditService(tmp_path)
    live = session()
    mock = session(ExecutionMode.MOCK, "e-456")
    before = datetime(2026, 12, 17, 23, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 18, 0, 1, tzinfo=timezone.utc)
    assert live.filename == "2026-12-17_APPC-Period-2_Unit-6-Intro_LIVE_e-123.jsonl"
    assert service.record("session.started", target=live, now=before, after={"state": "ACTIVE"})
    archive = tmp_path / live.filename
    prefix = archive.read_bytes()
    assert service.record("round.completed", target=live, now=after,
                          actor_role="ADMIN", actor_id="teacher-1", subject_id="student-1",
                          origin="ADMIN_PROXY", activity_id="activity-1", round_id="round-1",
                          attempt_id="attempt-1", correlation_id="command-1",
                          before={"state": "ACTIVE"}, after={"state": "COMPLETED"})
    assert service.record("session.started", target=mock, now=after)
    assert archive.read_bytes().startswith(prefix)
    assert set(service.store.list_archives()) == {live.filename, mock.filename}
    first, second = service.store.read_archive(live.filename).records
    assert first["event_id"] != second["event_id"]
    assert second["schema_version"] == 1
    assert second["timestamp_utc"] == "2026-12-18T00:01:00.000Z"
    assert second["session_id"] == live.session_id and second["mode"] == "LIVE"
    assert second["actor_id"] == "teacher-1" and second["subject_id"] == "student-1"
    assert second["origin"] == "ADMIN_PROXY" and second["correlation_id"] == "command-1"
    assert second["activity_id"] == "activity-1" and second["round_id"] == "round-1"
    assert second["attempt_id"] == "attempt-1"
    assert second["before"] == {"state": "ACTIVE"} and second["after"] == {"state": "COMPLETED"}
    assert service.store.read_archive(mock.filename).records[0]["mode"] == "MOCK"


def test_system_files_utc_and_default_directory(tmp_path):
    assert audit_directory(tmp_path / "fundo.db") == tmp_path / "fundo-audit"
    assert audit_directory(tmp_path / "fundo.db", tmp_path / "external") == tmp_path / "external"
    service = AuditService(tmp_path / "logs")
    assert service.record("system.started", now=datetime(2026, 12, 17, 23, 59, tzinfo=timezone.utc))
    assert service.record("system.stopped", now=datetime(2026, 12, 18, 0, 1, tzinfo=timezone.utc))
    assert service.store.list_archives() == ("2026-12-18_system.jsonl", "2026-12-17_system.jsonl")
    for name in service.store.list_archives():
        event, = service.store.read_archive(name).records
        assert event["session_id"] is None and event["mode"] is None


def test_concurrent_append(tmp_path):
    service = AuditService(tmp_path)
    target = session()
    with ThreadPoolExecutor(max_workers=8) as workers:
        assert all(workers.map(lambda n: service.record("round.changed", target=target, after={"n": n}), range(40)))
    result = service.store.read_archive(target.filename)
    assert result.valid_count == 40 and result.invalid_count == 0
    assert {r["after"]["n"] for r in result.records} == set(range(40))
    assert len({r["event_id"] for r in result.records}) == 40


def test_read_only_bounded_and_malformed(tmp_path):
    service = AuditService(tmp_path)
    target = session()
    for n in range(5):
        assert service.record("round.changed", target=target, after={"n": n})
    archive = tmp_path / target.filename
    with archive.open("ab") as stream:
        stream.write(b'not JSON\n' + b'x' * 100000 + b'\n[1,2]\n{"torn":')
    prefix = archive.read_bytes()
    assert service.record("round.changed", target=target, after={"n": 5})
    original = archive.read_bytes()
    assert original.startswith(prefix + b"\n")
    (tmp_path / "skip.txt").write_text("skip")
    assert service.store.list_archives() == (target.filename,)
    result = service.store.read_archive(target.filename, limit=2)
    assert result.valid_count == 6 and result.invalid_count == 4
    assert [r["after"]["n"] for r in result.records] == [4, 5]
    assert archive.read_bytes() == original


def test_empty_folder_reads_do_not_create_it(tmp_path):
    store = AuditStore(tmp_path / "missing")
    assert store.list_archives() == ()
    with pytest.raises(FileNotFoundError):
        store.read_archive("test.jsonl")
    assert not store.directory.exists()


def test_reject_paths_and_symlinks(tmp_path):
    store = AuditStore(tmp_path)
    for name in ("../outside.jsonl", "other/file.jsonl", "other\\file.jsonl", "file.txt"):
        with pytest.raises(AuditError):
            store.read_archive(name)
    with pytest.raises(ValueError):
        session(identifier="../oops")
    outsider = tmp_path / "original.txt"
    outsider.write_text("untouched")
    target = session()
    try:
        (tmp_path / target.filename).symlink_to(outsider)
    except OSError:
        pytest.skip("Symlinks unavailable")
    assert store.list_archives() == ()
    with pytest.raises(AuditError):
        store.read_archive(target.filename)
    with pytest.raises(AuditError):
        store.append(make_event("session.started", target=target), target)
    assert outsider.read_text() == "untouched"


@pytest.mark.parametrize("fields", [
    {"after": {"nested": [{"Password_Hash": "secret"}]}},
    {"after": {"n": float("nan")}},
    {"after": {"text": "x" * 70000}},
    {"actor_role": "ADMIN", "origin": "ADMIN_PROXY"},
    {"round_id": "round-1"},
])
def test_reject_invalid_events_noncritical(tmp_path, fields):
    service = AuditService(tmp_path)
    assert not service.record("round.changed", **fields)
    assert service.failure_count == 1
    assert service.store.list_archives() == ()


def test_audit_failure_does_not_rollback_credentials(tmp_path):
    path = tmp_path / "fundo.db"
    initialize_database(path)
    bad = tmp_path / "regular-file"
    bad.write_text("unchanged")
    audit = AuditService(bad)
    db = Database(path)
    try:
        principal = set_admin_password(db, "test-password", audit=audit)
        auth = AuthService(db, audit=audit)
        assert auth.authenticate_admin("test-password")[1].principal_id == principal
        assert audit.failure_count == 2
        assert bad.read_text() == "unchanged"
    finally:
        db.close()


def test_auth_events_exclude_secrets_and_reads(tmp_path):
    path = tmp_path / "fundo.db"
    initialize_database(path)
    db = Database(path)
    audit = AuditService(tmp_path / "logs")
    try:
        principal = set_admin_password(db, "test-password", audit=audit)
        auth = AuthService(db, audit=audit)
        with pytest.raises(AuthenticationError):
            auth.authenticate_admin("wrong-password")
        token, grant = auth.authenticate_admin("test-password")
        assert auth.is_configured()
        for _ in range(10):
            assert auth.resolve_token(token) == grant
        auth.revoke(grant.id, reason="logout")
        auth.revoke(grant.id)
        assert auth.resolve_token(token) is None
        set_admin_password(db, "new-password", reset=True, audit=audit)
        records = [r for f in audit.store.list_archives() for r in audit.store.read_archive(f).records]
        assert [r["event_type"] for r in records] == [
            "auth.password_configured", "auth.login_rejected", "auth.login_succeeded",
            "auth.grant_revoked", "auth.password_reset",
        ]
        assert records[2]["actor_id"] == principal
        raw = json.dumps(records)
        for secret in ("test-password", "wrong-password", "new-password", token, grant.id):
            assert secret not in raw
    finally:
        db.close()


def test_cli_records_only_actual_db_changes(tmp_path):
    db = tmp_path / "fundo.db"
    folder = tmp_path / "external"
    args = ["--db", str(db), "--audit-dir", str(folder)]
    for name in ("init-db", "init-db", "seed-demo", "seed-demo"):
        assert main([name, *args]) == 0
    store = AuditStore(folder)
    assert [r["event_type"] for f in store.list_archives() for r in store.read_archive(f).records] == [
        "database.initialized", "demo.seeded",
    ]
    with sqlite3.connect(db) as con:
        assert not any("audit" in row[0].lower() for row in con.execute("select name from sqlite_master where type='table'"))


def test_viewer_guard_and_read_only(tmp_path):
    service = AuditService(tmp_path)
    target = session()
    service.record("session.started", target=target)
    archive = tmp_path / target.filename
    original = archive.read_bytes()
    active = [True]

    def authorize():
        if not active[0]:
            raise AuthenticationError("Revoked")

    viewer = build_audit_viewer(service.store, authorize)
    raw = viewer.select(pn.widgets.TextAreaInput)[0]
    assert raw.disabled and "session.started" in raw.value
    service.record("session.ended", target=target)
    full = archive.read_bytes()
    assert full.startswith(original)
    refresh = viewer.select(pn.widgets.Button)[0]
    refresh.clicks += 1
    assert "session.ended" in raw.value
    assert archive.read_bytes() == full
    active[0] = False
    refresh.clicks += 1
    assert raw.value == "" and refresh.disabled


def test_admin_archive_navigation(tmp_path):
    db = tmp_path / "fundo.db"
    initialize_database(db)
    status = get_foundation_status(db)
    service = AuditService(tmp_path / "logs")
    service.record("system.started")
    shell = admin_shell(status, authenticated=True, connection_id="abc12345",
                        audit=service, authorize=lambda: None)
    navigation = shell.select(pn.Accordion)[0]
    navigation.active = [1]
    open_archive = next(b for b in navigation.objects[1].select(pn.widgets.Button) if b.name == "Audit archive")
    open_archive.clicks += 1
    assert "system.started" in shell.select(pn.widgets.TextAreaInput)[0].value
    back = next(b for b in shell.select(pn.widgets.Button) if b.name == "Back to classroom")
    back.clicks += 1
    assert not shell.select(pn.widgets.TextAreaInput)
    assert len(shell.select(pn.Tabs)) == 1
