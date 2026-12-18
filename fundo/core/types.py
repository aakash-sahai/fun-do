"""Shared vocabulary. Classroom sessions and browser connections are distinct."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "ADMIN"
    STUDENT = "STUDENT"


class ExecutionMode(StrEnum):
    LIVE = "LIVE"
    MOCK = "MOCK"


class SessionState(StrEnum):
    RECONFIGURE = "RECONFIGURE"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    ABANDONED = "ABANDONED"


class ActivityState(StrEnum):
    READY = "READY"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"
