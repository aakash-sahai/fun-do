import random
import pytest
from engine.randomizer import Question, Randomizer, mode_labels

def make():
    return Randomizer(['A','B'],[Question('T1','Truth','Prompt')],[Question('D1','Dare','Prompt'),Question('D2','Dare','Prompt')],rng=random.Random(42))

@pytest.mark.parametrize('p,mode',[(0,'Dare'),(8,'Truth')])
def test_probability_endpoints(p,mode):
    r=make()
    for _ in range(100):
        s=r.select(p)
        assert s.mode == s.question.mode == mode
        assert s.student == r.students[s.student_index]
        assert 0 <= s.question_slot < r.slots

def test_both_banks_and_students():
    r=make(); selections=[r.select() for _ in range(200)]
    assert {s.question.code for s in selections} == {'T1','D1','D2'}
    assert {s.student for s in selections} == {'A','B'}

@pytest.mark.parametrize('p',[-1,9,1.1,float('nan'),True])
def test_invalid_probability(p):
    with pytest.raises(ValueError): make().select(p)

def test_empty_bank():
    with pytest.raises(ValueError): Randomizer(['A','B'],[],[])

@pytest.mark.parametrize('n',range(9))
def test_sector_mapping(n):
    labels = mode_labels(n)
    assert len(labels) == 8 and labels.count('Truth') == n
    r = make()
    seen = set()
    for _ in range(200):
        s = r.select(n)
        assert s.mode == labels[s.mode_index] == s.question.mode
        seen.add(s.mode_index)
    assert seen == set(range(8))
