from engine.state import Phase

PRESENT = '#D9EFD8'
ABSENT = '#F8D7DA'
SELECTED = '#FCE8A0'


def leaderboard_rows(state):
    active = state.selection.student if state.selection and state.student_revealed and not state.selection.is_ghost else None
    return tuple((i, name, score, name == active) for i,(name,score) in enumerate(state.leaderboard,1))


def row_color(state, name, active):
    if active and state.phase not in (Phase.READY, Phase.ROUND_COMPLETE, Phase.NO_SESSION):
        return SELECTED
    return PRESENT if name in state.present else ABSENT


def build_leaderboard(state):
    import panel as pn
    rows = [pn.pane.Markdown('## Leaderboard')]
    for rank,name,score,active in leaderboard_rows(state):
        style = {'color':'#20252A'}
        rows.append(pn.Row(pn.pane.Str(f'{rank}. {name}' + (' (Absent)' if name not in state.present else ''), sizing_mode='stretch_width', styles=style), pn.pane.Str(str(score), width=65, styles=style), styles={'background':row_color(state,name,active),'padding':'5px'}))
    return rows
