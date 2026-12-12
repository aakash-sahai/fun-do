"""In-memory authoritative state; schedule and commands run on server IOLoop."""
from dataclasses import replace
from time import monotonic
from engine.scoring import normalized_score
from engine.state import State, Phase
from engine.randomizer import mode_labels

DURATIONS = (3,4,5)

class SessionController:
    def __init__(self, randomizer, schedule, clock=monotonic):
        self.randomizer = randomizer
        self.schedule = schedule
        self.clock = clock
        self.state = State()
        self._listeners = set()

    def subscribe(self, listener):
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def _publish(self, **changes):
        self.state = replace(self.state, revision=self.state.revision+1, **changes)
        for listener in tuple(self._listeners):
            try:
                listener(self.state)
            except Exception:
                import logging
                logging.exception('Session subscriber failed')

    def _require(self, *phases):
        if self.state.phase not in phases:
            raise RuntimeError(f'Command not allowed in {self.state.phase.value}')

    def start(self, class_name, period):
        self._require(Phase.NO_SESSION)
        if not class_name.strip() or not period.strip():
            raise ValueError('Class and period required')
        self._publish(phase=Phase.READY, class_name=class_name.strip(), period=period.strip(), scores=tuple((s,0) for s in self.randomizer.students), round_number=0, selection=None, present=self.randomizer.students, round_labels=())

    def configure(self, n):
        self._require(Phase.NO_SESSION, Phase.READY)
        mode_labels(n)
        if n != self.state.truth_sectors:
            self._publish(truth_sectors=n)

    def set_present(self, students):
        self._require(Phase.READY, Phase.SPINNING, Phase.QUESTION_REVEALED, Phase.RESPONDING, Phase.VOTING, Phase.ROUND_COMPLETE)
        students = tuple(students)
        if len(set(students)) != len(students) or not set(students) <= set(self.randomizer.students):
            raise ValueError("Invalid attendance")
        present = tuple(s for s in self.randomizer.students if s in students)
        if present != self.state.present:
            self._publish(present=present)

    def abort(self):
        self._require(Phase.SPINNING, Phase.QUESTION_REVEALED, Phase.RESPONDING, Phase.VOTING)
        self._publish(phase=Phase.ROUND_COMPLETE, selection=None, round_labels=())

    def spin(self):
        self._require(Phase.READY)
        selection = self.randomizer.select(self.state.truth_sectors, present=self.state.present)
        number = self.state.round_number+1
        self._publish(phase=Phase.SPINNING, selection=selection, round_number=number, started=self.clock(), round_labels=self.state.wheel_labels)
        self.schedule(max(DURATIONS), lambda: self._reveal(number, selection))

    def _reveal(self, number, selection):
        if self.state.phase == Phase.SPINNING and self.state.round_number == number and self.state.selection is selection:
            self._publish(phase=Phase.QUESTION_REVEALED)

    def complete(self, delta):
        self._require(Phase.QUESTION_REVEALED)
        if type(delta) is not int:
            raise ValueError('Integer score required')
        if self.state.selection.is_ghost:
            self._publish(phase=Phase.ROUND_COMPLETE)
            return
        student = self.state.selection.student
        self._publish(phase=Phase.ROUND_COMPLETE, scores=tuple((s,v+delta if s==student else v) for s,v in self.state.scores))

    def complete_votes(self, up, neutral, down):
        self._require(Phase.QUESTION_REVEALED)
        selection = self.state.selection
        if selection.is_ghost:
            raise ValueError("Ghost cannot receive votes")
        if selection.student not in self.state.present:
            raise ValueError("Selected student is absent; abort round")
        eligible = len(self.state.present) - 1
        self.complete(normalized_score(selection.mode, up, neutral, down, eligible))

    def advance(self):
        self._require(Phase.ROUND_COMPLETE)
        self._publish(phase=Phase.READY, selection=None, round_labels=())

    def end(self):
        self._require(Phase.READY, Phase.ROUND_COMPLETE)
        self._publish(phase=Phase.NO_SESSION, class_name='', period='', scores=(), selection=None, round_number=0, present=(), round_labels=())
