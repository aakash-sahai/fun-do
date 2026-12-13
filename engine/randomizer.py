"""Pure selection logic; no UI or database dependencies."""
from dataclasses import dataclass
import random


from engine.question_bank import Question

@dataclass(frozen=True)
class Selection:
    student: str
    mode: str
    question: Question
    student_index: int
    mode_index: int
    question_slot: int
    is_ghost: bool = False

def mode_labels(n):
    if type(n) is not int or not 0 <= n <= 8:
        raise ValueError('Truth sector count must be an integer from 0 to 8')
    return tuple('Truth' if (i+1)*n//8 > i*n//8 else 'Dare' for i in range(8))

class Randomizer:
    def __init__(self, students, truth, dare, *, rng=None, slots=12):
        self.students = tuple(students)
        self.banks = {'Truth': tuple(truth), 'Dare': tuple(dare)}
        self.rng = rng if rng is not None else random.Random()
        self.slots = slots
        self.reset_questions()
        if len(self.students) < 2 or len(set(self.students)) != len(self.students):
            raise ValueError('Need at least two distinct student labels')
        if any(not isinstance(s, str) or not s.strip() for s in self.students):
            raise ValueError('Invalid student label')
        if not isinstance(slots, int) or slots < 2:
            raise ValueError('Need at least two slots')
        for mode, bank in self.banks.items():
            if not bank or any(q.mode != mode or not q.code or not q.prompt for q in bank):
                raise ValueError(f'Invalid or empty {mode} bank')
            if len({q.code for q in bank}) != len(bank):
                raise ValueError('Duplicate question code')

    def reset_questions(self):
        self._used = {'Truth': set(), 'Dare': set()}

    def mark_revealed(self, selection):
        used = self._used[selection.mode]
        if len(used) == len(self.banks[selection.mode]):
            used.clear()
        used.add(selection.question.code)

    def select(self, truth_sectors=4, *, present=None, repeat_questions=True):
        students = self.students if present is None else tuple(present)
        if not students:
            raise ValueError("No students present")
        ghost = len(students) == 1
        if ghost:
            students += ("Ghost",)
        labels = mode_labels(truth_sectors)
        student_index = self.rng.randrange(len(students))
        mode_index = self.rng.randrange(8)
        mode = labels[mode_index]
        bank = self.banks[mode]
        if not repeat_questions:
            bank = tuple(q for q in bank if q.code not in self._used[mode]) or bank
        question = self.rng.choice(bank)
        return Selection(students[student_index], mode, question,
                         student_index, mode_index, self.rng.randrange(self.slots), ghost and student_index == 1)
