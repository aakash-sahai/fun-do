import pytest
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.state import Phase

@pytest.fixture
def game():
    now=[100.0]; pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f),clock=lambda:now[0])
    c.start('APPC','2')
    return c,now,pending

@pytest.mark.parametrize('n,duration',[(0,180),(8,60)])
def test_duration(game,n,duration):
    c,now,p=game; c.configure(n); c.spin(); assert c.state.timer is None
    p.pop()(); assert c.state.timer.seconds(now[0])==duration
    now[0]+=duration; p.pop()(); assert c.state.phase==Phase.VOTING
    assert c.state.timer.finished; c.set_vote(0,1); c.submit_draft(); assert c.state.timer is None

def test_pause_resume_extend(game):
    c,now,p=game; c.configure(8); c.spin(); p.pop()(); old=p.pop()
    now[0]+=10; c.pause_timer(); now[0]+=100; old()
    assert c.state.timer.seconds(now[0])==50
    c.extend_timer(); assert c.state.timer.seconds(now[0])==80
    c.resume_timer(); now[0]+=20; assert c.state.timer.seconds(now[0])==60
    c.extend_timer(); assert c.state.timer.seconds(now[0])==90
    p.pop(0)(); assert c.state.phase==Phase.QUESTION_REVEALED
    c.end_response(); assert c.state.phase==Phase.VOTING

def test_abort(game):
    c,now,p=game; c.spin(); p.pop()(); old=p.pop(); c.abort(); c.advance(); c.spin(); p.pop()(); now[0]+=200; old()
    assert c.state.phase==Phase.QUESTION_REVEALED

def test_invalid_controls(game):
    c,_,_=game
    for fn in (c.pause_timer,c.resume_timer,c.extend_timer,c.end_response):
        with pytest.raises(RuntimeError): fn()
