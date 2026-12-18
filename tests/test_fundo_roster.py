"""M8.2b roster and explicit v1 upgrade acceptance, with synthetic data only."""
import io
import sqlite3

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import dialect
from sqlalchemy.schema import CreateIndex, CreateTable

from fundo.database.models import Base, Classroom, Credential, Enrollment, PlanRevision, Principal, SessionExecution, SessionPlan, Student
from fundo.database.store import APPLICATION_ID, SCHEMA_VERSION, Database, DatabaseError, initialize_database, verify_database
from fundo.database.upgrade import upgrade_database
from fundo.services.audit import AuditService
from fundo.services.auth import AuthService, AuthenticationError, hash_password, set_admin_password
from fundo.services.connections import ConnectionRegistry, Surface
from fundo.services.roster import RosterError, RosterService
from fundo.services.roster_import import RosterImportError, parse_roster
from fundo.ui.roster import RosterPanel


@pytest.fixture
def runtime(tmp_path):
    path = tmp_path / "roster.db"
    initialize_database(path)
    db = Database(path)
    set_admin_password(db, "test-password")
    auth = AuthService(db)
    connections = ConnectionRegistry(auth)
    grant = auth.authenticate_admin("test-password")[1]
    cid = connections.open(Surface.ADMIN, grant).id
    second = connections.open(Surface.ADMIN, grant).id
    audit = AuditService(tmp_path / "audit")
    try:
        yield db, RosterService(db, connections, audit), cid, second, connections, audit
    finally:
        db.close()


def enroll(svc, cid, c, st):
    return svc.set_enrollment(cid, c.id, st.id, True, None)


def _v1(path):
    """Build the accepted v1 table/index layout (student had three columns)."""
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        from fundo.database.content_constraints import CONTENT_TABLES
        for table in Base.metadata.sorted_tables:
            if table.name in CONTENT_TABLES:
                continue
            if table.name == "student":
                conn.execute("CREATE TABLE student (id VARCHAR(36) PRIMARY KEY NOT NULL, "
                             "display_name VARCHAR(200) NOT NULL, archived BOOLEAN NOT NULL, "
                             "CHECK(length(trim(display_name)) > 0))")
            else:
                conn.execute(str(CreateTable(table).compile(dialect=dialect())))
                for index in table.indexes:
                    conn.execute(str(CreateIndex(index).compile(dialect=dialect())))
        conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
        conn.execute("PRAGMA user_version=1")
        conn.execute("INSERT INTO student VALUES ('student1','Historical Student',0)")
        conn.execute("INSERT INTO classroom VALUES ('class1','Historical Classroom','1',0)")
        conn.execute("INSERT INTO enrollment VALUES ('class1','student1',1)")
        conn.execute("INSERT INTO principal VALUES ('teacher','ADMIN',NULL,1)")
        conn.execute("INSERT INTO credential VALUES ('teacher',?,'2026-12-17')", (hash_password("test-password"),))


def test_explicit_upgrade_keeps_records_and_auth(tmp_path):
    path = tmp_path / "old.db"
    _v1(path)
    with pytest.raises(DatabaseError, match="upgrade-db"):
        Database(path)
    backup = upgrade_database(path)
    assert backup.is_file() and verify_database(path) == SCHEMA_VERSION
    with sqlite3.connect(backup) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 1
        assert con.execute("SELECT display_name FROM student").fetchone() == ("Historical Student",)
    db = Database(path)
    try:
        assert AuthService(db).authenticate_admin("test-password")[1].principal_id == "teacher"
        with db.transaction() as tx:
            assert tx.get(Student, "student1").external_id is None
            assert tx.get(Enrollment, ("class1", "student1")).active
        assert upgrade_database(path) is None
    finally:
        db.close()


def test_upgrade_refuses_unknown_and_existing_backup(tmp_path):
    legacy = tmp_path / "legacy.db"
    with sqlite3.connect(legacy) as con:
        con.execute("CREATE TABLE game (id INTEGER)")
    before = legacy.read_bytes()
    with pytest.raises(DatabaseError, match="Not a Fun-Do"):
        upgrade_database(legacy)
    assert legacy.read_bytes() == before
    path = tmp_path / "v1.db"
    _v1(path)
    backup = path.with_name(path.name + ".v1.bak")
    backup.write_bytes(b"keep")
    with pytest.raises(DatabaseError, match="Upgrade failed"):
        upgrade_database(path)
    assert backup.read_bytes() == b"keep"
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_upgrade_cli(tmp_path, capsys):
    from fundo.__main__ import main
    path = tmp_path / "v1.db"
    _v1(path)
    args = ["upgrade-db", "--db", str(path), "--audit-dir", str(tmp_path / "audit")]
    assert main(args) == 0 and "Backup" in capsys.readouterr().out
    assert main(args) == 0 and "already" in capsys.readouterr().out


def test_classroom_crud_archive_restore_and_stale(runtime):
    db, svc, cid, second, _, audit = runtime
    cls = svc.create_classroom(cid, " APPC ", "1")
    assert cls.name == "APPC"
    with pytest.raises(RosterError, match="already"):
        svc.create_classroom(cid, "appc", "1")
    changed = svc.edit_classroom(second, cls, "AP Precalculus", "2")
    with pytest.raises(RosterError, match="changed"):
        svc.set_classroom_archived(cid, cls, True)
    archived = svc.set_classroom_archived(cid, changed, True)
    assert archived.archived
    restored = svc.set_classroom_archived(cid, archived, False)
    assert not restored.archived
    assert svc.snapshot(cid).classrooms == (restored,)
    records = audit.store.read_archive(audit.store.list_archives()[0]).records
    assert [r["event_type"] for r in records] == ["roster.classroom_created", "roster.classroom_edited",
                                                "roster.classroom_archived", "roster.classroom_restored"]


def test_student_profiles_duplicate_external_and_enrollment(runtime):
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    a = svc.create_student(cid, "Alex A", external_id="001", first_name="Alex")
    b = svc.create_student(cid, "Alex A")
    with pytest.raises(RosterError, match="External ID"):
        svc.create_student(cid, "Duplicate", external_id="001")
    first = enroll(svc, cid, c, a)
    with pytest.raises(RosterError, match="display name"):
        enroll(svc, cid, c, b)
    b = svc.edit_student(cid, b, "Alex B")
    second = enroll(svc, cid, c, b)
    with pytest.raises(RosterError, match="display name"):
        svc.edit_student(cid, b, "alex a")
    inactive = svc.set_enrollment(cid, c.id, a.id, False, first)
    assert not inactive.active
    assert svc.set_enrollment(cid, c.id, a.id, True, inactive).active
    with pytest.raises(RosterError, match="changed"):
        svc.set_enrollment(cid, c.id, a.id, False, inactive)
    assert second.active


def test_student_archive_deactivates_membership_and_login(runtime):
    db, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    a = svc.create_student(cid, "Alex")
    enroll(svc, cid, c, a)
    with db.transaction() as tx:
        tx.add(Principal(id="student-principal", role="STUDENT", student_id=a.id))
    archived = svc.set_student_archived(cid, a, True)
    assert archived.archived and not svc.snapshot(cid).enrollments[0].active
    restored = svc.set_student_archived(cid, archived, False)
    assert not restored.archived and not svc.snapshot(cid).enrollments[0].active
    with db.transaction() as tx:
        assert not tx.get(Principal, "student-principal").active


def test_class_archive_preserves_membership(runtime):
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    a = svc.create_student(cid, "Alex")
    e = enroll(svc, cid, c, a)
    archived = svc.set_classroom_archived(cid, c, True)
    with pytest.raises(RosterError):
        svc.set_enrollment(cid, c.id, a.id, False, e)
    svc.set_classroom_archived(cid, archived, False)
    assert svc.snapshot(cid).enrollments == (e,)


def test_authorization_and_unfinished_execution_lock(runtime):
    db, svc, cid, _, connections, _ = runtime
    public = connections.open(Surface.LIVE).id
    with pytest.raises(AuthenticationError):
        svc.snapshot(public)
    with pytest.raises(AuthenticationError):
        svc.create_classroom(public, "Unauthorized")
    c = svc.create_classroom(cid, "Math")
    with db.transaction() as tx:
        tx.add(SessionPlan(id="plan", classroom_id=c.id, name="Plan"))
        tx.flush()
        tx.add(PlanRevision(id="rev", plan_id="plan", number=1))
        tx.flush()
        tx.add(SessionExecution(plan_revision_id="rev", mode="MOCK"))
    with pytest.raises(RosterError, match="locked"):
        svc.create_student(cid, "Alex")
    assert not svc.snapshot(cid).students
    connections.close(cid)
    with pytest.raises(AuthenticationError):
        svc.snapshot(cid)


def rows(content):
    return parse_roster(content.encode(), filename="roster.csv")


def test_import_preview_commit_and_idempotent_reimport(runtime):
    _, svc, cid, _, _, audit = runtime
    c = svc.create_classroom(cid, "APPC")
    source = rows("display_name,external_id,first_name,last_name\nAlex,001,Alex,Example\nBlair,,,\n")
    preview = svc.preview_import(cid, c.id, source)
    assert preview.can_commit and not svc.snapshot(cid).students
    with pytest.raises(RosterError, match="Confirm"):
        svc.commit_import(cid, preview)
    assert svc.commit_import(cid, preview, confirmed=True) == {"CREATE": 2}
    before = svc.snapshot(cid)
    preview = svc.preview_import(cid, c.id, source)
    assert svc.commit_import(cid, preview, confirmed=True) == {"UNCHANGED": 2}
    assert svc.snapshot(cid) == before
    events = audit.store.read_archive(audit.store.list_archives()[0]).records
    import_events = [r for r in events if r["event_type"] in ("roster.student_created", "roster.enrollment_changed")]
    assert len(import_events) == 4 and len({r["correlation_id"] for r in import_events}) == 1


def test_import_stale_and_duplicate_names(runtime):
    _, svc, cid, second, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    preview = svc.preview_import(cid, c.id, rows("display_name,external_id\nAlex,001\n"))
    svc.create_student(second, "Alex", external_id="001")
    with pytest.raises(RosterError, match="changed"):
        svc.commit_import(cid, preview, confirmed=True)
    bad = svc.preview_import(cid, c.id, rows("display_name\nBlair\nBlair\n"))
    assert not bad.can_commit
    with pytest.raises(RosterError):
        svc.commit_import(cid, bad, confirmed=True)
    assert len(svc.snapshot(cid).students) == 1


def test_import_existing_profile_retained_and_reactivate(runtime):
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    st = svc.create_student(cid, "Alex", external_id="001")
    old = enroll(svc, cid, c, st)
    svc.set_enrollment(cid, c.id, st.id, False, old)
    p = svc.preview_import(cid, c.id, rows("display_name,external_id\nDifferent,001\n"))
    assert p.rows[0].action == "REACTIVATE" and p.rows[0].warning
    svc.commit_import(cid, p, confirmed=True)
    assert svc.snapshot(cid).students == (st,)
    assert svc.snapshot(cid).enrollments[0].active


def test_xlsx_import_and_bad_inputs(runtime):
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Roster"
    sheet.append(["display_name", "external_id"])
    sheet.append(["Alex", "0001"])
    stream = io.BytesIO()
    workbook.save(stream)
    p = svc.preview_import(cid, c.id, parse_roster(stream.getvalue(), filename="roster.xlsx"))
    svc.commit_import(cid, p, confirmed=True)
    assert svc.snapshot(cid).students[0].external_id == "0001"
    with pytest.raises(RosterImportError):
        rows("display_name,external_id\nAlex,x\nBlair,x\n")
    sheet.append(["Blair", "=1+1"])
    stream = io.BytesIO()
    workbook.save(stream)
    with pytest.raises(RosterImportError):
        parse_roster(stream.getvalue(), filename="roster.xlsx")


def test_merge_preserves_source_and_enrollments(runtime):
    db, svc, cid, _, _, audit = runtime
    c1 = svc.create_classroom(cid, "Math", "1")
    c2 = svc.create_classroom(cid, "Math", "2")
    source = svc.create_student(cid, "Alex duplicate", external_id="001")
    target = svc.create_student(cid, "Alex")
    enroll(svc, cid, c1, source)
    enroll(svc, cid, c2, target)
    p = svc.preview_merge(cid, source.id, target.id)
    with pytest.raises(RosterError, match="Confirm"):
        svc.commit_merge(cid, p)
    result = svc.commit_merge(cid, p, confirmed=True)
    assert result.id == target.id and result.external_id == "001"
    with db.transaction() as tx:
        old = tx.get(Student, source.id)
        assert old.archived and old.merged_into_id == target.id and old.external_id is None
        assert not tx.get(Enrollment, (c1.id, source.id)).active
        assert tx.get(Enrollment, (c1.id, target.id)).active
        assert tx.get(Enrollment, (c2.id, target.id)).active
    assert len(svc.snapshot(cid).students) == 2
    merged = next(s for s in svc.snapshot(cid).students if s.id == source.id)
    with pytest.raises(RosterError, match="cannot be restored"):
        svc.set_student_archived(cid, merged, False)
    assert any(r["event_type"] == "roster.student_merged" for r in audit.store.read_archive(audit.store.list_archives()[0]).records)


def test_merge_refuses_conflicting_external_id_and_stale(runtime):
    _, svc, cid, other, _, _ = runtime
    a = svc.create_student(cid, "Alex", external_id="1")
    b = svc.create_student(cid, "Duplicate", external_id="2")
    with pytest.raises(RosterError, match="Conflicting"):
        svc.preview_merge(cid, a.id, b.id)
    b = svc.edit_student(cid, b, "Duplicate")
    p = svc.preview_merge(cid, a.id, b.id)
    svc.edit_student(other, b, "Revised")
    with pytest.raises(RosterError, match="changed"):
        svc.commit_merge(cid, p, confirmed=True)


def test_ui_workflows(runtime):
    _, svc, cid, _, _, _ = runtime
    ui = RosterPanel(svc, cid)
    assert len(ui.tabs) == 5
    ui.new_class_name.value = "Math"
    ui.create_class()
    ui.new_student_fields["display_name"].value = "Alex"
    ui.create_student()
    ui.change_enrollment(True)
    assert "Alex — Active" in ui.en_list.value
    ui.en_confirm.value = True
    ui.change_enrollment(False)
    assert "Alex — Inactive" in ui.en_list.value
    ui.new_student_fields["display_name"].value = "Duplicate"
    ui.create_student()
    ui.merge_source.value = ui.student_choice.value
    ui.merge_target.value = next(r.id for r in svc.snapshot(cid).students if r.display_name == "Alex")
    ui.preview_merge_students()
    assert ui.merge_commit.disabled
    ui.merge_confirm.value = True
    assert not ui.merge_commit.disabled
    ui.commit_merge()
    assert "Students merged" in ui.message.object


def test_audit_failure_does_not_rollback(runtime, tmp_path):
    db, _, cid, _, connections, _ = runtime
    bad = tmp_path / "bad"
    bad.write_text("unchanged")
    audit = AuditService(bad)
    svc = RosterService(db, connections, audit)
    assert svc.create_student(cid, "Alex").display_name == "Alex"
    assert audit.failure_count == 1 and len(svc.snapshot(cid).students) == 1


def test_import_refuses_unmatched_external_id_for_inactive_name(runtime):
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    st = svc.create_student(cid, "Alex")
    e = enroll(svc, cid, c, st)
    svc.set_enrollment(cid, c.id, st.id, False, e)
    preview = svc.preview_import(cid, c.id, rows("display_name,external_id\nAlex,001\n"))
    assert not preview.can_commit and "missing external ID" in preview.rows[0].error


def test_shell_roster_navigation_and_revoked_access(runtime):
    import panel as pn
    from fundo.services.foundation import get_foundation_status
    from fundo.ui.shells import admin_shell
    db, svc, cid, _, connections, audit = runtime
    shell = admin_shell(get_foundation_status(db.path), authenticated=True, connection_id=cid,
                        audit=audit, roster=svc, authorize=lambda: connections.require_admin(cid))
    nav = shell.select(pn.Accordion)[0]
    button = next(w for w in nav.objects[0].select(pn.widgets.Button) if w.name == "Roster management")
    button.clicks += 1
    assert len(shell.select(pn.Tabs)[0]) == 5
    back = next(w for w in shell.select(pn.widgets.Button) if w.name == "Back to classroom")
    back.clicks += 1
    assert len(shell.select(pn.Tabs)[0]) == 4
    ui = RosterPanel(svc, cid)
    connections.close(cid)
    ui.refresh_button.clicks += 1
    assert "Admin access ended" in ui.message.object


def test_ui_import_preview_invalidated(runtime):
    _, svc, cid, _, _, _ = runtime
    svc.create_classroom(cid, "Math")
    ui = RosterPanel(svc, cid)
    ui.upload.filename = "roster.csv"
    ui.upload.value = b"display_name,external_id\nAlex,001\n"
    ui.preview_import_file()
    assert "CREATE" in ui.import_text.value
    ui.import_confirm.value = True
    assert not ui.import_commit.disabled
    ui.upload.value = b"display_name\nDifferent\n"
    assert ui.import_preview is None and ui.import_commit.disabled
    ui.preview_import_file()
    ui.import_confirm.value = True
    ui.commit_import()
    assert svc.snapshot(cid).students[0].display_name == "Different"


def test_fixed_archive_restore_buttons(runtime):
    """Panel 1.5/Param 2.5 makes name immutable; visibility and actions can change."""
    _, svc, cid, _, _, _ = runtime
    c = svc.create_classroom(cid, "Math")
    s = svc.create_student(cid, "Alex")
    ui = RosterPanel(svc, cid)
    for record, prefix, directory in ((c, "class", "classrooms"), (s, "student", "students")):
        choice = getattr(ui, prefix + "_choice")
        show_archived = getattr(ui, prefix + "_show_archived")
        confirm = getattr(ui, prefix + "_confirm")
        archive = getattr(ui, prefix + "_archive")
        restore = getattr(ui, prefix + "_restore")
        assert archive.visible and not archive.disabled
        assert not restore.visible and restore.disabled
        choice.value = record.id
        # Confirmation is required and an invisible restore cannot toggle active state.
        archive.clicks += 1
        assert not getattr(svc.snapshot(cid), directory)[0].archived
        confirm.value = True
        restore.clicks += 1
        assert not getattr(svc.snapshot(cid), directory)[0].archived
        archive.clicks += 1
        assert getattr(svc.snapshot(cid), directory)[0].archived
        show_archived.value = True
        choice.value = record.id
        assert not archive.visible and archive.disabled
        assert restore.visible and not restore.disabled
        confirm.value = True
        archive.clicks += 1
        assert getattr(svc.snapshot(cid), directory)[0].archived
        restore.clicks += 1
        assert not getattr(svc.snapshot(cid), directory)[0].archived
        assert archive.visible and not restore.visible
