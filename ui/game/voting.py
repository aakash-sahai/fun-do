"""Shared voting display with optional persistent admin counters."""
import panel as pn
from bokeh.plotting import figure
from engine.state import Phase
from engine.scoring import normalized_score


def build_vote_display(state, inputs=None):
    final = state.phase == Phase.ROUND_COMPLETE
    if state.teacher_evaluation:
        if final:
            message = f'Round score awarded: {state.round_score:+d}'
        else:
            message = 'Waiting for teacher evaluation.'
        return pn.Column(pn.pane.Markdown('## Teacher Evaluation'),
                         pn.pane.Str(message, styles={'font-size':'26px','font-weight':'bold'}),
                         sizing_mode='stretch_width')
    counts = state.round_votes if final else state.draft_votes
    total = sum(counts)
    colors = ('#4C9A62', '#D6B44C', '#C65D63')
    cards = []
    for i, (label, count, bg, fg) in enumerate(zip(('👍 Thumbs up', 'Neutral / sideways', '👎 Thumbs down'), counts,
                                    ('#D9EFD8','#FFF2CC','#F8D7DA'), ('#216E39','#856404','#A4262C'))):
        cards.append(pn.Column(pn.pane.Str(label, styles={'font-size':'18px'}),
                               (pn.Row(pn.HSpacer(), inputs[i], pn.HSpacer(), sizing_mode='stretch_width') if inputs is not None else pn.pane.Str(str(count), styles={'font-size':'36px','font-weight':'bold'})),
                               pn.pane.Str(f'{100*count/total:.0f}%' if total else '—'),
                               styles={'background':bg,'color':fg,'padding':'10px','text-align':'center'}, sizing_mode='stretch_width'))
    bar = figure(height=35, x_range=(0,100), y_range=(0,1), toolbar_location=None, sizing_mode='stretch_width')
    bar.axis.visible = False
    bar.grid.visible = False
    bar.outline_line_color = None
    left = 0
    for count, color in zip(counts, colors):
        right = left + (100*count/total if total else 0)
        bar.quad(left=[left], right=[right], bottom=[0], top=[1], color=color, line_color=None)
        left = right
    if final:
        message = f'Round score awarded: {state.round_score:+d}'
        tally = f'Votes counted: {total}'
    else:
        tally = f'Votes counted: {total} / {state.eligible_voters}'
        try:
            if state.selection.student not in state.present:
                raise ValueError('Selected student absent')
            score = normalized_score(state.selection.mode, *counts, state.eligible_voters)
            message = f'Projected round score: {score:+d}'
        except ValueError as exc:
            message = str(exc) if total else 'Projected round score: —'
    return pn.Column(pn.pane.Markdown('## Class Vote — ' + ('Complete' if final else 'Voting in progress')),
                     pn.Row(*cards, sizing_mode='stretch_width'), pn.pane.Bokeh(bar, sizing_mode='stretch_width'),
                     pn.pane.Str(tally, styles={'font-size':'18px','font-weight':'bold'}), pn.pane.Str(message, styles={'font-size':'26px','font-weight':'bold'}),
                     sizing_mode='stretch_width')
