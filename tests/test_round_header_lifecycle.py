from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from engine.state import Phase
from ui.game.leaderboard import leaderboard_rows


def setup_game():
    pending = []
    c = SessionController(Randomizer(STUDENTS, TRUTH, DARE), lambda d,f: pending.append((d,f)))
    c.start('APPC','2')
    return c,pending


def test_round_number_ready():
    c,p = setup_game()
    assert c.state.round_number == 1
    c.spin(); assert c.state.round_number == 1
    c.abort(); c.advance(); assert c.state.round_number == 2
    c.spin(); assert c.state.round_number == 2
    c.abort(); c.end(); assert c.state.round_number == 0


def test_student_reveal_at_first_stop():
    c,p = setup_game(); c.spin()
    assert not any(row[3] for row in leaderboard_rows(c.state))
    assert p[0][0] == 3 and p[1][0] == 5
    p[0][1]()
    assert c.state.phase == Phase.SPINNING
    assert sum(row[3] for row in leaderboard_rows(c.state)) == 1
    p[1][1]()
    assert c.state.phase == Phase.QUESTION_REVEALED
    assert c.state.student_revealed


def test_stale_student_stop():
    c,p = setup_game(); c.spin(); old = p[0][1]
    c.abort(); c.advance(); c.spin(); old()
    assert not c.state.student_revealed
    assert not any(row[3] for row in leaderboard_rows(c.state))
