import math
import pytest
from ui.components.animation import selected_index, target_rotation, rotation_at

@pytest.mark.parametrize('count', [2,5,10,20,30])
@pytest.mark.parametrize('start', [0, .3, 5.9, -8, 100])
def test_all_targets(count,start):
    for index in range(count):
        end = target_rotation(count,index,start)
        assert end > start
        assert selected_index(count,end) == index
        assert rotation_at(start,end,1) == end

def test_easing():
    values = [rotation_at(0,10,i/10) for i in range(11)]
    steps = [b-a for a,b in zip(values,values[1:])]
    assert all(a >= b > 0 for a,b in zip(steps,steps[1:]))
    assert rotation_at(0,10,-1)==0
    assert rotation_at(0,10,2)==10
