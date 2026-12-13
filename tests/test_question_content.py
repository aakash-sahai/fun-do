from types import SimpleNamespace
from pathlib import Path
from engine.question_bank_loader import load_bank
from engine.demo_data import DARE, TRUTH
from ui.question_content import public_content, exemplar_parts, safe_math


def selection(q):
    return SimpleNamespace(question=q, student='Alex', mode=q.mode)


def test_public_projection_excludes_private_fields():
    for q in DARE:
        heading, prompt, options, image = public_content(selection(q))
        assert heading.endswith(q.question_type)
        assert prompt == q.prompt and options == q.options and image is None


def test_truth_no_type():
    assert public_content(selection(TRUTH[0]))[0].endswith(TRUTH[0].code)


def test_imported_public_and_private_assets():
    bank = load_bank(Path('data/dare_qb/APPC_Sample_QB.zip'))
    q = bank.bank.questions[-1]
    assert public_content(selection(q), bank)[3] == bank.assets[q.prompt_image]
    parts = exemplar_parts(q, bank)
    assert ('image', bank.assets[q.solution_image]) in parts
    assert sum(kind == 'image' for kind, _ in parts) == 1
    assert any(kind == 'text' and 'secant' in value.lower() for kind, value in parts)


def test_inline_exemplar():
    assert exemplar_parts(DARE[0]) == (('text', DARE[0].worked_solution),)


def test_html_escaped():
    assert safe_math('<script> &') == '&lt;script&gt; &amp;'
