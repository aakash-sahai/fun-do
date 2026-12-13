"""Public question display; deliberately contains no answer key."""

import re
import panel as pn


def math_text(text):
    """Normalize inline LaTeX delimiters for MathJax."""

    return re.sub(
        r'(?<![\\$])\$([^$\n]+)\$(?!\$)',
        lambda m: r'\(' + m.group(1) + r'\)',
        text
    )


def build_question_display(selection):
    q = selection.question

    return pn.Column(
        pn.pane.Str(
            f'{selection.student} — '
            f'{selection.mode.upper()} — {q.code}'
        ),

        pn.pane.LaTeX(
            math_text(q.prompt),
            renderer='mathjax',
            styles={'font-size': '24px'},
            sizing_mode='stretch_width'
        ),

        *(
            pn.pane.LaTeX(
                math_text(f'{chr(65+i)}. {option}'),
                renderer='mathjax',
                styles={'font-size': '20px'},
                sizing_mode='stretch_width'
            )
            for i, option in enumerate(q.options)
        ),

        pn.pane.Markdown(
            ('Teacher’s turn! Answer the question.' if selection.mode == 'Truth' else 'Teacher’s turn! Solve the problem.')
            if selection.is_ghost else 'Respond verbally.'
            if selection.mode == 'Truth'
            else 'Solve on your whiteboard. Raise it when ready.'
        )
    )