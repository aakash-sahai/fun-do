"""Read-only roster import planning; shared transaction-level planner for commit."""
from dataclasses import dataclass
from database.roster import _classroom, _student, _protect_demo, Classroom, StudentRecord, merged_ids
from database.roster_import import RosterRow, _parse_rows, HEADERS

@dataclass(frozen=True)
class PreviewRow:
    source: RosterRow
    action: str
    student: StudentRecord | None
    enrollment_active: bool | None
    warnings: tuple[str,...]=()
    errors: tuple[str,...]=()

@dataclass(frozen=True)
class ImportPreview:
    classroom: Classroom
    rows: tuple[PreviewRow,...]

    @property
    def can_commit(self):
        return bool(self.rows) and not any(row.errors for row in self.rows)

def plan_import(tx,class_id,rows):
    """Plan against one transaction; no writes, including during recovery."""
    m=tx.models
    classroom=tx.require(m.ClassRoom,class_id)
    _protect_demo(classroom)
    if not classroom.active:
        raise ValueError('Cannot import into an archived classroom')
    rows=tuple(rows)
    if not rows or any(not isinstance(row,RosterRow) for row in rows):
        raise ValueError('Expected parsed roster rows')
    # Revalidate public DTOs without losing source row numbers.
    validated=_parse_rows([HEADERS]+[tuple(getattr(row,key) for key in HEADERS) for row in rows])
    if len(validated)!=len(rows) or any(
        tuple(getattr(a,key) for key in HEADERS)!=tuple(getattr(b,key) for key in HEADERS)
        for a,b in zip(rows,validated)):
        raise ValueError('Expected normalized roster rows')
    archived=merged_ids(tx)
    students={s.student_id:_student(s) for s in tx.list(m.Student) if s.student_id not in archived}
    external={s.external_id:s for s in students.values() if s.external_id is not None}
    enrollments={e.student_id:bool(e.active) for e in tx.list(m.ClassEnrollment,filters={'class_id':class_id}) if e.student_id in students}
    labels={students[sid].display_name:sid for sid,active in enrollments.items() if active}
    local={}
    for sid in enrollments:
        local.setdefault(students[sid].display_name,[]).append(students[sid])
    seen=set()
    planned=[]
    for row in rows:
        errors=[]
        warnings=[]
        student=None
        if row.external_id is not None:
            student=external.get(row.external_id)
        else:
            matches=local.get(row.display_name,[])
            if len(matches)>1:
                errors.append('Ambiguous classroom display name; supply external ID')
            elif matches:
                student=matches[0]
        active=enrollments.get(student.student_id) if student else None
        action='CREATE' if student is None else 'ENROLL' if active is None else 'UNCHANGED' if active else 'REACTIVATE'
        if student:
            if (student.external_id or '').startswith('__demo__:'):
                errors.append('Reserved demo student')
            for field in ('display_name','first_name','last_name'):
                incoming=getattr(row,field)
                if incoming is not None and incoming!=getattr(student,field):
                    warnings.append(f'{field} differs; existing value retained')
        label=student.display_name if student else row.display_name
        identity=('student',student.student_id) if student else ('new',row.row_number)
        if identity in seen:
            errors.append('Student appears more than once in import')
        if label in labels and labels[label]!= (student.student_id if student else identity):
            errors.append('Classroom display name conflict')
        if not errors:
            seen.add(identity)
            labels[label]=student.student_id if student else identity
        planned.append(PreviewRow(row,'ERROR' if errors else action,student,active,tuple(warnings),tuple(errors)))
    return ImportPreview(_classroom(classroom),tuple(planned))

def preview_import(database,class_id,rows):
    with database.transaction() as tx:
        return plan_import(tx,class_id,rows)
