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
            if not active:
                _protect_demo(row)
            if active:
                names=[e.student.display_name for e in tx.list(tx.models.ClassEnrollment,
                    filters={'class_id':class_id,'active':1})]
                if len(names)!=len(set(names)):
                    raise ValueError('Classroom display names must be unique')
            return _classroom(tx.update(model,class_id,active=int(active)))

    def create_student(self, display_name, *, external_id=None, first_name=None, last_name=None):
        with management_transaction(self.database) as tx:
            return tx.add(tx.models.Student,display_name=display_name.strip(),external_id=external_id,
                          first_name=first_name,last_name=last_name).student_id

    def enroll(self, class_id, student_id, *, active=True):
        if type(active) is not bool:
            raise ValueError('Active must be boolean')
        with management_transaction(self.database) as tx:
            model=tx.models.ClassEnrollment
            if tx.get(model,(class_id,student_id)) is None:
                tx.add(model,class_id=class_id,student_id=student_id,active=int(active))
            else:
                tx.update(model,(class_id,student_id),active=int(active))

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
