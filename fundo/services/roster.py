"""Authenticated roster operations; no legacy storage, deletion, or implicit merging."""
from dataclasses import asdict, dataclass
import threading
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from fundo.database.models import Classroom, Enrollment, Principal, SessionExecution, Student
from fundo.services.roster_import import HEADERS, RosterRow, _parse_rows


class RosterError(ValueError):
    pass


def clean(value, label, *, required=False, limit=200):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RosterError(f"{label} must be text.")
    value = value.strip()
    if (required and not value) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise RosterError(f"Invalid {label} (maximum {limit} characters).")
    return value


@dataclass(frozen=True)
class ClassroomRecord:
    id: str
    name: str
    period: str
    archived: bool


@dataclass(frozen=True)
class StudentRecord:
    id: str
    display_name: str
    first_name: str | None
    last_name: str | None
    external_id: str | None
    archived: bool
    merged_into_id: str | None


@dataclass(frozen=True)
class EnrollmentRecord:
    classroom_id: str
    student_id: str
    active: bool


@dataclass(frozen=True)
class RosterSnapshot:
    classrooms: tuple[ClassroomRecord, ...]
    students: tuple[StudentRecord, ...]
    enrollments: tuple[EnrollmentRecord, ...]


@dataclass(frozen=True)
class ImportLine:
    row: RosterRow
    student: StudentRecord | None
    enrollment: EnrollmentRecord | None
    action: str
    warning: str = ""
    error: str = ""


@dataclass(frozen=True)
class ImportPreview:
    classroom: ClassroomRecord
    rows: tuple[ImportLine, ...]

    @property
    def can_commit(self):
        return bool(self.rows) and not any(r.error for r in self.rows)


@dataclass(frozen=True)
class MergePreview:
    source: StudentRecord
    target: StudentRecord
    source_enrollments: tuple[EnrollmentRecord, ...]
    target_enrollments: tuple[EnrollmentRecord, ...]
    classrooms: tuple[ClassroomRecord, ...]


def classroom(row):
    return ClassroomRecord(row.id, row.name, row.period, row.archived)


def student(row):
    return StudentRecord(row.id, row.display_name, row.first_name, row.last_name,
                         row.external_id, row.archived, row.merged_into_id)


def enrollment(row):
    return EnrollmentRecord(row.classroom_id, row.student_id, row.active)


def _snapshot(tx):
    return RosterSnapshot(
        tuple(sorted((classroom(r) for r in tx.scalars(select(Classroom))),
                     key=lambda r: (r.name.casefold(), r.period.casefold(), r.id))),
        tuple(sorted((student(r) for r in tx.scalars(select(Student))),
                     key=lambda r: (r.display_name.casefold(), r.id))),
        tuple(enrollment(r) for r in tx.scalars(select(Enrollment).order_by(Enrollment.classroom_id, Enrollment.student_id))),
    )


def _get(tx, model, identity):
    row = tx.get(model, identity)
    if row is None:
        raise RosterError("Record not found. Refresh the roster.")
    return row


def _same(actual, expected):
    if actual != expected:
        raise RosterError("Record changed. Refresh and review before saving.")


def _class_fields(name, period):
    return {"name": clean(name, "classroom name", required=True), "period": clean(period, "period", limit=80)}


def _student_fields(display_name, first_name=None, last_name=None, external_id=None):
    return {"display_name": clean(display_name, "display name", required=True),
            "first_name": clean(first_name, "first name") or None, "last_name": clean(last_name, "last name") or None,
            "external_id": clean(external_id, "external ID") or None}


def _check_class_name(tx, fields, exclude=None):
    if any(r.id != exclude and r.name.casefold() == fields["name"].casefold()
           and r.period.casefold() == fields["period"].casefold() for r in tx.scalars(select(Classroom))):
        raise RosterError("A classroom with this name and period already exists (including archived).")


def _check_external(tx, fields, exclude=None):
    if fields["external_id"] and tx.scalar(select(Student.id).where(
            Student.external_id == fields["external_id"], Student.id != (exclude or ""))) is not None:
        raise RosterError("External ID already belongs to another student.")


def _check_label(tx, classroom_id, name, exclude=None, also_exclude=None):
    rows = tx.execute(select(Student.id, Student.display_name).join(Enrollment, Student.id == Enrollment.student_id)
                      .where(Enrollment.classroom_id == classroom_id, Enrollment.active.is_(True)))
    if any(sid not in (exclude, also_exclude) and label.casefold() == name.casefold() for sid, label in rows):
        raise RosterError("Another active student in this classroom has that display name.")


def _enrollments(tx, student_id):
    return tuple(enrollment(r) for r in tx.scalars(select(Enrollment).where(
        Enrollment.student_id == student_id).order_by(Enrollment.classroom_id)))


def _event(kind, before=None, after=None, subject=None):
    return kind, asdict(before) if before is not None else None, asdict(after) if after is not None else None, subject


class RosterService:
    def __init__(self, db, connections, audit):
        self.db, self.connections, self.audit = db, connections, audit
        self._lock = threading.RLock()

    def snapshot(self, connection_id):
        self.connections.require_admin(connection_id)
        with self.db.transaction() as tx:
            return _snapshot(tx)

    def _write(self, connection_id, operation):
        with self._lock:
            context = self.connections.require_admin(connection_id)
            try:
                with self.db.transaction() as tx:
                    tx.execute(text("BEGIN IMMEDIATE"))
                    if tx.scalar(select(SessionExecution.id).where(SessionExecution.state.in_(("ACTIVE", "RECONFIGURE")))) is not None:
                        raise RosterError("Roster changes are locked while a classroom execution is unfinished.")
                    result, events = operation(tx)
                    tx.flush()
            except IntegrityError as exc:
                raise RosterError("Record conflicts with existing data. Refresh and review.") from exc
            except OperationalError as exc:
                raise RosterError("Database operation failed; refresh and retry after checking the server.") from exc
            if self.audit is not None:
                correlation = str(uuid4())
                for kind, before, after, subject in events:
                    self.audit.record(kind, actor_id=context.actor_id, actor_role=context.actor_role.value,
                                      subject_id=subject, origin=context.origin, correlation_id=correlation,
                                      before=before, after=after)
            return result

    def create_classroom(self, cid, name, period=""):
        fields = _class_fields(name, period)

        def op(tx):
            _check_class_name(tx, fields)
            row = Classroom(**fields)
            tx.add(row)
            tx.flush()
            record = classroom(row)
            return record, [_event("roster.classroom_created", after=record)]
        return self._write(cid, op)

    def edit_classroom(self, cid, expected, name, period=""):
        fields = _class_fields(name, period)

        def op(tx):
            row = _get(tx, Classroom, expected.id)
            _same(classroom(row), expected)
            if row.archived:
                raise RosterError("Restore the classroom before editing.")
            _check_class_name(tx, fields, row.id)
            for key, value in fields.items():
                setattr(row, key, value)
            result = classroom(row)
            return result, [] if expected == result else [_event("roster.classroom_edited", expected, result)]
        return self._write(cid, op)

    def set_classroom_archived(self, cid, expected, archived):
        if type(archived) is not bool:
            raise RosterError("Expected archive or restore.")

        def op(tx):
            row = _get(tx, Classroom, expected.id)
            _same(classroom(row), expected)
            row.archived = archived
            result = classroom(row)
            return result, [] if result == expected else [_event("roster.classroom_archived" if archived else "roster.classroom_restored", expected, result)]
        return self._write(cid, op)

    def create_student(self, cid, display_name, **profile):
        fields = _student_fields(display_name, **profile)

        def op(tx):
            _check_external(tx, fields)
            row = Student(**fields)
            tx.add(row)
            tx.flush()
            record = student(row)
            return record, [_event("roster.student_created", after=record, subject=row.id)]
        return self._write(cid, op)

    def edit_student(self, cid, expected, display_name, **profile):
        fields = _student_fields(display_name, **profile)

        def op(tx):
            row = _get(tx, Student, expected.id)
            _same(student(row), expected)
            if row.archived or row.merged_into_id:
                raise RosterError("Archived or merged students cannot be edited.")
            _check_external(tx, fields, row.id)
            for e in _enrollments(tx, row.id):
                if e.active:
                    _check_label(tx, e.classroom_id, fields["display_name"], row.id)
            for key, value in fields.items():
                setattr(row, key, value)
            result = student(row)
            return result, [] if result == expected else [_event("roster.student_edited", expected, result, row.id)]
        return self._write(cid, op)

    def set_student_archived(self, cid, expected, archived):
        if type(archived) is not bool:
            raise RosterError("Expected archive or restore.")

        def op(tx):
            row = _get(tx, Student, expected.id)
            _same(student(row), expected)
            if row.merged_into_id:
                raise RosterError("Merged identities cannot be restored.")
            if row.archived == archived:
                return expected, []
            events = []
            if archived:
                for existing in _enrollments(tx, row.id):
                    if existing.active:
                        saved = _get(tx, Enrollment, (existing.classroom_id, row.id))
                        saved.active = False
                        events.append(_event("roster.enrollment_changed", existing, enrollment(saved), row.id))
                # Preserve the login identity and credential, but disable it.
                principal = tx.scalar(select(Principal).where(Principal.student_id == row.id))
                if principal and principal.active:
                    principal.active = False
                    events.append(("roster.student_principal_disabled", {"active": True}, {"active": False}, row.id))
            row.archived = archived
            result = student(row)
            events.append(_event("roster.student_archived" if archived else "roster.student_restored", expected, result, row.id))
            return result, events
        return self._write(cid, op)

    def set_enrollment(self, cid, classroom_id, student_id, active, expected):
        if type(active) is not bool:
            raise RosterError("Expected active or inactive.")

        def op(tx):
            cls = _get(tx, Classroom, classroom_id)
            st = _get(tx, Student, student_id)
            row = tx.get(Enrollment, (classroom_id, student_id))
            old = enrollment(row) if row else None
            _same(old, expected)
            if cls.archived or st.archived or st.merged_into_id:
                raise RosterError("Restore classroom and student before changing enrollment.")
            if row is None and not active:
                raise RosterError("No enrollment to deactivate.")
            if active:
                _check_label(tx, classroom_id, st.display_name, student_id)
            if row is None:
                row = Enrollment(classroom_id=classroom_id, student_id=student_id, active=active)
                tx.add(row)
            else:
                row.active = active
            result = enrollment(row)
            return result, [] if result == old else [_event("roster.enrollment_changed", old, result, student_id)]
        return self._write(cid, op)

    @staticmethod
    def _plan_import(tx, classroom_id, rows):
        cls = classroom(_get(tx, Classroom, classroom_id))
        if cls.archived:
            raise RosterError("Cannot import into an archived classroom.")
        if not rows or any(not isinstance(r, RosterRow) for r in rows):
            raise RosterError("Select a valid roster file first.")
        validated = _parse_rows([HEADERS] + [tuple(getattr(r, k) for k in HEADERS) for r in rows])
        if [tuple(getattr(r, k) for k in HEADERS) for r in validated] != [tuple(getattr(r, k) for k in HEADERS) for r in rows]:
            raise RosterError("Roster rows must be normalized.")
        snap = _snapshot(tx)
        external = {r.external_id: r for r in snap.students if r.external_id}
        by_id = {r.id: r for r in snap.students}
        enrolled = {e.student_id: e for e in snap.enrollments if e.classroom_id == classroom_id}
        labels = {by_id[sid].display_name.casefold(): sid for sid, e in enrolled.items() if e.active}
        local = {}
        for sid in enrolled:
            if not by_id[sid].merged_into_id:
                local.setdefault(by_id[sid].display_name.casefold(), []).append(by_id[sid])
        seen = set()
        result = []
        for incoming in rows:
            error = warning = ""
            matched = None
            if incoming.external_id:
                matched = external.get(incoming.external_id)
                if matched is None and local.get(incoming.display_name.casefold()):
                    error = "Existing classroom name has a different or missing external ID; review student profile first."
            else:
                candidates = local.get(incoming.display_name.casefold(), [])
                if len(candidates) > 1:
                    error = "Ambiguous classroom display name; supply external ID."
                elif candidates:
                    matched = candidates[0]
            existing = enrolled.get(matched.id) if matched else None
            action = "CREATE" if not matched else "ENROLL" if existing is None else "UNCHANGED" if existing.active else "REACTIVATE"
            if matched:
                if matched.archived or matched.merged_into_id:
                    error = "Matched student is archived or merged; review identities."
                if any(getattr(incoming, k) is not None and getattr(incoming, k) != getattr(matched, k)
                       for k in ("display_name", "first_name", "last_name")):
                    warning = "Existing profile retained; incoming name differs."
            identity = matched.id if matched else f"new:{incoming.row_number}"
            label = (matched.display_name if matched else incoming.display_name).casefold()
            if identity in seen:
                error = "Student appears more than once in import."
            if label in labels and labels[label] != identity:
                error = "Classroom display name conflict; review students."
            if not error:
                seen.add(identity)
                labels[label] = identity
            result.append(ImportLine(incoming, matched, existing, "ERROR" if error else action, warning, error))
        return ImportPreview(cls, tuple(result))

    def preview_import(self, cid, classroom_id, rows):
        self.connections.require_admin(cid)
        with self.db.transaction() as tx:
            return self._plan_import(tx, classroom_id, tuple(rows))

    def commit_import(self, cid, preview, *, confirmed=False):
        if not isinstance(preview, ImportPreview) or confirmed is not True or not preview.can_commit:
            raise RosterError("Confirm a valid import preview before committing.")

        def op(tx):
            current = self._plan_import(tx, preview.classroom.id, tuple(r.row for r in preview.rows))
            _same(current, preview)
            events = []
            counts = {}
            for line in current.rows:
                counts[line.action] = counts.get(line.action, 0) + 1
                if line.action == "UNCHANGED":
                    continue
                if line.student is None:
                    fields = _student_fields(line.row.display_name, line.row.first_name, line.row.last_name, line.row.external_id)
                    row = Student(**fields)
                    tx.add(row)
                    tx.flush()
                    sid = row.id
                    events.append(_event("roster.student_created", after=student(row), subject=sid))
                else:
                    sid = line.student.id
                saved = tx.get(Enrollment, (current.classroom.id, sid))
                if saved is None:
                    saved = Enrollment(classroom_id=current.classroom.id, student_id=sid, active=True)
                    tx.add(saved)
                else:
                    saved.active = True
                events.append(_event("roster.enrollment_changed", line.enrollment, enrollment(saved), sid))
            return counts, events
        return self._write(cid, op)

    @staticmethod
    def _plan_merge(tx, source_id, target_id):
        if source_id == target_id:
            raise RosterError("Select two different students.")
        source, target = student(_get(tx, Student, source_id)), student(_get(tx, Student, target_id))
        if source.merged_into_id or target.merged_into_id or target.archived:
            raise RosterError("Select an unmerged source and an active retained student.")
        if source.external_id and target.external_id and source.external_id != target.external_id:
            raise RosterError("Conflicting external IDs; resolve the identity conflict first.")
        se, te = _enrollments(tx, source.id), _enrollments(tx, target.id)
        for e in se:
            if e.active:
                _check_label(tx, e.classroom_id, target.display_name, source.id, target.id)
        classes = tuple(classroom(_get(tx, Classroom, identity)) for identity in sorted({e.classroom_id for e in se + te}))
        return MergePreview(source, target, se, te, classes)

    def preview_merge(self, cid, source_id, target_id):
        self.connections.require_admin(cid)
        with self.db.transaction() as tx:
            return self._plan_merge(tx, source_id, target_id)

    def commit_merge(self, cid, preview, *, confirmed=False):
        if not isinstance(preview, MergePreview) or confirmed is not True:
            raise RosterError("Confirm the merge preview before committing.")

        def op(tx):
            current = self._plan_merge(tx, preview.source.id, preview.target.id)
            _same(current, preview)
            source, target = _get(tx, Student, current.source.id), _get(tx, Student, current.target.id)
            events = []
            targets = {e.classroom_id: e for e in current.target_enrollments}
            for e in current.source_enrollments:
                old = _get(tx, Enrollment, (e.classroom_id, source.id))
                old.active = False
                if e.active:
                    events.append(_event("roster.enrollment_changed", e, enrollment(old), source.id))
                prior = targets.get(e.classroom_id)
                retained = tx.get(Enrollment, (e.classroom_id, target.id))
                if retained is None:
                    retained = Enrollment(classroom_id=e.classroom_id, student_id=target.id, active=e.active)
                    tx.add(retained)
                elif e.active:
                    retained.active = True
                if enrollment(retained) != prior:
                    events.append(_event("roster.enrollment_changed", prior, enrollment(retained), target.id))
            if source.external_id and not target.external_id:
                value = source.external_id
                source.external_id = None
                tx.flush()  # Release uniqueness before assigning the ID to target.
                target.external_id = value
            source.archived = True
            source.merged_into_id = target.id
            principal = tx.scalar(select(Principal).where(Principal.student_id == source.id))
            if principal and principal.active:
                principal.active = False
                events.append(("roster.student_principal_disabled", {"active": True}, {"active": False}, source.id))
            events.append(_event("roster.student_merged", current.source, student(source), source.id))
            if student(target) != current.target:
                events.append(_event("roster.student_edited", current.target, student(target), target.id))
            return student(target), events
        return self._write(cid, op)
