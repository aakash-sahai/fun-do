import panel as pn
from engine.state import Phase
from engine.randomizer import mode_labels
from engine.session_controller import DURATIONS
from ui.components.wheel import Wheel
from ui.components.animation import target_rotation, rotation_at, TAU
from ui.game.question_display import build_question_display
from ui.game.leaderboard import build_leaderboard
from ui.session_binding import bind
from ui.game.countdown import build_countdown
from ui.game.voting import build_vote_display
from ui.components.header import build_header, update_header


IDLE_STUDENT_LABELS = ('No session', 'Awaiting setup')


def build_game(controller):
    doc = pn.state.curdoc
    r = controller.randomizer
    wheels = (Wheel(r.students if r else IDLE_STUDENT_LABELS,title='Student',size=280), Wheel(mode_labels(4),title='Truth / Dare',size=280,label_colors={'Truth':'#285e86','Dare':'#a65b32'}), Wheel([f'Slot {i+1}' for i in range(r.slots if r else 12)],title='Question',size=280))
    for wheel in wheels:
        wheel.figure.sizing_mode = 'scale_width'
        wheel.figure.aspect_ratio = 1
    header, header_context = build_header()
    question = pn.Column(sizing_mode='stretch_width')
    board = pn.Column(
        width=250,
        min_width=250,
        sizing_mode="stretch_height")
    callback = None
    def draw(state):
        if not state.selection:
            return
        indices = (state.selection.student_index,state.selection.mode_index,state.selection.question_slot)
        elapsed = controller.clock()-state.started if state.phase == Phase.SPINNING else max(DURATIONS)
        for w,i,d in zip(wheels,indices,DURATIONS):
            progress = 1 if w is wheels[0] and state.student_revealed else elapsed/d
            w.rotation = rotation_at(0,target_rotation(len(w.labels),i,0),progress)%TAU
            w._draw()
    def render(state):
        nonlocal callback
        if callback is not None:
            doc.remove_periodic_callback(callback)
            callback = None
        update_header(header_context, state)
        if wheels[1].labels != tuple(mode_labels(state.truth_sectors)):
            wheels[1].set_labels(mode_labels(state.truth_sectors))
        labels = state.wheel_labels if state.phase != Phase.NO_SESSION else IDLE_STUDENT_LABELS
        if wheels[0].labels != labels:
            wheels[0].set_labels(labels)
        question.clear()
        if state.phase == Phase.SPINNING:
            draw(state)
            callback = doc.add_periodic_callback(lambda: draw(state),33)
        elif state.selection:
            draw(state)
            question.objects = [build_question_display(state.selection, getattr(controller, "loaded_truth_bank" if state.selection.mode=="Truth" else "loaded_dare_bank", None))]
            if state.phase == Phase.VOTING:
                question.append(build_vote_display(state))
            elif state.phase == Phase.ROUND_COMPLETE:
                if state.round_votes is not None:
                    question.append(build_vote_display(state))
                result = 'Teacher turn complete — no points' if state.selection.is_ghost else 'No score awarded' if state.round_score is None else f'Round score: {state.round_score:+d} points'
                question.append(pn.pane.Str(result, styles={'font-size':'28px','font-weight':'bold'}))
        board.objects = build_leaderboard(state)
    bind(controller,doc,render)
    wheel_row = pn.GridBox(
        *(pn.pane.Bokeh(w.figure, sizing_mode='scale_width', aspect_ratio=1)
          for w in wheels),
        ncols=3, sizing_mode='stretch_width', margin=0,
    )
    game_area = pn.Column(wheel_row, build_countdown(controller,doc), question,
                          sizing_mode='stretch_width', min_width=0)
    body = pn.Row(game_area, board, sizing_mode='stretch_width')
    return pn.Column(header, body, sizing_mode='stretch_width')
