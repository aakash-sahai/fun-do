from types import SimpleNamespace
import pytest
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.state import Phase


def controller():
    return SessionController(Randomizer(STUDENTS, TRUTH, DARE), lambda d, f: None, clock=lambda: 100)


def selection(mode="Dare", minutes=None):
    return SimpleNamespace(mode=mode, question=SimpleNamespace(time_minutes=minutes))


def test_precedence():
    c = controller()
    c.configure_timers(0.5, 4)
    assert c.response_duration(selection("Truth", 9)) == 30
    assert c.response_duration(selection()) == 240
    c.loaded_dare_bank = SimpleNamespace(bank=SimpleNamespace(default_time_minutes=2))
    assert c.response_duration(selection()) == 120
    assert c.response_duration(selection(minutes=1.5)) == 90
    c.configure_timers(0.5, 4, True)
    assert c.response_duration(selection(minutes=1.5)) == 240


@pytest.mark.parametrize("value", [0, -1, True, None, float("nan"), 0.001])
def test_invalid_duration(value):
    c = controller()
    with pytest.raises(ValueError):
        c.configure_timers(value, 3)
    assert c.state.truth_duration == 60


def test_round_lock_and_reveal():
    c = controller()
    c.configure_timers(2, 4, True)
    c.start("APPC", "2")
    c.configure(0)
    c.spin()
    with pytest.raises(RuntimeError):
        c.configure_timers(1, 3)
    c._reveal(c.state.round_number, c.state.selection)
    assert c.state.timer.total == 240
    c.end_response()
    with pytest.raises(RuntimeError):
        c.configure_timers(1, 3)
    c.skip_scoring()
    c.configure_timers(1, 3)
    c.advance()
    assert c.state.dare_duration == 180
