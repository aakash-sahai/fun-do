"""Atomic application of an explicitly confirmed roster preview."""
from dataclasses import dataclass
from database.management import management_transaction
from database.roster_preview import ImportPreview, plan_import
from database.roster import _validate_enrollment_label

class StaleRosterPreview(ValueError):
    """Relevant master data changed; obtain a fresh preview."""

@dataclass(frozen=True)
class ImportResult:
    class_id: int
    created: int
    enrolled: int
    reactivated: int
    unchanged: int

def commit_import(database,preview,*,confirmed=False):
    """Apply all preview rows in one serialized v4 transaction."""
    if confirmed is not True:
        raise ValueError('Explicit import confirmation required')
    if not isinstance(preview,ImportPreview) or not preview.can_commit:
        raise ValueError('Valid import preview required')
    if not hasattr(database.models,'BankCatalog'):
        raise ValueError('Roster import requires schema v4')
    with management_transaction(database) as tx:
        current=plan_import(tx,preview.classroom.class_id,
                            tuple(row.source for row in preview.rows))
        if current!=preview or not current.can_commit:
            raise StaleRosterPreview('Roster preview changed; preview again')
        m=tx.models
        cid=current.classroom.class_id
        counts=dict.fromkeys(('CREATE','ENROLL','REACTIVATE','UNCHANGED'),0)
        for row in current.rows:
            if row.action=='CREATE':
                source=row.source
                sid=tx.add(m.Student,display_name=source.display_name,
                           external_id=source.external_id,first_name=source.first_name,
                           last_name=source.last_name).student_id
                _validate_enrollment_label(tx,cid,sid,source.display_name)
                tx.add(m.ClassEnrollment,class_id=cid,student_id=sid,active=1)
            elif row.action in ('ENROLL','REACTIVATE'):
                sid=row.student.student_id
                _validate_enrollment_label(tx,cid,sid,row.student.display_name)
                if row.action=='ENROLL':
                    tx.add(m.ClassEnrollment,class_id=cid,student_id=sid,active=1)
                else:
                    tx.update(m.ClassEnrollment,(cid,sid),active=1)
            elif row.action!='UNCHANGED':
                raise ValueError('Invalid import action')
            counts[row.action]+=1
        result=ImportResult(cid,counts['CREATE'],counts['ENROLL'],
                            counts['REACTIVATE'],counts['UNCHANGED'])
    return result
