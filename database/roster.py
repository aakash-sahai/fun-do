"""Master roster data. Stable IDs, explicit enrollment and non-destructive seeding."""
from dataclasses import dataclass
from database.management import management_transaction, require_management_unlocked

@dataclass(frozen=True)
class Classroom:
    class_id: int
    class_name: str
    period: str
    academic_year: str
    active: bool

def _classroom(row):
    return Classroom(row.class_id,row.class_name,row.period,row.academic_year,bool(row.active))

def _class_fields(name, period, academic_year):
    if not all(isinstance(value,str) for value in (name,period,academic_year)):
        raise ValueError('Classroom fields must be text')
    name,period,academic_year=(value.strip() for value in (name,period,academic_year))
    if not name or not period:
        raise ValueError('Class name and period are required')
    return dict(class_name=name,period=period,academic_year=academic_year)

def _protect_demo(row):
    # Startup still depends on this reserved classroom until M7.6.
    if (row.class_name,row.period,row.academic_year)==('Demo','Demo',''):
        raise ValueError('Demo classroom is reserved until session selection is available')

@dataclass(frozen=True)
class RosterStudent:
    student_id: int
    display_name: str
    external_id: str | None

@dataclass(frozen=True)
class StudentRecord:
    student_id: int
    display_name: str
    external_id: str | None
    first_name: str | None
    last_name: str | None

def merged_ids(tx):
    return {r.source_id for r in tx.list(tx.models.StudentMerge)} if hasattr(tx.models,'StudentMerge') else set()

def _student(row):
    return StudentRecord(row.student_id,row.display_name,row.external_id,row.first_name,row.last_name)

def _student_fields(display_name, external_id, first_name, last_name):
    if not isinstance(display_name,str) or not display_name.strip():
        raise ValueError('Student display name is required')
    fields=dict(display_name=display_name.strip())
    for key,value in (('external_id',external_id),('first_name',first_name),('last_name',last_name)):
        if value is not None and not isinstance(value,str):
            raise ValueError(f'{key} must be text or None')
        fields[key]=value.strip() or None if value is not None else None
    return fields

def _validate_student_label(tx, student_id, display_name):
    m=tx.models
    for enrollment in tx.list(m.ClassEnrollment,filters={'student_id':student_id,'active':1}):
        if not tx.require(m.ClassRoom,enrollment.class_id).active:
            continue
        _validate_enrollment_label(tx,enrollment.class_id,student_id,display_name)

@dataclass(frozen=True)
class EnrollmentRecord:
    class_id: int
    student: StudentRecord
    active: bool

def _enrollment(row):
    return EnrollmentRecord(row.class_id,_student(row.student),bool(row.active))

def _validate_enrollment_label(tx, class_id, student_id, display_name):
    for peer in tx.list(tx.models.ClassEnrollment,filters={'class_id':class_id,'active':1}):
        if peer.student_id!=student_id and peer.student.display_name==display_name:
            raise ValueError('Classroom display names must be unique')

class RosterStore:
    def __init__(self, database):
        self.database = database

    def create_class(self, name, period, academic_year=''):
        with management_transaction(self.database) as tx:
            fields=_class_fields(name,period,academic_year)
            if hasattr(tx.models,'BankCatalog') and tuple(fields.values())==('Demo','Demo',''):
                raise ValueError('Demo classroom identity is reserved')
            return tx.add(tx.models.ClassRoom,**fields).class_id

    def get_class(self, class_id):
        with self.database.transaction() as tx:
            return _classroom(tx.require(tx.models.ClassRoom,class_id))

    def list_classes(self, *, include_archived=False):
        if type(include_archived) is not bool:
            raise ValueError('Include archived must be boolean')
        with self.database.transaction() as tx:
            model=tx.models.ClassRoom
            return tuple(_classroom(row) for row in tx.list(model,
                filters={} if include_archived else {'active':1},
                order_by=(model.class_name,model.period,model.academic_year,model.class_id)))

    def edit_class(self, class_id, name, period, academic_year=''):
        with management_transaction(self.database) as tx:
            model=tx.models.ClassRoom
            row=tx.require(model,class_id)
            _protect_demo(row)
            fields=_class_fields(name,period,academic_year)
            if tuple(fields.values())==('Demo','Demo',''):
                raise ValueError('Demo classroom identity is reserved')
            return _classroom(tx.update(model,class_id,**fields))

    def archive_class(self, class_id):
        return self._set_class_active(class_id,False)

    def restore_class(self, class_id):
        return self._set_class_active(class_id,True)

    def _set_class_active(self, class_id, active):
        with management_transaction(self.database) as tx:
            model=tx.models.ClassRoom
            row=tx.require(model,class_id)
            if active:
                names=[e.student.display_name for e in tx.list(tx.models.ClassEnrollment,
                    filters={'class_id':class_id,'active':1})]
                if len(names)!=len(set(names)):
                    raise ValueError('Classroom display names must be unique')
            return _classroom(tx.update(model,class_id,active=int(active)))

    def create_student(self, display_name, *, external_id=None, first_name=None, last_name=None):
        with management_transaction(self.database) as tx:
            fields=_student_fields(display_name,external_id,first_name,last_name)
            if hasattr(tx.models,'BankCatalog') and (fields['external_id'] or '').startswith('__demo__:'):
                raise ValueError('Demo external IDs are reserved')
            return tx.add(tx.models.Student,**fields).student_id

    def get_student(self, student_id):
        with self.database.transaction() as tx:
            return _student(tx.require(tx.models.Student,student_id))

    def search_students(self, query=''):
        if not isinstance(query,str):
            raise ValueError('Search query must be text')
        query=query.strip().casefold()
        with self.database.transaction() as tx:
            rows=tx.list(tx.models.Student)
            archived=merged_ids(tx)
            matches=[_student(row) for row in rows if row.student_id not in archived and any(
                query in (value or '').casefold() for value in
                (row.display_name,row.external_id,row.first_name,row.last_name))]
            return tuple(sorted(matches,key=lambda s:(s.display_name.casefold(),s.student_id)))

    def edit_student(self, student_id, **changes):
        allowed={'display_name','external_id','first_name','last_name'}
        if not changes or changes.keys()-allowed:
            raise ValueError('Provide valid student fields to edit')
        with management_transaction(self.database) as tx:
            model=tx.models.Student
            row=tx.require(model,student_id)
            if student_id in merged_ids(tx):
                raise ValueError('Student is merged')
            fields=_student_fields(**{key:changes.get(key,getattr(row,key)) for key in allowed})
            if hasattr(tx.models,'BankCatalog'):
                if (row.external_id or '').startswith('__demo__:'):
                    raise ValueError('Demo student identity is reserved until session selection is available')
                if (fields['external_id'] or '').startswith('__demo__:'):
                    raise ValueError('Demo external IDs are reserved')
                _validate_student_label(tx,student_id,fields['display_name'])
            return _student(tx.update(model,student_id,**fields))

    def enroll(self, class_id, student_id, *, active=True):
        """Upsert an enrollment; deactivation preserves its identity."""
        if type(active) is not bool:
            raise ValueError('Active must be boolean')
        with management_transaction(self.database) as tx:
            m=tx.models
            model=m.ClassEnrollment
            if active and student_id in merged_ids(tx):
                raise ValueError('Student is merged')
            if hasattr(m,'BankCatalog'):
                classroom=tx.require(m.ClassRoom,class_id)
                student=tx.require(m.Student,student_id)
                if active and not classroom.active:
                    raise ValueError('Cannot activate enrollment in an archived classroom')
                if active:
                    _validate_enrollment_label(tx,class_id,student_id,student.display_name)
                # Preserve startup viability until explicit class selection.
                if (classroom.class_name,classroom.period,classroom.academic_year)==('Demo','Demo',''):
                    existing=tx.get(model,(class_id,student_id))
                    if existing is None or bool(existing.active)!=active:
                        raise ValueError('Demo classroom enrollment is reserved until session selection is available')
            if tx.get(model,(class_id,student_id)) is None:
                row=tx.add(model,class_id=class_id,student_id=student_id,active=int(active))
            else:
                row=tx.update(model,(class_id,student_id),active=int(active))
            return _enrollment(row)

    def get_enrollment(self, class_id, student_id):
        with self.database.transaction() as tx:
            return _enrollment(tx.require(tx.models.ClassEnrollment,(class_id,student_id)))

    def list_enrollments(self, class_id, *, include_inactive=False):
        if type(include_inactive) is not bool:
            raise ValueError('Include inactive must be boolean')
        with self.database.transaction() as tx:
            m=tx.models
            tx.require(m.ClassRoom,class_id)
            filters={'class_id':class_id}
            if not include_inactive:
                filters['active']=1
            return tuple(_enrollment(row) for row in tx.list(m.ClassEnrollment,
                filters=filters,order_by=(m.ClassEnrollment.student_id,)))

    def deactivate_enrollment(self, class_id, student_id):
        return self._change_enrollment(class_id,student_id,False)

    def reactivate_enrollment(self, class_id, student_id):
        return self._change_enrollment(class_id,student_id,True)

    def _change_enrollment(self, class_id, student_id, active):
        with management_transaction(self.database) as tx:
            m=tx.models
            row=tx.require(m.ClassEnrollment,(class_id,student_id))
            classroom=tx.require(m.ClassRoom,class_id)
            if active:
                if student_id in merged_ids(tx):
                    raise ValueError('Student is merged')
                if not classroom.active:
                    raise ValueError('Cannot activate enrollment in an archived classroom')
                _validate_enrollment_label(tx,class_id,student_id,row.student.display_name)
            if (classroom.class_name,classroom.period,classroom.academic_year)==('Demo','Demo','') and bool(row.active)!=active:
                raise ValueError('Demo classroom enrollment is reserved until session selection is available')
            return _enrollment(tx.update(m.ClassEnrollment,(class_id,student_id),active=int(active)))

    def roster(self, class_id):
        with self.database.transaction() as tx:
            m=tx.models
            classroom=tx.require(m.ClassRoom,class_id)
            if not classroom.active:
                return ()
            return tuple(RosterStudent(e.student_id,e.student.display_name,e.student.external_id)
                         for e in tx.list(m.ClassEnrollment,filters={'class_id':class_id,'active':1},
                                          order_by=(m.ClassEnrollment.student_id,)))

    def seed_demo(self, names):
        """Seed only a new demo class; never overwrite an existing roster."""
        with self.database.transaction(immediate=hasattr(self.database.models,'BankCatalog')) as tx:
            m=tx.models
            existing=tx.list(m.ClassRoom,filters={'class_name':'Demo','period':'Demo','academic_year':''})
            if existing:
                return existing[0].class_id
            require_management_unlocked(tx)
            classroom=tx.add(m.ClassRoom,class_name='Demo',period='Demo')
            class_id=classroom.class_id
            for index,name in enumerate(names,1):
                external_id=f'__demo__:{index}'
                matches=tx.list(m.Student,filters={'external_id':external_id})
                student=matches[0] if matches else tx.add(m.Student,display_name=name,external_id=external_id)
                tx.add(m.ClassEnrollment,class_id=class_id,student_id=student.student_id)
            return class_id
