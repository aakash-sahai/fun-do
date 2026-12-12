"""Coordinate three independent M1 wheels in one Bokeh document."""
import math
from engine.randomizer import mode_labels

class WheelCoordinator:
    def __init__(self, randomizer, student, mode, question):
        self.randomizer = randomizer
        self.wheels = (student, mode, question)
        self.busy = False
        self._generation = 0
        self._failed = False

    def spin(self, document, *, truth_sectors=4, durations=(3,4,5), fps=30,
             on_stop=None, on_complete=None, on_error=None):
        if self.busy or any(w.spinning for w in self.wheels):
            raise RuntimeError('Selection already running')
        if len(durations) != 3 or any(not math.isfinite(d) or d <= 0 for d in durations) or not 1 <= fps <= 60:
            raise ValueError('Invalid durations or FPS')
        expected = (self.randomizer.students, mode_labels(truth_sectors),
                    tuple(f'Slot {i+1}' for i in range(self.randomizer.slots)))
        if any(tuple(w.labels) != labels for w, labels in zip(self.wheels, expected)):
            raise ValueError('Wheel labels do not match selection configuration')
        selection = self.randomizer.select(truth_sectors)
        indices = (selection.student_index, selection.mode_index, selection.question_slot)
        self.busy = True
        self._generation += 1
        generation = self._generation
        completed = set()
        self._failed = False

        def done(which, index, label):
            if generation != self._generation or self._failed or which in completed:
                return
            if index != indices[which] or label != expected[which][index]:
                self._failed = True
                self.busy = False
                if on_error:
                    on_error(RuntimeError('Unexpected wheel outcome'))
                return
            completed.add(which)
            if on_stop:
                on_stop(which, label)
            if len(completed) == 3:
                self.busy = False
                if on_complete:
                    on_complete(selection)

        try:
            for which, wheel in enumerate(self.wheels):
                wheel.spin(document, index=indices[which], duration=durations[which], fps=fps,
                           on_complete=lambda i,l,w=which: done(w,i,l))
        except Exception:
            self._failed = True
            self.busy = False
            raise
