from dataclasses import dataclass
from enum import Enum
from engine.randomizer import Selection
from engine.timer import Countdown

class Phase(str, Enum):
    NO_SESSION='NO_SESSION'
    READY='READY'
    SPINNING='SPINNING'
    QUESTION_REVEALED='QUESTION_REVEALED'
    RESPONDING='RESPONDING'
    VOTING='VOTING'
    ROUND_COMPLETE='ROUND_COMPLETE'

@dataclass(frozen=True)
class State:
    phase: Phase = Phase.NO_SESSION
    class_name: str = ''
    period: str = ''
    scores: tuple[tuple[str,int], ...] = ()
    truth_sectors: int = 4
    round_number: int = 0
    selection: Selection | None = None
    student_revealed: bool = False
    started: float = 0
    revision: int = 0
    present: tuple[str, ...] = ()
    timer: Countdown | None = None
    round_labels: tuple[str, ...] = ()

    truth_duration: int = 60
    dare_duration: int = 180
    override_dare_duration: bool = False

    draft_votes: tuple[int, int, int] = (0, 0, 0)
    round_score: int | None = None
    round_votes: tuple[int, int, int] | None = None

    @property
    def teacher_evaluation(self):
        return bool(self.selection and not self.selection.is_ghost
                    and self.present == (self.selection.student,))

    @property
    def eligible_voters(self):
        if not self.selection or self.selection.is_ghost:
            return 0
        return 1 if self.teacher_evaluation else len(self.present) - int(self.selection.student in self.present)

    @property
    def wheel_labels(self):
        if self.selection is not None:
            return self.round_labels
        return self.present + ("Ghost",) * max(0, 2-len(self.present))

    @property
    def leaderboard(self):
        return tuple(sorted(self.scores, key=lambda x: (-x[1], x[0].casefold())))
