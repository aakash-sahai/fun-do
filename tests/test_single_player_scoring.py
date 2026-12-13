import pytest
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.state import Phase


def round_for(mode, ghost=False):
    c = SessionController(Randomizer(STUDENTS, TRUTH, DARE), lambda d, f: None)
    c.start('APPC', '2')
    c.configure(8 if mode == 'Truth' else 0)
    c.set_present((STUDENTS[0],))
    for _ in range(100):
        c.spin()
        if c.state.selection.is_ghost == ghost:
            c._reveal(c.state.round_number, c.state.selection)
            c.end_response()
            return c
        c.abort()
        c.advance()
    pytest.fail('Could not select requested player')


@pytest.mark.parametrize('mode,index,score', [
    ('Truth',0,100), ('Truth',1,50), ('Truth',2,0),
    ('Dare',0,100), ('Dare',1,0), ('Dare',2,-100)])
def test_teacher_evaluation(mode,index,score):
    c = round_for(mode)
    selected = c.state.selection
    assert c.state.teacher_evaluation
    assert c.state.eligible_voters == 1
    c.evaluate_single_player(index, selection=selected)
    assert c.state.phase == Phase.ROUND_COMPLETE
    assert dict(c.state.scores)[STUDENTS[0]] == score
    with pytest.raises(RuntimeError):
        c.evaluate_single_player(index, selection=selected)


def test_ghost_no_score():
    c = round_for('Dare', ghost=True)
    assert c.state.phase == Phase.ROUND_COMPLETE
    assert not c.state.teacher_evaluation
    assert all(score == 0 for _, score in c.state.scores)


def test_skip():
    c = round_for('Truth')
    c.skip_scoring()
    assert c.state.round_score is None


def test_attendance_change_blocks_teacher_evaluation():
    c = round_for('Dare')
    selected = c.state.selection
    c.set_present(STUDENTS)
    with pytest.raises(RuntimeError):
        c.evaluate_single_player(0, selection=selected)
