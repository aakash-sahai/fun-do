"""Initial platform ORM: identities, roster and generic execution storage.

Lifecycle transitions and module payload validation belong to shared services,
not ORM constructors. The remaining domain models arrive at their milestones.
JSON documents are replaced as a whole (do not mutate nested values in place).
"""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, ForeignKey, Index, Integer, LargeBinary, String,
    Text, UniqueConstraint, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from fundo.core.types import ActivityState, ExecutionMode, Role, SessionState


def new_id() -> str:
    return str(uuid4())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def enum_check(column, enum):
    choices = ", ".join(f"'{item.value}'" for item in enum)
    return CheckConstraint(f"{column} IN ({choices})")


def json_object(column: str) -> CheckConstraint:
    return CheckConstraint(f"json_valid({column}) AND json_type({column}) = 'object'")


class Base(DeclarativeBase):
    pass


class Student(Base):
    __tablename__ = "student"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    display_name: Mapped[str] = mapped_column(String(200))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    first_name: Mapped[str | None] = mapped_column(String(200))
    last_name: Mapped[str | None] = mapped_column(String(200))
    external_id: Mapped[str | None] = mapped_column(String(200))
    merged_into_id: Mapped[str | None] = mapped_column(ForeignKey("student.id"))
    __table_args__ = (
        CheckConstraint("length(trim(display_name)) > 0"),
        CheckConstraint("merged_into_id IS NULL OR (archived = 1 AND merged_into_id <> id)"),
        Index("uq_student_external_id", "external_id", unique=True),
    )


class Classroom(Base):
    __tablename__ = "classroom"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    period: Mapped[str] = mapped_column(String(80), default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (CheckConstraint("length(trim(name)) > 0"),)


class Enrollment(Base):
    __tablename__ = "enrollment"
    classroom_id: Mapped[str] = mapped_column(ForeignKey("classroom.id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("student.id"), primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Principal(Base):
    __tablename__ = "principal"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    role: Mapped[str] = mapped_column(String(16))
    student_id: Mapped[str | None] = mapped_column(ForeignKey("student.id"), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (
        enum_check("role", Role),
        CheckConstraint(
            "(role = 'ADMIN' AND student_id IS NULL) OR "
            "(role = 'STUDENT' AND student_id IS NOT NULL)"
        ),
        Index("uq_single_admin", "role", unique=True, sqlite_where=text("role = 'ADMIN'")),
    )


class Credential(Base):
    """Versioned salted password-hash storage for authenticated principals."""
    __tablename__ = "credential"
    principal_id: Mapped[str] = mapped_column(ForeignKey("principal.id"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now)
    __table_args__ = (CheckConstraint("length(password_hash) > 0"),)


class SessionPlan(Base):
    __tablename__ = "session_plan"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    classroom_id: Mapped[str] = mapped_column(ForeignKey("classroom.id"))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now)
    __table_args__ = (CheckConstraint("length(trim(name)) > 0"),)


class PlanRevision(Base):
    __tablename__ = "plan_revision"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("session_plan.id"))
    number: Mapped[int] = mapped_column(Integer)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now)
    __table_args__ = (
        UniqueConstraint("plan_id", "number"),
        CheckConstraint("number >= 1"),
        json_object("config_json"),
    )


class PlannedActivity(Base):
    __tablename__ = "planned_activity"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_revision_id: Mapped[str] = mapped_column(ForeignKey("plan_revision.id"))
    position: Mapped[int] = mapped_column(Integer)
    activity_key: Mapped[str] = mapped_column(String(100))
    module_version: Mapped[str] = mapped_column(String(40))
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    __table_args__ = (
        UniqueConstraint("plan_revision_id", "position"),
        CheckConstraint("position >= 1"),
        CheckConstraint("length(trim(activity_key)) > 0 AND length(trim(module_version)) > 0"),
        json_object("config_json"),
    )


class SessionExecution(Base):
    __tablename__ = "session_execution"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_revision_id: Mapped[str] = mapped_column(ForeignKey("plan_revision.id"))
    mode: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(20), default=SessionState.RECONFIGURE)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now)
    started_at: Mapped[str | None] = mapped_column(String(40))
    ended_at: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        enum_check("mode", ExecutionMode),
        enum_check("state", SessionState),
        CheckConstraint("revision >= 0"),
        json_object("config_json"),
        # One unfinished classroom execution per host, irrespective of mode.
        Index("uq_one_unfinished_session", text("1"), unique=True,
              sqlite_where=text("state IN ('RECONFIGURE', 'ACTIVE')")),
    )


class ActivityExecution(Base):
    __tablename__ = "activity_execution"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(ForeignKey("session_execution.id"))
    position: Mapped[int] = mapped_column(Integer)
    activity_key: Mapped[str] = mapped_column(String(100))
    module_version: Mapped[str] = mapped_column(String(40))
    state: Mapped[str] = mapped_column(String(20), default=ActivityState.READY)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    state_schema_version: Mapped[int] = mapped_column(Integer, default=1)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (
        UniqueConstraint("session_id", "position"),
        CheckConstraint("position >= 1"),
        CheckConstraint("length(trim(activity_key)) > 0 AND length(trim(module_version)) > 0"),
        enum_check("state", ActivityState),
        CheckConstraint("state_schema_version >= 1 AND revision >= 0"),
        json_object("config_json"),
        json_object("state_json"),
        Index("uq_active_activity", "session_id", unique=True,
              sqlite_where=text("state = 'ACTIVE'")),
    )


class ChallengeBank(Base):
    __tablename__ = "challenge_bank"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (CheckConstraint("length(trim(name)) > 0"), CheckConstraint("revision >= 0"))


class BankVersion(Base):
    __tablename__ = "bank_version"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("challenge_bank.id"))
    number: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(12), default="DRAFT")
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now)
    published_at: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        UniqueConstraint("bank_id", "number"),
        CheckConstraint("number >= 1 AND revision >= 0"),
        CheckConstraint("state IN ('DRAFT','PUBLISHED')"),
        CheckConstraint("active = 0 OR state = 'PUBLISHED'"),
        Index("uq_bank_draft", "bank_id", unique=True, sqlite_where=text("state = 'DRAFT'")),
        Index("uq_bank_active", "bank_id", unique=True, sqlite_where=text("active = 1")),
    )


class ContentAsset(Base):
    """Immutable, content-addressed local raster bytes. No publicly served path."""
    __tablename__ = "content_asset"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    media_type: Mapped[str] = mapped_column(String(20))
    __table_args__ = (CheckConstraint("media_type = 'image/png'"),)


class ChallengeItem(Base):
    __tablename__ = "challenge_item"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("bank_version.id"))
    position: Mapped[int] = mapped_column(Integer)
    subject: Mapped[str] = mapped_column(String(80))
    type_key: Mapped[str] = mapped_column(String(80))
    type_version: Mapped[str] = mapped_column(String(40))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("version_id", "position"), CheckConstraint("position >= 1"),
        json_object("metadata_json"), json_object("payload_json"),
    )
