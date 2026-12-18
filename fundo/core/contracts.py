"""UI- and persistence-independent extension contracts for Fun-Do modules.

Modules are trusted local Python extensions. They receive detached strict JSON
values and a bounded actor context, never the application, DB or UI globals.
"""
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable, Protocol
from uuid import uuid4
import json
import re

from fundo.core.types import ExecutionMode, Role

JSONObject = dict[str, Any]
_KEY = re.compile(r"[a-z][a-z0-9_]{0,79}\Z")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}\Z")
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")


class ContractError(ValueError):
    """Invalid configuration, registration, state, or command."""


def key(value: str) -> str:
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ContractError("Use a lowercase stable registry key (letters, digits, underscore).")
    return value


def positive_int(value: int, description: str) -> int:
    if type(value) is not int or value < 1:
        raise ContractError(f"{description} must be a positive integer.")
    return value


def _check_json(value, depth=0):
    if depth > 40:
        raise ContractError("JSON nesting exceeds limit.")
    if type(value) is dict:
        for name, item in value.items():
            if type(name) is not str:
                raise ContractError("JSON object keys must be strings.")
            _check_json(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _check_json(item, depth + 1)
    elif value is not None and type(value) not in (str, int, bool, float):
        raise ContractError("Use only JSON values.")


def json_object(value) -> JSONObject:
    """Validate and detach a strict JSON object; reject silent coercions and NaN."""
    if type(value) is not dict:
        raise ContractError("Expected a JSON object.")
    _check_json(value)
    try:
        return json.loads(json.dumps(value, allow_nan=False, ensure_ascii=False))
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise ContractError("Invalid JSON object.") from exc


@dataclass(frozen=True, order=True)
class ModuleRef:
    key: str
    version: str

    def __post_init__(self):
        key(self.key)
        if not isinstance(self.version, str) or not _VERSION.fullmatch(self.version):
            raise ContractError("Invalid module version.")


class ParticipantScope(StrEnum):
    INDIVIDUAL = "INDIVIDUAL"
    TEAM = "TEAM"
    CLASSROOM = "CLASSROOM"


class Audience(StrEnum):
    PLANNING = "PLANNING"
    PREPARATION = "PREPARATION"
    ADMIN = "ADMIN"
    LIVE = "LIVE"
    STUDENT = "STUDENT"


@dataclass(frozen=True)
class ViewContext:
    """Explicit audience and, where applicable, authenticated student identity."""
    audience: Audience
    student_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "audience", Audience(self.audience))
        if self.audience == Audience.STUDENT:
            if not isinstance(self.student_id, str) or not _ID.fullmatch(self.student_id):
                raise ContractError("A Student view requires its represented student.")
        elif self.student_id is not None:
            raise ContractError("Student identity is only valid for Student views.")


@dataclass(frozen=True)
class ActorContext:
    actor_id: str
    actor_role: Role
    subject_id: str
    origin: str
    mode: ExecutionMode


@dataclass(frozen=True)
class ActivityDescriptor:
    ref: ModuleRef
    label: str
    state_schema_version: int
    scopes: tuple[ParticipantScope, ...]
    challenge_types: tuple[ModuleRef, ...] = ()
    execution_modes: tuple[ExecutionMode, ...] = (ExecutionMode.LIVE, ExecutionMode.MOCK)

    def __post_init__(self):
        if not isinstance(self.ref, ModuleRef) or not isinstance(self.label, str) or not self.label.strip():
            raise ContractError("Activity requires a reference and label.")
        positive_int(self.state_schema_version, "State schema version")
        scopes = tuple(ParticipantScope(scope) for scope in self.scopes)
        if not scopes or len(set(scopes)) != len(scopes):
            raise ContractError("Activity must declare distinct participant scopes.")
        object.__setattr__(self, "scopes", scopes)
        refs = tuple(self.challenge_types)
        if any(not isinstance(ref, ModuleRef) for ref in refs) or len(set(refs)) != len(refs):
            raise ContractError("Activity challenge dependencies must be distinct type references.")
        object.__setattr__(self, "challenge_types", refs)
        modes = tuple(ExecutionMode(mode) for mode in self.execution_modes)
        if not modes or len(set(modes)) != len(modes):
            raise ContractError("Activity must declare distinct execution modes.")
        object.__setattr__(self, "execution_modes", modes)


@dataclass(frozen=True)
class ActivityViews:
    """Factories consume a detached projection and return a toolkit-specific view."""
    planning: Callable[[JSONObject], Any]
    preparation: Callable[[JSONObject], Any]
    admin: Callable[[JSONObject], Any]
    live: Callable[[JSONObject], Any]
    student: Callable[[JSONObject], Any]

    def factory(self, audience: Audience):
        return getattr(self, Audience(audience).value.lower())


@dataclass(frozen=True)
class Command:
    kind: str
    expected_revision: int
    payload: JSONObject = field(default_factory=dict)
    command_id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        key(self.kind)
        if type(self.expected_revision) is not int or self.expected_revision < 0:
            raise ContractError("Expected revision must be a nonnegative integer.")
        if not isinstance(self.command_id, str) or not _ID.fullmatch(self.command_id):
            raise ContractError("Invalid command ID.")
        object.__setattr__(self, "payload", json_object(self.payload))


@dataclass(frozen=True)
class StateSnapshot:
    ref: ModuleRef
    schema_version: int
    revision: int
    data: JSONObject

    def __post_init__(self):
        if not isinstance(self.ref, ModuleRef):
            raise ContractError("Invalid state module reference.")
        positive_int(self.schema_version, "State schema version")
        if type(self.revision) is not int or self.revision < 0:
            raise ContractError("Revision must be a nonnegative integer.")
        object.__setattr__(self, "data", json_object(self.data))

    def serialize(self) -> JSONObject:
        return json_object({"module_key": self.ref.key, "module_version": self.ref.version,
                            "schema_version": self.schema_version, "revision": self.revision,
                            "state": self.data})

    @classmethod
    def restore(cls, envelope: JSONObject):
        envelope = json_object(envelope)
        if set(envelope) != {"module_key", "module_version", "schema_version", "revision", "state"}:
            raise ContractError("Invalid state envelope.")
        return cls(ModuleRef(envelope["module_key"], envelope["module_version"]),
                   envelope["schema_version"], envelope["revision"], envelope["state"])


class OutcomeStatus(StrEnum):
    CORRECT = "CORRECT"
    INCORRECT = "INCORRECT"
    PARTIAL = "PARTIAL"
    UNASSESSED = "UNASSESSED"


@dataclass(frozen=True)
class ChallengeOutcome:
    status: OutcomeStatus
    evidence: JSONObject = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "status", OutcomeStatus(self.status))
        object.__setattr__(self, "evidence", json_object(self.evidence))


class ActivityModule(Protocol):
    descriptor: ActivityDescriptor
    views: ActivityViews

    def validate_config(self, config: JSONObject) -> None: ...
    def initialize(self, config: JSONObject) -> JSONObject: ...
    def validate_state(self, config: JSONObject, state: JSONObject) -> None: ...
    def handle_command(self, config: JSONObject, state: JSONObject, command: Command,
                       actor: ActorContext) -> JSONObject: ...
    def project(self, config: JSONObject, state: JSONObject, context: ViewContext) -> JSONObject: ...
    def interpret_outcome(self, config: JSONObject, state: JSONObject, outcome: ChallengeOutcome,
                          actor: ActorContext) -> JSONObject: ...


@dataclass(frozen=True)
class TypeDescriptor:
    ref: ModuleRef
    label: str

    def __post_init__(self):
        if not isinstance(self.ref, ModuleRef) or not isinstance(self.label, str) or not self.label.strip():
            raise ContractError("Challenge type requires a reference and label.")


@dataclass(frozen=True)
class ChallengeViews:
    editor: Callable[[JSONObject], Any]
    renderer: Callable[[JSONObject], Any]


class ChallengeTypeModule(Protocol):
    descriptor: TypeDescriptor
    views: ChallengeViews

    def validate_payload(self, payload: JSONObject) -> None: ...
    def evaluate(self, payload: JSONObject, response: JSONObject) -> ChallengeOutcome: ...
    def project(self, payload: JSONObject, context: ViewContext) -> JSONObject: ...


@dataclass(frozen=True)
class SubjectDescriptor:
    key: str
    label: str
    types: tuple[ModuleRef, ...]

    def __post_init__(self):
        key(self.key)
        if not isinstance(self.label, str) or not self.label.strip():
            raise ContractError("Subject requires a label.")
        refs = tuple(self.types)
        if not refs or any(not isinstance(ref, ModuleRef) for ref in refs) or len(set(refs)) != len(refs):
            raise ContractError("Subject requires distinct shared challenge type references.")
        object.__setattr__(self, "types", refs)


@dataclass(frozen=True)
class ChallengeMetadata:
    """Subject/type identity and shared authoring metadata, independent of games."""
    subject: str
    type_ref: ModuleRef
    title: str
    tags: tuple[str, ...] = ()
    timer_seconds: int | None = None
    solution_bonus: int = 0
    explanation_bonus: int = 0
    participation_points: int = 0
    formative_points: int = 0

    def __post_init__(self):
        key(self.subject)
        if not isinstance(self.type_ref, ModuleRef) or not isinstance(self.title, str) or not self.title.strip():
            raise ContractError("Challenge requires a type reference and title.")
        if isinstance(self.tags, str):
            raise ContractError("Tags must be a collection.")
        tags = tuple(self.tags)
        if any(not isinstance(tag, str) or not tag.strip() for tag in tags):
            raise ContractError("Tags must be nonempty strings.")
        object.__setattr__(self, "tags", tags)
        if self.timer_seconds is not None:
            positive_int(self.timer_seconds, "Timer seconds")
        for name in ("solution_bonus", "explanation_bonus", "participation_points", "formative_points"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ContractError("Reward quantities must be nonnegative integers.")

    @property
    def qualified_key(self):
        return f"{self.subject}.{self.type_ref.key}"
