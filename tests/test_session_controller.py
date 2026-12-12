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
    with pytest.raises(RuntimeError): c.complete(1)
    pending.pop()()
    assert c.state.selection is selected
    c.complete(-2)
    assert dict(c.state.scores)[selected.student]==-2
    assert leaderboard_rows(c.state)[-1][3]
    with pytest.raises(RuntimeError): c.complete(1)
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
    c.start('APPC','2'); c.spin(); old=pending.pop(); old(); c.complete(0); c.advance(); c.spin(); old()
    assert c.state.phase == Phase.SPINNING
