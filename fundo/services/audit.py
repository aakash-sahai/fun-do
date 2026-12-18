"""Append-only external JSON Lines audit records; never a SQLite recovery store.

A single server process writes the configured folder. Local CLI changes should
be made while the server is stopped. A failure cannot undo an operational commit.
"""

from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import stat
import threading
from uuid import uuid4

from fundo.core.types import ExecutionMode

SCHEMA_VERSION = 1
MAX_RECORD_BYTES = 64 * 1024
MAX_VIEW_RECORDS = 500
_FILE_COMPONENT = re.compile(r"[^A-Za-z0-9_-]+")
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_EVENT_TYPE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\Z")
_SENSITIVE = {"password", "passwd", "passwordhash", "credential", "credentials",
              "token", "bearertoken", "granttoken", "tokendigest", "cookie", "cookies",
              "authorization", "secret", "secretkey", "apikey", "xsrf", "csrf"}


class AuditError(RuntimeError):
    pass


def audit_directory(db_path: Path | str, explicit: Path | str | None = None) -> Path:
    """Separate default folder per DB; teacher may point to an external archive."""
    if explicit is not None:
        return Path(explicit).expanduser().absolute()
    db = Path(db_path).expanduser().absolute()
    return db.parent / (db.stem + "-audit")


def _slug(value: str) -> str:
    return _FILE_COMPONENT.sub("-", value).strip("-_")[:36] or "unnamed"


@dataclass(frozen=True)
class SessionAuditTarget:
    """Frozen file identity at execution creation; reuse it across midnight."""
    session_id: str
    session_date: date
    classroom: str
    session_name: str
    mode: ExecutionMode

    def __post_init__(self):
        if not isinstance(self.session_id, str) or not _IDENTIFIER.fullmatch(self.session_id):
            raise ValueError("Session ID must be a stable safe identifier.")
        if type(self.session_date) is not date:
            raise ValueError("Session file date must be a date.")
        if not isinstance(self.classroom, str) or not isinstance(self.session_name, str):
            raise ValueError("Session file labels must be strings.")
        object.__setattr__(self, "mode", ExecutionMode(self.mode))

    @property
    def filename(self) -> str:
        return (f"{self.session_date.isoformat()}_{_slug(self.classroom)}_"
                f"{_slug(self.session_name)}_{self.mode.value}_{self.session_id}.jsonl")


def _clean_payload(value, depth=0):
    """Guard obvious sensitive keys and strict JSON values; callers allowlist data."""
    if depth > 16:
        raise ValueError("Audit payload nesting exceeds limit.")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings.")
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized in _SENSITIVE or any(part in normalized for part in (
                "password", "secret", "bearertoken", "passwordhash", "tokendigest", "cookie",
            )):
                raise ValueError("Sensitive audit field rejected.")
            _clean_payload(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _clean_payload(child, depth + 1)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError("Audit payload must be JSON-compatible.")


def _invalid_constant(value):
    raise ValueError("Not strict JSON.")


def make_event(event_type: str, *, target: SessionAuditTarget | None = None,
               actor_id: str | None = None, actor_role: str = "SYSTEM",
               subject_id: str | None = None, origin: str = "SYSTEM",
               activity_id: str | None = None, round_id: str | None = None,
               attempt_id: str | None = None, before=None, after=None,
               correlation_id: str | None = None, now: datetime | None = None) -> dict:
    if not isinstance(event_type, str) or not _EVENT_TYPE.fullmatch(event_type):
        raise ValueError("Use a namespaced audit event type.")
    if actor_role not in {"SYSTEM", "ADMIN", "STUDENT", "ANONYMOUS"}:
        raise ValueError("Invalid actor role.")
    if actor_role in {"ADMIN", "STUDENT"} and not actor_id:
        raise ValueError("An authenticated actor must have an identity.")
    if origin not in {"SYSTEM", "CLI", "HTTP", "DIRECT", "ADMIN_PROXY"}:
        raise ValueError("Invalid audit origin.")
    if origin == "ADMIN_PROXY" and (actor_role != "ADMIN" or not subject_id):
        raise ValueError("Proxy events identify both the teacher and represented student.")
    if target is None and any(value is not None for value in (activity_id, round_id, attempt_id)):
        raise ValueError("Activity/round/attempt events need a classroom Session.")
    for value in (actor_id, subject_id, activity_id, round_id, attempt_id, correlation_id):
        if value is not None and (not isinstance(value, str) or not _IDENTIFIER.fullmatch(value)):
            raise ValueError("Use stable identifiers rather than free-form audit identity fields.")
    _clean_payload(before)
    _clean_payload(after)
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Audit timestamp must be timezone-aware.")
    return {
        "schema_version": SCHEMA_VERSION, "event_id": str(uuid4()),
        "timestamp_utc": instant.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "event_type": event_type,
        "session_id": target.session_id if target else None,
        "mode": target.mode.value if target else None,
        "activity_id": activity_id, "round_id": round_id, "attempt_id": attempt_id,
        "actor_id": actor_id, "actor_role": actor_role, "subject_id": subject_id, "origin": origin,
        "correlation_id": correlation_id or str(uuid4()), "before": before, "after": after,
    }


@dataclass(frozen=True)
class ArchiveRead:
    records: tuple[dict, ...]
    valid_count: int
    invalid_count: int


class AuditStore:
    """One append coordinator; viewer operations open archives read-only."""

    def __init__(self, directory: Path | str):
        self.directory = Path(directory).expanduser().absolute()
        self._lock = threading.RLock()

    def _path(self, name: str) -> Path:
        if not isinstance(name, str) or Path(name).name != name or "/" in name or "\\" in name or not name.endswith(".jsonl"):
            raise AuditError("Select a JSONL filename within the configured folder.")
        path = self.directory / name
        if path.is_symlink():
            raise AuditError("Symbolic-link archives are not supported.")
        return path

    @staticmethod
    def _encode(event: dict) -> bytes:
        line = json.dumps(event, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8") + b"\n"
        if len(line) > MAX_RECORD_BYTES:
            raise ValueError("Audit event exceeds the record size limit.")
        return line

    def append(self, event: dict, target: SessionAuditTarget | None = None) -> str:
        # Revalidate payload at the file boundary. The event factory owns fields.
        _clean_payload(event.get("before"))
        _clean_payload(event.get("after"))
        if event.get("session_id") != (target.session_id if target else None) or event.get("mode") != (target.mode.value if target else None):
            raise ValueError("Event and archive Session identity do not match.")
        line = self._encode(event)
        name = target.filename if target else f"{event['timestamp_utc'][:10]}_system.jsonl"
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = self._path(name)
            flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = os.open(path, flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise AuditError("Archive must be a regular file.")
                # Preserve a torn prior line; add a separator rather than edit it.
                if os.lseek(fd, 0, os.SEEK_END):
                    os.lseek(fd, -1, os.SEEK_END)
                    if os.read(fd, 1) != b"\n" and os.write(fd, b"\n") != 1:
                        raise OSError("Short audit separator write.")
                if os.write(fd, line) != len(line):
                    raise OSError("Short audit record write.")
                os.fsync(fd)
            finally:
                os.close(fd)
        return name

    def list_archives(self) -> tuple[str, ...]:
        with self._lock:
            if not self.directory.exists():
                return ()
            return tuple(sorted((p.name for p in self.directory.iterdir()
                                 if p.suffix == ".jsonl" and not p.is_symlink() and p.is_file()), reverse=True))

    def read_archive(self, name: str, *, limit: int = 200) -> ArchiveRead:
        if type(limit) is not int or not 1 <= limit <= MAX_VIEW_RECORDS:
            raise ValueError("Archive view limit out of range.")
        records = deque(maxlen=limit)
        valid = invalid = 0
        # Reader may encounter a partial last line from an external writer.
        # Open never creates or edits, and the same process cannot read mid-append.
        with self._lock:
            path = self._path(name)
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise AuditError("Archive must be a regular file.")
                while raw := stream.readline(MAX_RECORD_BYTES + 1):
                    if len(raw) > MAX_RECORD_BYTES:
                        while raw and not raw.endswith(b"\n"):
                            raw = stream.readline(MAX_RECORD_BYTES + 1)
                        invalid += 1
                        continue
                    try:
                        obj = json.loads(raw, parse_constant=_invalid_constant)
                        if not isinstance(obj, dict):
                            raise ValueError("Not a JSON object.")
                    except (ValueError, UnicodeError, RecursionError):
                        invalid += 1
                        continue
                    records.append(obj)
                    valid += 1
        return ArchiveRead(tuple(records), valid, invalid)


class AuditService:
    """Non-critical audit facade. Call only after a successful domain action."""

    def __init__(self, directory: Path | str):
        self.store = AuditStore(directory)
        self._health_lock = threading.Lock()
        self._failures = 0

    @property
    def failure_count(self):
        with self._health_lock:
            return self._failures

    def record(self, event_type: str, *, target: SessionAuditTarget | None = None, **fields) -> bool:
        try:
            event = make_event(event_type, target=target, **fields)
            self.store.append(event, target)
            return True
        except Exception as exc:
            with self._health_lock:
                self._failures += 1
            # Never interpolate record data, payloads, or raw exception messages.
            logging.getLogger(__name__).warning("Audit append failed (%s); operational action unchanged.",
                                                type(exc).__name__)
            return False
