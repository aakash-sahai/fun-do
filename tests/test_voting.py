import pytest
from engine.session_controller import SessionController
from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.state import Phase

@pytest.fixture
def game():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f))
    c.start('Class','2'); c.configure(8); c.spin(); pending.pop()()
    return c

def test_no_early_vote(game):
    with pytest.raises(RuntimeError): game.complete_votes(1,0,0)

def test_preview_and_submit(game):
    game.end_response(); assert game.preview_votes(1,1,0)==75
    assert sum(dict(game.state.scores).values())==0
    game.complete_votes(1,1,0)
    assert game.state.round_score==75 and game.state.round_votes==(1,1,0)
    assert sum(dict(game.state.scores).values())==75
    with pytest.raises(RuntimeError): game.complete_votes(1,1,0)
    game.advance(); assert game.state.round_score is None

def test_attendance(game):
    game.end_response(); s=game.state.selection.student
    game.set_present((s,)); assert game.state.eligible_voters==1
    assert game.state.teacher_evaluation
    assert game.preview_votes(1,0,0)==100
    with pytest.raises(ValueError): game.complete_votes(2,0,0)
    game.set_present(tuple(x for x in STUDENTS if x!=s))
    assert not game.state.teacher_evaluation
    with pytest.raises(ValueError): game.complete_votes(1,0,0)
    game.abort(); assert sum(dict(game.state.scores).values())==0

def test_skip(game):
    game.end_response(); game.skip_scoring()
    assert game.state.phase==Phase.ROUND_COMPLETE and game.state.round_score is None
    assert sum(dict(game.state.scores).values())==0

def test_zero_votes(game):
    game.end_response()
    with pytest.raises(ValueError): game.complete_votes(0,0,0)
    assert game.state.phase==Phase.VOTING

def test_draft_shared_and_submit(game):
    game.end_response()
    snapshots=[]
    game.subscribe(snapshots.append)
    game.set_vote(0,1); game.set_vote(1,1)
    assert snapshots[-1].draft_votes == game.state.draft_votes == (1,1,0)
    assert sum(dict(game.state.scores).values()) == 0
    game.submit_draft()
    assert game.state.round_votes == (1,1,0)
    assert game.state.round_score == 75
    assert game.state.draft_votes == (0,0,0)
    with pytest.raises(RuntimeError): game.submit_draft()

@pytest.mark.parametrize('finish', ['abort','skip_scoring'])
def test_draft_discard(game, finish):
    game.end_response(); game.set_vote(0,1)
    getattr(game,finish)()
    assert game.state.draft_votes == (0,0,0)
    game.advance(); assert game.state.draft_votes == (0,0,0)

def test_draft_attendance_and_validation(game):
    game.end_response(); game.set_vote(0,2)
    game.set_present((game.state.selection.student,))
    assert game.state.draft_votes == (2,0,0)
    with pytest.raises(ValueError): game.submit_draft()
    with pytest.raises(ValueError): game.set_vote(0,-1)
    with pytest.raises(RuntimeError): game.set_vote(0,1,selection=object())
    game.set_present(STUDENTS); game.submit_draft()
    assert game.state.round_score == 100

def test_stale_submission_after_next_round(game):
    old=game.state.selection
    game.end_response(); game.skip_scoring(); game.advance()
    game.spin(); game._reveal(game.state.round_number,game.state.selection)
    game.end_response(); game.set_vote(0,1)
    with pytest.raises(RuntimeError): game.submit_draft(selection=old)
    assert game.state.draft_votes == (1,0,0)
    assert sum(dict(game.state.scores).values()) == 0
    game.submit_draft(selection=game.state.selection)
    assert game.state.round_score == 100
