from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from ui.session_binding import bind

class Document:
    def __init__(self): self.queue=[]
    def add_next_tick_callback(self,fn): self.queue.append(fn)
    def on_session_destroyed(self,fn): self.close=fn
    def flush(self):
        while self.queue: self.queue.pop(0)()

def test_document_sync_and_refresh():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f))
    a,b=Document(),Document(); x,y=[],[]
    bind(c,a,x.append); bind(c,b,y.append)
    c.start('APPC','2'); c.spin(); a.flush(); b.flush()
    assert x[-1]==y[-1]==c.state
    b.close(None); pending.pop()(); a.flush()
    fresh=Document(); z=[]; bind(c,fresh,z.append)
    assert z[-1]==x[-1]==c.state
    assert y[-1]!=c.state

def test_vote_refresh_and_out_of_order_notifications():
    pending=[]
    c=SessionController(Randomizer(STUDENTS,TRUTH,DARE),lambda d,f:pending.append(f))
    a=Document(); seen=[]; bind(c,a,seen.append)
    c.configure(8); c.start('APPC','2'); c.spin(); pending.pop()(); c.end_response()
    c.set_vote(0,1); c.set_vote(1,1)
    a.queue.reverse(); a.flush()
    assert seen[-1] == c.state
    b=Document(); fresh=[]; bind(c,b,fresh.append)
    assert fresh[-1].draft_votes == (1,1,0)
    c.submit_draft(); a.flush(); b.flush()
    assert seen[-1] == fresh[-1] == c.state
    assert c.state.round_score == 75
