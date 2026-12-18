"""Explicit synthetic-only demo seed. Never run implicitly on application launch."""

from fundo.database.models import Classroom, Enrollment, Student
from fundo.database.store import Database

DEMO_CLASS_ID = "00000000-0000-4000-8000-000000000001"
DEMO_STUDENTS = {
    "00000000-0000-4000-8000-000000000011": "Demo Student A",
    "00000000-0000-4000-8000-000000000012": "Demo Student B",
    "00000000-0000-4000-8000-000000000013": "Demo Student C",
}


def seed_demo(db: Database) -> bool:
    """Seed once; never overwrite a classroom or students on repeat runs."""
    with db.transaction() as tx:
        if tx.get(Classroom, DEMO_CLASS_ID) is not None:
            return False
        tx.add(Classroom(id=DEMO_CLASS_ID, name="Demo Classroom", period="Demo"))
        tx.add_all(Student(id=key, display_name=name) for key, name in DEMO_STUDENTS.items())
        tx.flush()
        tx.add_all(Enrollment(classroom_id=DEMO_CLASS_ID, student_id=key)
                   for key in DEMO_STUDENTS)
    return True
