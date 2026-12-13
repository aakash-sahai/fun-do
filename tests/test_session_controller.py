import pytest
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from engine.state import Phase
from ui.game.leaderboard import leaderboard_rows

@pytest.fixture
def setup():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda delay,fn:pending.append(fn))
    return c,pending

@pytest.mark.parametrize('n',range(9))
def test_round(setup,n):
    c,pending=setup
    c.configure(n); c.start('APPC','2'); c.spin()
    selected=c.state.selection
    assert c.state.phase == Phase.SPINNING
    with pytest.raises(RuntimeError): c.spin()
    with pytest.raises(RuntimeError): c.complete_votes(1,0,0)
    pending.pop()()
    assert c.state.selection is selected
    c.end_response(); c.set_vote(2,1); c.submit_draft()
    expected = 0 if selected.mode == "Truth" else -100
    assert dict(c.state.scores)[selected.student]==expected
    assert any(row[1] == selected.student and row[2] == expected and row[3] for row in leaderboard_rows(c.state))
    with pytest.raises(RuntimeError): c.complete_votes(1,0,0)
    c.advance(); assert c.state.selection is None
    c.end(); assert c.state.phase == Phase.NO_SESSION

def test_subscribers(setup):
    c,pending=setup
    a=[]; b=[]
    stop=c.subscribe(a.append); c.subscribe(b.append)
    c.start('APPC','2'); c.spin(); stop(); pending.pop()()
    assert a[-1].phase == Phase.SPINNING
    assert b[-1].phase == Phase.QUESTION_REVEALED
    assert c.state == b[-1]

def test_stale_callback(setup):
    c,pending=setup
    c.start('APPC','2'); c.spin(); old=pending.pop(); old(); c.end_response(); c.skip_scoring(); c.advance(); c.spin(); old()
    assert c.state.phase == Phase.SPINNING
