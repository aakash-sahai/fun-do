import pytest
from engine.randomizer import Question, Randomizer, mode_labels
from ui.game.wheels import WheelCoordinator

class FakeWheel:
    def __init__(self,labels): self.labels=labels; self.spinning=False
    def spin(self,doc,**kw): self.kw=kw; self.spinning=True
    def finish(self):
        self.spinning=False; i=self.kw['index']; self.kw['on_complete'](i,self.labels[i])

def make():
    r=Randomizer(['A','B'],[Question('T','Truth','t')],[Question('D','Dare','d')],slots=3)
    w=[FakeWheel(r.students),FakeWheel(mode_labels(4)),FakeWheel(('Slot 1','Slot 2','Slot 3'))]
    return WheelCoordinator(r,*w),w

@pytest.mark.parametrize('order',[(0,1,2),(2,0,1),(1,2,0)])
def test_reveal_once_after_all(order):
    c,w=make(); results=[]; stops=[]
    w[1].labels = mode_labels(0)
    c.spin(None,truth_sectors=0,on_complete=results.append,on_stop=lambda i,l:stops.append(i))
    assert all(x.spinning for x in w)
    with pytest.raises(RuntimeError): c.spin(None)
    for i in order[:-1]: w[i].finish(); assert not results
    w[order[-1]].finish(); w[order[-1]].finish()
    assert len(results)==1 and results[0].question.code=='D' and not c.busy
    assert stops==list(order)
    w[1].labels = mode_labels(8)
    c.spin(None,truth_sectors=8,on_complete=results.append)
    for x in w: x.finish()
    assert results[-1].question.code=='T'

def test_invalid_configuration():
    c,w=make()
    with pytest.raises(ValueError): c.spin(None,durations=(1,0,3))
    assert not any(x.spinning for x in w)
    w[1].labels=('Dare','Truth')
    with pytest.raises(ValueError): c.spin(None)
