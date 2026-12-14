"""Non-destructive student identity consolidation."""
from dataclasses import dataclass
from database.management import management_transaction
from database.roster import _student, _classroom, merged_ids, StudentRecord, Classroom

@dataclass(frozen=True)
class MergeEnrollment:
    classroom: Classroom
    source_active: bool
    target_active: bool | None

@dataclass(frozen=True)
class MergePreview:
    source: StudentRecord
    target: StudentRecord
    enrollments: tuple[MergeEnrollment,...]

def _plan(tx,source_id,target_id):
    m=tx.models
    if not hasattr(m,'StudentMerge'):
        raise ValueError('Fresh extended v4 database required')
    if source_id==target_id:
        raise ValueError('Select two different students')
    if {source_id,target_id} & merged_ids(tx):
        raise ValueError('Student already merged')
    source=_student(tx.require(m.Student,source_id))
    target=_student(tx.require(m.Student,target_id))
    if any((s.external_id or '').startswith('__demo__:') for s in (source,target)):
        raise ValueError('Demo student is reserved')
    if source.external_id and target.external_id and source.external_id!=target.external_id:
        raise ValueError('Conflicting external IDs')
    rows=[]
    for e in tx.list(m.ClassEnrollment,filters={'student_id':source_id},order_by=(m.ClassEnrollment.class_id,)):
        classroom=tx.require(m.ClassRoom,e.class_id)
        if (classroom.class_name,classroom.period,classroom.academic_year)==('Demo','Demo',''):
            raise ValueError('Demo enrollment is reserved')
        peer=tx.get(m.ClassEnrollment,(e.class_id,target_id))
        if e.active:
            for other in tx.list(m.ClassEnrollment,filters={'class_id':e.class_id,'active':1}):
                if other.student_id not in (source_id,target_id) and other.student.display_name==target.display_name:
                    raise ValueError('Classroom display name conflict')
        rows.append(MergeEnrollment(_classroom(classroom),bool(e.active),None if peer is None else bool(peer.active)))
    return MergePreview(source,target,tuple(rows))

def preview_merge(database,source_id,target_id):
    with database.transaction() as tx:
        return _plan(tx,source_id,target_id)

def commit_merge(database,preview,*,confirmed=False):
    if confirmed is not True or not isinstance(preview,MergePreview):
        raise ValueError('Explicit merge confirmation and preview required')
    with management_transaction(database) as tx:
        m=tx.models
        source,target=preview.source,preview.target
        if _plan(tx,source.student_id,target.student_id)!=preview:
            raise ValueError('Merge preview changed; preview again')
        for row in preview.enrollments:
            cid=row.classroom.class_id
            if row.source_active:
                tx.update(m.ClassEnrollment,(cid,source.student_id),active=0)
            if row.target_active is None:
                tx.add(m.ClassEnrollment,class_id=cid,student_id=target.student_id,active=int(row.source_active))
            elif row.source_active and not row.target_active:
                tx.update(m.ClassEnrollment,(cid,target.student_id),active=1)
        if source.external_id and not target.external_id:
            tx.update(m.Student,source.student_id,external_id=None)
            tx.update(m.Student,target.student_id,external_id=source.external_id)
        tx.add(m.StudentMerge,source_id=source.student_id,target_id=target.student_id)
    return preview
