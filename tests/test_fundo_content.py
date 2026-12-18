"""M8.2c catalog, audience projections, immutable versions and UI integration."""
from io import BytesIO
import json
import sqlite3
import pytest
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from fundo.challenges.shared import register_shared_challenges
from fundo.core.contracts import Audience, ChallengeMetadata, ContractError, ModuleRef, OutcomeStatus
from fundo.core.registry import build_registry
from fundo.database.models import Base, ChallengeItem, ContentAsset, Student
from fundo.database.content_constraints import CONTENT_TABLES
from fundo.database.store import APPLICATION_ID, Database, initialize_database, verify_database
from fundo.database.upgrade import upgrade_database
from fundo.services.audit import AuditService
from fundo.services.auth import AuthService, AuthenticationError, set_admin_password
from fundo.services.connections import ConnectionRegistry, Surface
from fundo.services.challenge_catalog import ChallengeCatalog
from fundo.ui.challenge_catalog import CatalogPanel


@pytest.fixture
def runtime(tmp_path):
    path = tmp_path / "catalog.db"
    initialize_database(path)
    db = Database(path)
    set_admin_password(db, "test-password")
    auth = AuthService(db)
    connections = ConnectionRegistry(auth)
    grant = auth.authenticate_admin("test-password")[1]
    cid = connections.open(Surface.ADMIN, grant).id
    audit = AuditService(tmp_path / "audit")
    svc = ChallengeCatalog(db, build_registry(register_shared_challenges), connections, audit)
    try:
        yield db, svc, cid, audit
    finally:
        db.close()


def meta(kind="mcq", subject="appc", title="Unit circle"):
    return ChallengeMetadata(subject, ModuleRef(kind, "1"), title, ("trig",), 60, 4, 3, 2, 1)


MCQ = {"prompt": "What is sin(0)?", "options": ["0", "1"], "correct_index": 0, "exemplar": "EXEMPLAR_SECRET"}


def image(color):
    file = BytesIO()
    Image.new("RGB", (40, 30), color).save(file, format="PNG")
    return file.getvalue()


def current(svc, cid, bank, version):
    banks, versions = svc.snapshot(cid)
    return next(b for b in banks if b.id == bank.id), next(v for v in versions if v.id == version.id)


def create_item(svc, cid):
    bank, version = svc.create_bank(cid, "Trigonometry")
    item = svc.save_item(cid, version, meta(), MCQ)
    bank, version = current(svc, cid, bank, version)
    return bank, version, item


def test_shared_types_and_outcome(runtime):
    _, svc, _, _ = runtime
    registry = svc.registry
    assert len(registry.catalog()["subjects"]) == len(registry.catalog()["types"]) == 3
    assert registry.challenge("appc", ModuleRef("mcq", "1")) is registry.challenge("calcbc", ModuleRef("mcq", "1"))
    assert registry.evaluate(meta(), MCQ, {"choice_index": 0}).status == OutcomeStatus.CORRECT
    assert registry.evaluate(meta(), MCQ, {"choice_index": 1}).status == OutcomeStatus.INCORRECT
    assert registry.evaluate(meta("frq"), {"prompt": "Explain"}, {}).status == OutcomeStatus.UNASSESSED


@pytest.mark.parametrize("bad", [{"prompt": ""}, {"options": ["a"]}, {"options": ["a", "A"]}, {"correct_index": 9}, {"correct_index": True}, {"unknown": 1}])
def test_invalid_mcq_atomic(runtime, bad):
    _, svc, cid, _ = runtime
    bank, version = svc.create_bank(cid, "Bank")
    with pytest.raises(ContractError):
        svc.save_item(cid, version, meta(), MCQ | bad)
    assert svc.items(cid, version.id) == ()
    assert current(svc, cid, bank, version) == (bank, version)


def test_mixed_images_and_public_projections(runtime):
    db, svc, cid, audit = runtime
    bank, version, item = create_item(svc, cid)
    second = svc.save_item(cid, version, meta("frq", "calcbc", "Integral"), {"prompt": "", "exemplar": "secret"},
                           {"question_image": image("white"), "exemplar_image": image("black")})
    teacher_meta, teacher = svc.preview(cid, version.id, second.id, Audience.ADMIN)
    assert teacher_meta.subject == "calcbc" and "exemplar_image_data" in teacher
    for audience in (Audience.LIVE, Audience.STUDENT):
        _, public = svc.preview(cid, version.id, second.id, audience)
        assert "question_image_data" in public and "exemplar_image_data" not in public and "exemplar" not in public
        _, mcq = svc.preview(cid, version.id, item.id, audience)
        assert "correct_index" not in mcq and "exemplar" not in mcq
        rendered = svc.registry.challenge(teacher_meta.subject, teacher_meta.type_ref).views.renderer(public).object
        assert "border:8px solid #fff" in rendered and "secret" not in rendered
    with db.transaction() as tx:
        assert len(list(tx.scalars(select(ContentAsset)))) == 2
    assert audit.failure_count == 0


def test_invalid_image_and_missing_reference_roll_back(runtime):
    db, svc, cid, _ = runtime
    bank, version = svc.create_bank(cid, "Bank")
    with pytest.raises(ContractError):
        svc.save_item(cid, version, meta(), MCQ, {"question_image": b"not png"})
    with pytest.raises(ContractError):
        svc.save_item(cid, version, meta(), MCQ | {"question_image": "a"*64})
    assert not svc.items(cid, version.id)
    with db.transaction() as tx:
        assert not list(tx.scalars(select(ContentAsset)))


def test_publish_immutable_clone_and_activation(runtime):
    db, svc, cid, audit = runtime
    bank, version, item = create_item(svc, cid)
    published = svc.publish(cid, version, bank)
    bank, published = current(svc, cid, bank, published)
    assert published.state == "PUBLISHED" and published.active
    with pytest.raises(ContractError, match="immutable"):
        svc.save_item(cid, published, meta(), MCQ, item_id=item.id)
    with pytest.raises(IntegrityError):
        with db.transaction() as tx:
            tx.execute(text("UPDATE challenge_item SET position=99 WHERE id=:id"), {"id": item.id})
    draft = svc.create_draft(cid, bank, published.id)
    bank, draft = current(svc, cid, bank, draft)
    copy, = svc.items(cid, draft.id)
    assert copy.id != item.id and copy.payload == item.payload
    svc.save_item(cid, draft, meta(), MCQ | {"prompt": "Changed"}, item_id=copy.id)
    bank, draft = current(svc, cid, bank, draft)
    latest = svc.publish(cid, draft, bank)
    bank, published = current(svc, cid, bank, published)
    assert not published.active and latest.active
    assert svc.items(cid, published.id)[0].payload == item.payload
    assert svc.set_active(cid, published, bank, True).active
    bank, latest = current(svc, cid, bank, latest)
    assert not latest.active
    restored = svc.set_archived(cid, bank, True)
    assert restored.archived
    assert svc.items(cid, published.id)[0].id == item.id
    assert not svc.set_archived(cid, restored, False).archived
    assert audit.failure_count == 0


def test_stale_and_unauthorized(runtime):
    _, svc, cid, _ = runtime
    bank, version = svc.create_bank(cid, "Bank")
    with pytest.raises(ContractError):
        svc.publish(cid, version, bank)
    item = svc.save_item(cid, version, meta(), MCQ)
    with pytest.raises(ContractError, match="changed"):
        svc.save_item(cid, version, meta(), MCQ)
    with pytest.raises(AuthenticationError):
        svc.preview("missing", version.id, item.id, Audience.ADMIN)
    with pytest.raises(AuthenticationError):
        svc.create_bank("missing", "No")


def test_import_roundtrip_confirmation_and_validation(runtime):
    _, svc, cid, _ = runtime
    bank, version, item = create_item(svc, cid)
    svc.save_item(cid, version, meta("prompt", "general", "Discussion"), {"prompt": "Talk"}, {"question_image": image("white")})
    raw = svc.export_package(cid, version.id)
    count = len(svc.snapshot(cid)[0])
    preview = svc.preview_import(cid, raw)
    assert len(preview.titles) == 2 and len(svc.snapshot(cid)[0]) == count
    with pytest.raises(ContractError):
        svc.commit_import(cid, preview, "Copy")
    with pytest.raises(ContractError):
        svc.commit_import(cid, preview, bank.name, True)
    imported, imported_version = svc.commit_import(cid, preview, "Copy", True)
    assert imported_version.state == "DRAFT"
    assert [x.payload for x in svc.items(cid, version.id)] == [x.payload for x in svc.items(cid, imported_version.id)]
    data = json.loads(raw)
    data["assets"] = {}
    with pytest.raises(ContractError):
        svc.preview_import(cid, json.dumps(data).encode())


def test_schema2_upgrade(tmp_path):
    path = tmp_path / "schema2.db"
    from sqlalchemy.schema import CreateTable, CreateIndex
    from sqlalchemy.dialects.sqlite import dialect
    with sqlite3.connect(path) as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in CONTENT_TABLES:
                conn.execute(str(CreateTable(table).compile(dialect=dialect())))
                for index in table.indexes:
                    conn.execute(str(CreateIndex(index).compile(dialect=dialect())))
        conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
        conn.execute("PRAGMA user_version=2")
        conn.execute("INSERT INTO student (id,display_name,archived) VALUES ('s','Historical',0)")
    backup = upgrade_database(path)
    assert backup.name.endswith(".v2.bak") and verify_database(path) == 3
    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    db = Database(path)
    with db.transaction() as tx:
        assert tx.get(Student, "s").display_name == "Historical"
    db.close()


def test_panel_callbacks(runtime):
    _, svc, cid, _ = runtime
    panel = CatalogPanel(svc, cid)
    panel.name.value = "Class bank"
    panel.create.clicks += 1
    assert panel.bank.value and panel.version.value
    panel.subject.value = "appc"
    panel.kind.value = "mcq@1"
    panel.title.value = "Question"
    panel.editor.prompt.value = "Select"
    panel.editor.options.value = "A\nB"
    panel.editor.exemplar.value = "Teacher secret"
    panel.save.clicks += 1
    assert len(panel.items) == 1, panel.notice.object
    panel.audience.value = Audience.LIVE.value
    panel.preview_button.clicks += 1
    assert "Teacher secret" not in panel.preview_slot[1].object
    panel.confirm.value = True
    panel.publish.clicks += 1
    assert panel.save.disabled and panel.versions[panel.version.value].state == "PUBLISHED"
    panel.clone.clicks += 1
    assert panel.versions[panel.version.value].state == "DRAFT"


def test_catalog_navigation(runtime):
    import panel as pn
    from fundo.services.foundation import get_foundation_status
    from fundo.ui.shells import admin_shell
    db, svc, cid, _ = runtime
    shell = admin_shell(get_foundation_status(db.path), authenticated=True, connection_id=cid,
                        registry=svc.registry, content=svc, authorize=lambda: svc.connections.require_admin(cid))
    button = next(w for w in shell.select(pn.Accordion)[0].objects[0].select(pn.widgets.Button) if w.name == "Challenge catalog")
    button.clicks += 1
    assert len(shell.select(pn.Tabs)[0]) == 4
    back = next(w for w in shell.select(pn.widgets.Button) if w.name == "Back to classroom")
    back.clicks += 1
    assert len(shell.select(pn.Tabs)[0]) == 4
    svc.connections.close(cid)
    button.clicks += 1
    assert any("Admin access ended" in str(w.object) for w in shell.select(pn.pane.Markdown))


def test_preview_import_upload_change(runtime):
    _, svc, cid, _ = runtime
    bank, version, _ = create_item(svc, cid)
    ui = CatalogPanel(svc, cid)
    assert ui.import_button.disabled
    ui.upload.value = svc.export_package(cid, version.id)
    ui.inspect_import()
    assert not ui.import_button.disabled
    ui.import_confirm.value = True
    ui.upload.value = b"{}"
    assert ui.import_button.disabled and ui.import_preview is None and not ui.import_confirm.value


def test_content_locked_when_session_unfinished(runtime):
    from fundo.database.models import Classroom, SessionPlan, PlanRevision, SessionExecution
    db, svc, cid, _ = runtime
    with db.transaction() as tx:
        classroom = Classroom(name="Test class", period="1")
        tx.add(classroom)
        tx.flush()
        plan = SessionPlan(classroom_id=classroom.id, name="Test")
        tx.add(plan)
        tx.flush()
        revision = PlanRevision(plan_id=plan.id, number=1, config_json={})
        tx.add(revision)
        tx.flush()
        tx.add(SessionExecution(plan_revision_id=revision.id, mode="MOCK", state="RECONFIGURE"))
    with pytest.raises(ContractError, match="locked"):
        svc.create_bank(cid, "Blocked")
