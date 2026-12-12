import pytest
from bokeh.document import Document
from ui.components.wheel import Wheel
from ui.components.animation import selected_index

@pytest.mark.parametrize('count',[2,5,10,20,30])
def test_geometry(count):
    w=Wheel([str(i) for i in range(count)])
    assert len(w.source.data['start'])==count
    assert len(w.source.data['label'])==count

def test_spin(monkeypatch):
    import ui.components.wheel as module
    clock=[0.0]
    monkeypatch.setattr(module.time,'monotonic',lambda:clock[0])
    doc=Document(); w=Wheel(['A','B','C']); results=[]
    w.spin(doc,index=2,duration=2,on_complete=lambda i,l:results.append((i,l)))
    with pytest.raises(RuntimeError): w.spin(doc)
    with pytest.raises(RuntimeError): w.set_labels(['X','Y'])
    clock[0]=2
    w._callback.callback()
    assert results==[(2,'C')]
    assert not w.spinning
    assert selected_index(3,w.rotation)==2
    w.set_labels(['X','Y'])
    assert w.labels==('X','Y')


def test_repeated_labels_have_stable_colors():
    from ui.components.wheel import Wheel
    w = Wheel(['Truth','Dare']*4, label_colors={'Truth':'#285e86','Dare':'#a65b32'})
    assert list(w.source.data['color']) == ['#285e86','#a65b32']*4
    w.set_labels(['Dare']*8)
    assert list(w.source.data['color']) == ['#a65b32']*8
