"""Master roster data. Stable IDs, explicit enrollment and non-destructive seeding."""
from dataclasses import dataclass

@dataclass(frozen=True)
class RosterStudent:
    student_id: int
    display_name: str
    external_id: str | None

class RosterStore:
    def __init__(self, database):
        self.database = database

    def create_class(self, name, period, academic_year=''):
        with self.database.transaction() as tx:
            return tx.add(tx.models.ClassRoom,class_name=name.strip(),period=period.strip(),
                          academic_year=academic_year.strip()).class_id

    def create_student(self, display_name, *, external_id=None, first_name=None, last_name=None):
        with self.database.transaction() as tx:
            return tx.add(tx.models.Student,display_name=display_name.strip(),external_id=external_id,
                          first_name=first_name,last_name=last_name).student_id

    def enroll(self, class_id, student_id, *, active=True):
        if type(active) is not bool:
            raise ValueError('Active must be boolean')
        with self.database.transaction() as tx:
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
            if hasattr(m,'BankCatalog') and tx.list(m.GameSession,filters={'status':'ACTIVE'}):
                raise RuntimeError('Roster seeding is locked during an active session')
            classroom=tx.add(m.ClassRoom,class_name='Demo',period='Demo')
            class_id=classroom.class_id
            for index,name in enumerate(names,1):
                external_id=f'__demo__:{index}'
                matches=tx.list(m.Student,filters={'external_id':external_id})
                student=matches[0] if matches else tx.add(m.Student,display_name=name,external_id=external_id)
                tx.add(m.ClassEnrollment,class_id=class_id,student_id=student.student_id)
            return class_id
