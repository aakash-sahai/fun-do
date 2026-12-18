"""M8.2a extension proof: synthetic only, never registered in the running app."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import panel as pn
import pytest

from fundo.core.contracts import (
    ActivityDescriptor, ActivityViews, ActorContext, Audience, ChallengeMetadata,
    ChallengeOutcome, ChallengeViews, Command, ContractError, ModuleRef, OutcomeStatus,
    ParticipantScope, StateSnapshot, SubjectDescriptor, TypeDescriptor, ViewContext, json_object,
)
from fundo.core.registry import ModuleRegistry, build_registry
from fundo.core.types import ExecutionMode, Role
from fundo.database.demo import DEMO_CLASS_ID, seed_demo
from fundo.database.models import ActivityExecution, PlanRevision, SessionExecution, SessionPlan
from fundo.database.store import Database, initialize_database
from fundo.services.activity_commands import ActivityCommandService, execution_audit_target
from fundo.services.activity_runtime import (
    RevisionConflict, apply_command, apply_outcome, build_activity_view, initialize_state, project_activity,
)
from fundo.services.audit import AuditService
from fundo.services.auth import AuthService, AuthenticationError, set_admin_password
from fundo.services.connections import ConnectionRegistry, Surface
from fundo.services.foundation import get_foundation_status
from fundo.services.modules import build_module_services
from fundo.ui.shells import admin_shell

ACTIVITY = ModuleRef("synthetic_counter", "1.0")
TYPE = ModuleRef("synthetic_mcq", "1.0")
CONFIG = {"starting_value": 0, "solution": 42}
ACTOR = ActorContext("teacher", Role.ADMIN, "teacher", "DIRECT", ExecutionMode.LIVE)


def view(projection):
    return projection


class SyntheticType:
    descriptor = TypeDescriptor(TYPE, "Synthetic multiple choice")
    views = ChallengeViews(view, view)

    def validate_payload(self, payload):
        if not isinstance(payload.get("prompt"), str) or payload.get("correct") not in ["A", "B"]:
            raise ContractError("Invalid choices.")

    def evaluate(self, payload, response):
        return ChallengeOutcome(OutcomeStatus.CORRECT if payload["correct"] == response.get("choice")
                                else OutcomeStatus.INCORRECT)

    def project(self, payload, context):
        return payload if context.audience in (Audience.ADMIN, Audience.PLANNING, Audience.PREPARATION) else {
            "prompt": payload["prompt"]
        }


class SyntheticActivity:
    descriptor = ActivityDescriptor(ACTIVITY, "Synthetic counter", 1,
                                    tuple(ParticipantScope), (TYPE,))
    views = ActivityViews(view, view, view, view, view)

    def validate_config(self, config):
        if type(config.get("starting_value")) is not int:
            raise ContractError("Invalid start.")

    def initialize(self, config):
        return {"count": config["starting_value"], "teacher_only": config["solution"]}

    def validate_state(self, config, state):
        if type(state.get("count")) is not int or state["count"] < 0:
            raise ContractError("Invalid counter.")

    def handle_command(self, config, state, command, actor):
        if command.kind == "noop":
            return state
        if command.kind == "fail":
            state["count"] += 999
            raise ContractError("Module refused command.")
        if command.kind == "invalid":
            return {"count": -1}
        if command.kind != "increment":
            raise ContractError("Unknown command.")
        state["count"] += command.payload.get("amount", 1)
        return state

    def project(self, config, state, context):
        if context.audience == Audience.ADMIN:
            return state
        return {"count": state["count"]}

    def interpret_outcome(self, config, state, outcome, actor):
        if outcome.status == OutcomeStatus.CORRECT:
            state["count"] += 1
        return state


def register(registry):
    registry.register_type(SyntheticType())
    registry.register_subject(SubjectDescriptor("appc", "AP Precalculus", (TYPE,)))
    registry.register_subject(SubjectDescriptor("calcbc", "AP Calculus BC", (TYPE,)))
    registry.register_activity(SyntheticActivity())


@pytest.fixture
def registry():
    return build_registry(register)


def test_subjects_share_type_and_activity_support(registry):
    a = ChallengeMetadata("appc", TYPE, "A trig prompt", ("trig",), 30, 2, 3, 1, 4)
    b = replace(a, subject="calcbc", title="An integral prompt")
    payload = {"prompt": "Choose A or B", "correct": "A"}
    assert a.qualified_key == "appc.synthetic_mcq"
    assert b.qualified_key == "calcbc.synthetic_mcq"
    assert registry.challenge(a.subject, TYPE) is registry.challenge(b.subject, TYPE)
    for item in (a, b):
        assert registry.validate_challenge(item, payload, activity=ACTIVITY) == payload
        assert registry.evaluate(item, payload, {"choice": "A"}).status == OutcomeStatus.CORRECT
        assert registry.evaluate(item, payload, {"choice": "B"}).status == OutcomeStatus.INCORRECT
        assert registry.build_challenge_view(item, payload, ViewContext(Audience.LIVE)) == {"prompt": payload["prompt"]}
        assert registry.build_challenge_view(item, payload, ViewContext(Audience.PLANNING)) == payload
        assert registry.challenge_view(item, payload, ViewContext(Audience.STUDENT, "student")) == {"prompt": payload["prompt"]}
    assert payload["correct"] == "A"


def test_reject_incompatible_content(registry):
    item = ChallengeMetadata("appc", TYPE, "Prompt")
    with pytest.raises(ContractError):
        registry.validate_challenge(item, {"prompt": 1})
    with pytest.raises(ContractError):
        registry.validate_challenge(replace(item, subject="english"), {"prompt": "P", "correct": "A"})
    with pytest.raises(ContractError):
        registry.challenge("appc", ModuleRef(TYPE.key, "999"))


def test_registration_duplicates_missing_dependencies_and_freeze():
    reg = ModuleRegistry()
    reg.register_activity(SyntheticActivity())
    with pytest.raises(ContractError, match="Duplicate"):
        reg.register_activity(SyntheticActivity())
    with pytest.raises(ContractError, match="missing type"):
        reg.freeze()
    reg.register_type(SyntheticType())
    reg.register_subject(SubjectDescriptor("appc", "APPC", (TYPE,)))
    with pytest.raises(ContractError, match="Duplicate"):
        reg.register_subject(SubjectDescriptor("appc", "APPC2", (TYPE,)))
    reg.freeze()
    with pytest.raises(ContractError, match="frozen"):
        reg.register_subject(SubjectDescriptor("other", "Other", (TYPE,)))
    with pytest.raises(ContractError, match="Unknown"):
        reg.activity(ModuleRef(ACTIVITY.key, "2"))
    with pytest.raises(ContractError, match="Freeze"):
        ModuleRegistry().catalog()


def test_subject_references_missing_version():
    reg = ModuleRegistry()
    reg.register_type(SyntheticType())
    reg.register_subject(SubjectDescriptor("appc", "APPC", (ModuleRef(TYPE.key, "2"),)))
    with pytest.raises(ContractError, match="missing type"):
        reg.freeze()


def test_alternate_module_versions_and_incompatible_activity():
    class AnotherType(SyntheticType):
        descriptor = TypeDescriptor(ModuleRef(TYPE.key, "2.0"), "Other version")

    def add(registry):
        register(registry)
        registry.register_type(AnotherType())
        registry.register_subject(SubjectDescriptor("general", "General", (AnotherType.descriptor.ref,)))

    reg = build_registry(add)
    assert reg.challenge("general", AnotherType.descriptor.ref).descriptor.ref.version == "2.0"
    item = ChallengeMetadata("general", AnotherType.descriptor.ref, "Prompt")
    with pytest.raises(ContractError, match="does not support"):
        reg.validate_challenge(item, {"prompt": "P", "correct": "A"}, ACTIVITY)


def test_registration_requires_full_contract():
    class Incomplete:
        descriptor = SyntheticActivity.descriptor

    with pytest.raises(ContractError, match="required contract"):
        ModuleRegistry().register_activity(Incomplete())


@pytest.mark.parametrize("value", [[], {"nested": {1: "x"}}, {"tuple": (1, 2)}, {"invalid": float("nan")}])
def test_strict_json(value):
    with pytest.raises(ContractError):
        json_object(value)


def test_state_version_revision_and_detached_projections(registry):
    old = initialize_state(registry, ACTIVITY, CONFIG)
    assert old.revision == 0 and old.data["count"] == 0
    restored = StateSnapshot.restore(json.loads(json.dumps(old.serialize())))
    assert restored == old
    new = apply_command(registry, CONFIG, old, Command("increment", 0, {"amount": 2}), ACTOR)
    assert new.revision == 1 and new.data["count"] == 2
    assert old.data["count"] == 0
    with pytest.raises(RevisionConflict):
        apply_command(registry, CONFIG, new, Command("increment", 0), ACTOR)
    with pytest.raises(ContractError, match="Unsupported state schema"):
        project_activity(registry, CONFIG, replace(new, schema_version=2), ViewContext(Audience.ADMIN))
    for audience in Audience:
        ctx = ViewContext(audience, "student" if audience == Audience.STUDENT else None)
        projection = build_activity_view(registry, CONFIG, new, ctx)
        assert projection["count"] == 2
        assert ("teacher_only" in projection) == (audience == Audience.ADMIN)
        projection["count"] = 999
        assert new.data["count"] == 2
    assert apply_command(registry, CONFIG, new, Command("noop", 1), ACTOR) == new


def test_module_failure_does_not_mutate_original(registry):
    old = initialize_state(registry, ACTIVITY, CONFIG)
    for command in ("fail", "invalid"):
        with pytest.raises(ContractError):
            apply_command(registry, CONFIG, old, Command(command, 0), ACTOR)
        assert old.data["count"] == 0


def test_empty_registry_is_production_default(tmp_path):
    path = tmp_path / "db.sqlite"
    initialize_database(path)
    db = Database(path)
    try:
        modules = build_module_services(db, ConnectionRegistry(AuthService(db)), None)
        assert modules.registry.catalog() == {"activities": (), "types": (), "subjects": ()}
    finally:
        db.close()


@pytest.fixture
def runtime(tmp_path, registry):
    path = tmp_path / "db.sqlite"
    initialize_database(path)
    db = Database(path)
    seed_demo(db)
    teacher = set_admin_password(db, "test-password")
    auth = AuthService(db)
    connections = ConnectionRegistry(auth)
    grant = auth.authenticate_admin("test-password")[1]
    connection = connections.open(Surface.ADMIN, grant)
    second = connections.open(Surface.ADMIN, grant)
    audit = AuditService(tmp_path / "audit")
    service = ActivityCommandService(db, registry, connections, audit)
    with db.transaction() as tx:
        tx.add(SessionPlan(id="plan", classroom_id=DEMO_CLASS_ID, name="Sample"))
        tx.flush()
        tx.add(PlanRevision(id="rev", plan_id="plan", number=1))
        tx.flush()
        tx.add(SessionExecution(id="execution", plan_revision_id="rev", mode="MOCK", state="ACTIVE",
                                config_json={"audit_archive": {"date": "2026-12-17", "classroom": "Demo",
                                                              "session_name": "Sample"}}))
        tx.flush()
        tx.add(ActivityExecution(id="activity", session_id="execution", position=1, activity_key=ACTIVITY.key,
                                module_version=ACTIVITY.version, state="ACTIVE", config_json=CONFIG,
                                state_json=initialize_state(registry, ACTIVITY, CONFIG).data))
    try:
        yield db, service, connections, connection, second, audit, teacher
    finally:
        db.close()


def test_transaction_and_audit_after_commit(runtime):
    db, service, connections, connection, _, audit, teacher = runtime
    result = service.execute(connection.id, "activity", Command("increment", 0, {"amount": 3}, "cmd1"))
    assert result.revision == 1 and result.data["count"] == 3
    with db.transaction() as tx:
        row = tx.get(ActivityExecution, "activity")
        assert row.revision == 1 and row.state_json["count"] == 3
        target = execution_audit_target(tx.get(SessionExecution, "execution"))
    record, = audit.store.read_archive(target.filename).records
    assert record["mode"] == "MOCK" and record["session_id"] == "execution"
    assert record["actor_id"] == teacher and record["subject_id"] == teacher
    assert record["activity_id"] == "activity" and record["correlation_id"] == "cmd1"
    assert record["before"]["revision"] == 0 and record["after"]["revision"] == 1
    assert service.execute(connection.id, "activity", Command("noop", 1)).revision == 1
    for name in ("fail", "invalid"):
        with pytest.raises(ContractError):
            service.execute(connection.id, "activity", Command(name, 1))
    with pytest.raises(RevisionConflict):
        service.execute(connection.id, "activity", Command("increment", 0))
    assert audit.store.read_archive(target.filename).valid_count == 1
    with db.transaction() as tx:
        assert tx.get(ActivityExecution, "activity").state_json["count"] == 3


def test_two_admin_connections_conflict(runtime):
    db, service, _, a, b, audit, _ = runtime

    def submit(connection):
        try:
            return service.execute(connection.id, "activity", Command("increment", 0)).revision
        except RevisionConflict:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(submit, (a, b))) == {1, "stale"}
    with db.transaction() as tx:
        assert tx.get(ActivityExecution, "activity").state_json["count"] == 1
    assert audit.store.read_archive(audit.store.list_archives()[0]).valid_count == 1


def test_command_requires_authorization_and_active_lifecycle(runtime):
    db, service, connections, a, b, audit, _ = runtime
    public = connections.open(Surface.LIVE)
    with pytest.raises(AuthenticationError):
        service.execute(public.id, "activity", Command("increment", 0))
    connections.close(a.id)
    with pytest.raises(AuthenticationError):
        service.execute(a.id, "activity", Command("increment", 0))
    with db.transaction() as tx:
        tx.get(SessionExecution, "execution").state = "RECONFIGURE"
    with pytest.raises(ContractError, match="ACTIVE"):
        service.execute(b.id, "activity", Command("increment", 0))
    assert not audit.store.list_archives()


def test_command_audit_failure_noncritical(runtime, registry, tmp_path):
    db, _, connections, a, _, _, _ = runtime
    bad = tmp_path / "file"
    bad.write_text("unchanged")
    audit = AuditService(bad)
    service = ActivityCommandService(db, registry, connections, audit)
    assert service.execute(a.id, "activity", Command("increment", 0)).revision == 1
    assert audit.failure_count == 1
    with db.transaction() as tx:
        assert tx.get(ActivityExecution, "activity").state_json["count"] == 1


def test_catalog_extension_does_not_modify_navigation(registry, tmp_path):
    path = tmp_path / "db.sqlite"
    initialize_database(path)
    status = get_foundation_status(path)
    for reg in (build_registry(), registry):
        shell = admin_shell(status, authenticated=True, connection_id="teacher1",
                            registry=reg, authorize=lambda: None)
        nav = shell.select(pn.Accordion)[0]
        assert len(nav.objects) == 2
        tabs = shell.select(pn.Tabs)[0]
        assert len(tabs) == 4
        counts = nav.objects[1].select(pn.pane.Str)[0].object
        assert f"Activities: {len(reg.catalog()['activities'])}" in counts

def test_typed_outcome_changes_candidate_state_only(registry):
    old = initialize_state(registry, ACTIVITY, CONFIG)
    meta = ChallengeMetadata("appc", TYPE, "Prompt")
    outcome = registry.evaluate(meta, {"prompt": "Choose", "correct": "A"}, {"choice": "A"})
    candidate = apply_outcome(registry, CONFIG, old, outcome, ACTOR, 0)
    assert candidate.revision == 1 and candidate.data["count"] == 1
    assert old.revision == 0 and old.data["count"] == 0
    with pytest.raises(RevisionConflict):
        apply_outcome(registry, CONFIG, candidate, outcome, ACTOR, 0)

def test_metadata_rejects_invalid_reward_and_timer():
    for field, value in [("solution_bonus", -1), ("explanation_bonus", 3.5),
                         ("participation_points", True), ("formative_points", -2), ("timer_seconds", 0)]:
        with pytest.raises(ContractError):
            ChallengeMetadata("appc", TYPE, "Title", **{field: value})
