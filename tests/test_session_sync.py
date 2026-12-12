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
