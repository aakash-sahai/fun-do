import pytest
from engine.scoring import normalized_score
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from ui.game.leaderboard import row_color, PRESENT, ABSENT, SELECTED

@pytest.mark.parametrize('mode,counts,expected', [('Truth',(4,2,1),71),('Dare',(4,2,1),43),('Truth',(0,3,0),50),('Dare',(0,3,0),0),('Truth',(0,0,3),0),('Dare',(0,0,3),-100),('Truth',(3,0,0),100),('Dare',(3,0,0),100)])
def test_weights(mode,counts,expected):
    assert normalized_score(mode,*counts,10)==expected

@pytest.mark.parametrize('args',[('Truth',0,0,0,3),('Dare',2,2,2,5),('Truth',-1,2,0,3),('Dare',1.0,0,0,3),('Truth',True,0,0,3),('other',1,0,0,3),('Truth',1,0,0,-1)])
def test_invalid(args):
    with pytest.raises(ValueError): normalized_score(*args)

def test_controller():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f))
    c.configure(0); c.start('Class','2'); c.spin(); pending.pop()()
    s=c.state.selection.student
    assert row_color(c.state,s,True)==SELECTED
    c.end_response()
    with pytest.raises(ValueError): c.complete_votes(8,0,0)
    with pytest.raises(ValueError): c.complete_votes(float('nan'),0,0)
    c.complete_votes(1,0,2)
    assert dict(c.state.scores)[s]==-33
    assert row_color(c.state,s,True)==PRESENT
    with pytest.raises(RuntimeError): c.complete_votes(1,0,0)
    c.advance(); c.set_present(tuple(x for x in STUDENTS if x!=s))
    assert row_color(c.state,s,False)==ABSENT
    assert dict(c.state.scores)[s]==-33

def test_vote_score_integer():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f))
    c.configure(8); c.start('Class','2'); c.spin(); pending.pop()(); s=c.state.selection.student; c.end_response()
    with pytest.raises(ValueError): c.complete_votes(71.42857142857143,0,0)
    with pytest.raises(ValueError): c.complete_votes(True,0,0)
    c.set_vote(0,4); c.set_vote(1,2); c.set_vote(2,1); c.submit_draft()
    assert dict(c.state.scores)[s]==71
    assert type(dict(c.state.scores)[s]) is int

@pytest.mark.parametrize('mode,counts,expected', [('Truth',(1,3,0),63),('Dare',(1,7,0),13),('Dare',(0,7,1),-13),('Truth',(1,2,4),29),('Dare',(1,2,4),-43)])
def test_rounding(mode,counts,expected):
    result=normalized_score(mode,*counts,10)
    assert result == expected
    assert type(result) is int
