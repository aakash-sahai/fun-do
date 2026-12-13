from pathlib import Path
import pytest
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.question_bank_loader import load_bank
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from engine.state import Phase


class FixedRandom:
    def randrange(self, n):
        return 0

    def choice(self, seq):
        return seq[-1]


@pytest.mark.parametrize('imported', [False, True])
def test_complete_session(imported):
    loaded = load_bank(Path('data/dare_qb/APPC_Sample_QB.zip')) if imported else None
    pending = []
    c = SessionController(Randomizer(STUDENTS, TRUTH, loaded.bank.questions if loaded else DARE,
                                     rng=FixedRandom()), lambda d, f: pending.append(f))
    c.loaded_dare_bank = loaded
    c.configure_timers(0.5, 4, True)
    c.start('APPC', '2')
    c.configure(0)
    c.spin()
    pending.pop()()
    assert c.state.timer.total == 240
    c.end_response()
    c.complete_votes(1, 0, 0)
    assert dict(c.state.scores)[STUDENTS[0]] == 100
    c.advance()
    c.configure(8)
    c.set_present((STUDENTS[0],))
    c.spin()
    pending.pop()()
    assert c.state.timer.total == 30
    c.end_response()
    c.evaluate_single_player(1, selection=c.state.selection)
    assert dict(c.state.scores)[STUDENTS[0]] == 150
    c.end()
    c.start('APPC', '3')
    assert c.state.phase == Phase.READY
    assert all(score == 0 for _, score in c.state.scores)
    assert c.state.truth_duration == 30
