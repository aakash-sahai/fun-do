"""Private teacher answer key. Never imported by the game layout."""
import panel as pn
from engine.question_bank import DareQuestion
from ui.question_content import exemplar_parts
from ui.game.question_display import math_pane, image_pane


def build_answer_key(selection, loaded=None):
    q = selection.question
    if not isinstance(q, DareQuestion):
        return None
    answer = q.correct_answer
    if q.question_type == 'MCQ':
        answer += '. ' + q.options[ord(q.correct_answer)-65]
    parts = [math_pane(value) if kind == 'text' else image_pane(value)
             for kind, value in exemplar_parts(q, loaded)]
    exemplar = pn.Accordion(('Worked exemplar', pn.Column(*(parts or [pn.pane.Str('No exemplar provided.')]), sizing_mode='stretch_width')), active=[], sizing_mode='stretch_width')
    return pn.Column(pn.pane.Markdown('### Answer Key and Exemplar'),
                     pn.pane.Str('Correct answer'), math_pane(answer), exemplar,
                     sizing_mode='stretch_width')
