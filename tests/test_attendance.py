import pytest
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from engine.state import Phase
from ui.game.leaderboard import leaderboard_rows

class FixedRandom:
    def __init__(self, index): self.index = index
    def randrange(self, n): return self.index % n
    def choice(self, seq): return seq[0]

def make_attendance_controller(index=0):
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE,rng=FixedRandom(index)),lambda d,f:pending.append(f))
    c.start('APPC','4')
    return c,pending

def test_empty_attendance():
    c,_=make_attendance_controller(); c.set_present(())
    assert c.state.wheel_labels == ('Ghost','Ghost')
    with pytest.raises(ValueError): c.spin()
    assert c.state.phase == Phase.READY
    assert len(c.state.scores)==len(STUDENTS)

@pytest.mark.parametrize('index',[0,1])
def test_single_student(index):
    c,p=make_attendance_controller(index); c.set_present((STUDENTS[0],)); c.spin()
    assert c.state.selection.is_ghost == bool(index)
    assert c.state.round_labels == (STUDENTS[0],'Ghost')
    p.pop()(); c.end_response()
    if not index:
        assert c.state.teacher_evaluation
        c.evaluate_single_player(0, selection=c.state.selection)
    assert sum(dict(c.state.scores).values()) == (0 if index else 100)
    assert sum(row[3] for row in leaderboard_rows(c.state)) == (0 if index else 1)

def test_frozen_wheel_and_return():
    c,p=make_attendance_controller(); c.spin(); selection=c.state.selection
    c.set_present((STUDENTS[-1],)); assert c.state.round_labels==tuple(STUDENTS)
    assert c.state.selection is selection
    p.pop()(); c.end_response(); c.abort(); c.advance()
    assert c.state.wheel_labels==(STUDENTS[-1],'Ghost')
    c.set_present(STUDENTS); assert c.state.wheel_labels==tuple(STUDENTS)
    assert dict(c.state.scores)[selection.student]==0

def test_abort_stale_callback():
    c,p=make_attendance_controller(); c.spin(); old=p.pop(); c.abort(); c.advance(); c.spin(); old()
    assert c.state.phase==Phase.SPINNING
    p.pop()(); assert c.state.phase==Phase.QUESTION_REVEALED

@pytest.mark.parametrize('bad',[('unknown',),(STUDENTS[0],STUDENTS[0])])
def test_invalid_attendance(bad):
    c,_=make_attendance_controller()
    with pytest.raises(ValueError): c.set_present(bad)
    assert c.state.present==tuple(STUDENTS)

def test_reset():
    c,_=make_attendance_controller(); c.set_present(()); c.end(); c.start('Other','5')
    assert c.state.present==tuple(STUDENTS)
