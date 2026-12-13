from dataclasses import replace
import pytest
from engine.question_bank import DareQuestion, QuestionBank, duration_seconds
from engine.demo_data import DARE, DEMO_DARE_BANK
from engine.randomizer import Question


def test_demo():
    assert DEMO_DARE_BANK.questions == DARE
    assert all(isinstance(q, Question) for q in DARE)
    assert DARE[1].correct_answer == 'C'

@pytest.mark.parametrize('changes', [dict(code=''),dict(prompt=''),dict(correct_answer=''),dict(mode='Truth'),dict(question_type='Other'),dict(options=('A',)),dict(time_minutes=True),dict(time_minutes=0),dict(time_minutes=float('nan')),dict(time_minutes=.001),dict(prompt_image='../x.png'),dict(prompt_image='images/../x.png'),dict(prompt_image='images/x.svg'),dict(exemplar_file='https://x.md'),dict(exemplar_file='exemplars/a.pdf')])
def test_invalid_question(changes):
    with pytest.raises(ValueError): replace(DARE[0], **changes)

@pytest.mark.parametrize('changes',[dict(options=('a','b','c')),dict(correct_answer='E'),dict(options=('a','a','b','c'))])
def test_invalid_mcq(changes):
    with pytest.raises(ValueError): replace(DARE[1], **changes)

def test_exemplar_precedence():
    q=replace(DARE[0], exemplar_file='exemplars/D01.md', solution_image='images/D01.png')
    assert q.exemplar_source == 'exemplars/D01.md'
    assert DARE[0].exemplar_source == DARE[0].worked_solution

def test_bank_duplicate():
    with pytest.raises(ValueError): replace(DEMO_DARE_BANK, questions=(DARE[0],DARE[0]))

def test_duration():
    assert duration_seconds(1.5)==90
    assert duration_seconds(None) is None
