def leaderboard_rows(state):
    active = state.selection.student if state.selection else None
    return tuple((i, name, score, name == active) for i,(name,score) in enumerate(state.leaderboard,1))

def build_leaderboard(state):
    import panel as pn
    rows = [pn.pane.Markdown('## Leaderboard')]
    for rank,name,score,active in leaderboard_rows(state):
        rows.append(pn.Row(pn.pane.Str(f'{rank}. {name}', sizing_mode='stretch_width'), pn.pane.Str(str(score), width=45), styles={'background':'#fce8a0' if active else '#f3f5f4','color':'#222','padding':'5px'}))
    return rows
