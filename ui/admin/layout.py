import panel as pn
from engine.state import Phase
from ui.session_binding import bind
from ui.game.leaderboard import build_leaderboard
from ui.game.question_display import build_question_display


def build_admin(controller):
    name = pn.widgets.TextInput(name='Class name',value='AP Precalculus')
    period = pn.widgets.TextInput(name='Period',value='2')
    odds = pn.widgets.IntSlider(name='Truth sectors (out of 8)',start=0,end=8,value=controller.state.truth_sectors)
    probability = pn.pane.Str('')
    delta = pn.widgets.IntInput(name='Temporary score change',value=0)
    status = pn.pane.Str('')
    error = pn.pane.Str('')
    board = pn.Column()
    question = pn.Column()
    updating = False
    def command(fn):
        try:
            fn()
            error.object = ''
        except (ValueError,RuntimeError) as exc:
            error.object = str(exc)
    def button(label,fn):
        b = pn.widgets.Button(name=label,button_type='primary')
        b.on_click(lambda event: command(fn))
        return b
    start = button('Start session',lambda:controller.start(name.value,period.value))
    spin = button('Spin',controller.spin)
    complete = button('Record score / complete round',lambda:controller.complete(delta.value))
    advance = button('Next round',controller.advance)
    end = button('End session',controller.end)
    def change(event):
        if not updating:
            command(lambda:controller.configure(event.new))
    odds.param.watch(change,'value')
    def render(state):
        nonlocal updating
        updating = True
        try:
            p = state.phase
            name.disabled = period.disabled = start.disabled = p != Phase.NO_SESSION
            if p != Phase.NO_SESSION:
                name.value,period.value = state.class_name,state.period
            odds.disabled = p not in (Phase.NO_SESSION,Phase.READY)
            odds.value = state.truth_sectors
            probability.object = f'Truth: {state.truth_sectors/8:.1%} | Dare: {(8-state.truth_sectors)/8:.1%}'
            spin.disabled = p != Phase.READY
            complete.disabled = delta.disabled = p != Phase.QUESTION_REVEALED
            advance.disabled = p != Phase.ROUND_COMPLETE
            end.disabled = p not in (Phase.READY,Phase.ROUND_COMPLETE)
            if p == Phase.READY: delta.value = 0
            status.object = f'Round {state.round_number} | {p.value}'
            board.objects = build_leaderboard(state)
            question.objects = [build_question_display(state.selection)] if state.selection and p != Phase.SPINNING else []
        finally:
            updating = False
    bind(controller,pn.state.curdoc,render)
    return pn.Column('# Teacher controls — M3',pn.Row(name,period,start),odds,probability,pn.Row(spin,delta,complete,advance,end),status,error,question,board)
