"""Immutable monotonic countdown state, independent of browser sessions."""
from dataclasses import dataclass
from math import ceil

@dataclass(frozen=True)
class Countdown:
    total: float
    deadline: float | None
    frozen: float = 0
    finished: bool = False

    def remaining(self, now):
        return max(0, self.deadline-now) if self.deadline is not None else self.frozen

    def seconds(self, now):
        return ceil(self.remaining(now))

    @property
    def paused(self):
        return self.deadline is None and not self.finished
