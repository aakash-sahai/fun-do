"""Resolve persistent master data before constructing the live controller."""
from dataclasses import dataclass
from database.roster import RosterStore
from database.question_banks import QuestionBankStore
from engine.demo_data import STUDENTS
from engine.randomizer import Randomizer

@dataclass(frozen=True)
class StartupData:
    class_id: int
    truth_id: int
    dare_id: int
    randomizer: Randomizer
    truth: object
    dare: object
    student_ids: tuple[int,...]

def load_startup(database, *, truth_bank_id=None, dare_bank_id=None,
                 truth_package=None, dare_package=None):
    roster=RosterStore(database)
    banks=QuestionBankStore(database)
    class_id=roster.seed_demo(STUDENTS)
    truth_id,dare_id=banks.seed_builtin()
    if truth_package is not None:
        truth_id=banks.import_truth(truth_package)
    elif truth_bank_id is not None:
        truth_id=banks.current_id(truth_bank_id,'TRUTH')
    if dare_package is not None:
        dare_id=banks.import_package(dare_package)
    elif dare_bank_id is not None:
        dare_id=banks.current_id(dare_bank_id,'DARE')
    if truth_id is None or dare_id is None:
        raise ValueError('Selected question bank not found or inactive')
    truth=banks.loaded_bank(truth_id)
    dare=banks.loaded_bank(dare_id)
    students=roster.roster(class_id)
    randomizer=Randomizer(tuple(s.display_name for s in students),truth.bank.questions,dare.bank.questions)
    return StartupData(class_id,truth_id,dare_id,randomizer,truth,dare,tuple(s.student_id for s in students))
