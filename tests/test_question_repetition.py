from engine.randomizer import Randomizer
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.session_controller import SessionController
from random import Random

def make():
    return Randomizer(STUDENTS,TRUTH,DARE,rng=Random(42))

def test_cycles():
    r=make()
    for _ in range(3):
        codes=[]
        for q in DARE:
            selection=r.select(0,repeat_questions=False)
            codes.append(selection.question.code)
            r.mark_revealed(selection)
        assert len(set(codes))==len(DARE)

def test_independent_pools():
    r=make()
    for mode,n,bank in [('Truth',8,TRUTH),('Dare',0,DARE)]:
        for q in bank:
            selection=r.select(n,repeat_questions=False)
            assert selection.question.code not in r._used[mode]
            r.mark_revealed(selection)
    assert len(r._used['Truth'])==len(TRUTH)
    assert len(r._used['Dare'])==len(DARE)

def test_unrevealed_and_reset():
    r=make()
    r.select(0,repeat_questions=False)
    assert not r._used['Dare']
    r.mark_revealed(r.select(0,repeat_questions=False))
    r.reset_questions()
    assert not r._used['Dare']

def test_controller_reveal_and_abort():
    r=make()
    callbacks=[]
    c=SessionController(r,lambda delay,fn: callbacks.append(fn))
    c.configure_repetition(False)
    c.configure(0)
    c.start('Demo','1')
    c.spin()
    c.abort()
    for fn in callbacks[:]:
        fn()
    assert not r._used['Dare']
    c.advance()
    c.spin()
    callbacks[-1]()
    assert r._used['Dare']=={c.state.selection.question.code}
    c.abort()
    c.end()
    c.start('Demo','1')
    assert not r._used['Dare']
