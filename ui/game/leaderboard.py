def leaderboard_rows(state):
    active = state.selection.student if state.selection and not state.selection.is_ghost else None
    return tuple((i, name, score, name == active) for i,(name,score) in enumerate(state.leaderboard,1))

def build_leaderboard(state):
    import panel as pn
    rows = [pn.pane.Markdown('## Leaderboard')]
    for rank,name,score,active in leaderboard_rows(state):
        rows.append(pn.Row(pn.pane.Str(f'{rank}. {name}' + (' (Absent)' if name not in state.present else ''), sizing_mode='stretch_width'), pn.pane.Str(str(score), width=45), styles={'background':'#fce8a0' if active else '#f3f5f4','color':'#222' if name in state.present else '#777','padding':'5px'}))
    return rows
