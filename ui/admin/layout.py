import panel as pn
from engine.state import Phase
from ui.session_binding import bind
from ui.game.countdown import build_countdown
from ui.game.leaderboard import build_leaderboard
from ui.game.question_display import build_question_display
from ui.admin.answer_key import build_answer_key
from ui.admin.timer_settings import build_timer_settings
from ui.game.voting import build_vote_display
from ui.components.header import build_header, update_header


def build_admin(controller):
    name = pn.widgets.TextInput(name='Class name',value='AP Precalculus', sizing_mode='stretch_width')
    period = pn.widgets.TextInput(name='Period',value='2', width=90)
    setup = None
    if controller.session_store is not None and hasattr(controller.session_store.database.models,'SessionPreferences'):
        from ui.admin.session_setup import build_session_setup
        setup, proposed, render_setup, refresh_setup = build_session_setup(controller.session_store.database, with_refresh=True)
    management = None
    if setup is not None:
        from ui.admin.classrooms import build_classrooms
        management, render_management = build_classrooms(controller.session_store.database, on_change=refresh_setup)
        from ui.admin.students import build_students
        students, render_students = build_students(controller.session_store.database, on_change=refresh_setup)
        from ui.admin.banks import build_banks
        banks, render_banks = build_banks(controller.session_store.database, on_change=refresh_setup, with_render=True)
    setup_locked = None
    odds = pn.widgets.IntSlider(name='Truth sectors (out of 8)',start=0,end=8,value=controller.state.truth_sectors)
    probability = pn.pane.Str('')
    repeat = pn.widgets.Checkbox(name='Allow repeated questions',value=controller.repeat_questions)
    votes = [pn.widgets.IntInput(name='', value=0, start=0, step=1, width=90, sizing_mode='fixed') for label in ('Thumbs up', 'Neutral / sideways', 'Thumbs down')]
    vote_panel = pn.Column(visible=False)
    vote_selection = None
    error = pn.pane.Alert('', alert_type='danger', visible=False)
    board = pn.Column(width=250, min_width=250, sizing_mode="stretch_height")
    question = pn.Column()
    displayed_selection = None
    attendance = pn.widgets.CheckBoxGroup(name="Present students", options=list(controller.randomizer.students) if controller.randomizer else [], value=[])
    attendance_status = pn.pane.Str("")
    updating = False
    def command(fn):
        try:
            fn()
            error.object = ''
            error.visible = False
        except (ValueError,RuntimeError) as exc:
            error.object = str(exc)
            error.visible = True
    def button(label,fn):
        b = pn.widgets.Button(name=label,button_type='primary')
        b.on_click(lambda event: command(fn))
        return b
    repeat.param.watch(lambda event: command(lambda: controller.configure_repetition(event.new)) if not updating else None,'value')
    timer_settings, render_timer_settings = build_timer_settings(controller, command)
    def toggle_session():
        if controller.state.phase == Phase.NO_SESSION:
            if setup is not None:
                controller.start_selected(preferences=proposed())
            else:
                controller.start(name.value, period.value)
        else:
            controller.end()
    start = button('START SESSION', toggle_session)
    recovery_message = pn.pane.Str('')
    confirm_abandon = pn.widgets.Checkbox(name='I confirm that the previous session should be abandoned')
    recovery_id = None
    recovery_status = pn.pane.Str('')
    recovery_banks = pn.pane.Str('', styles={'white-space':'pre-wrap'})
    active_context = pn.pane.Str('', visible=False, styles={'white-space':'pre-wrap','color':'white'})
    from ui.admin.session_context import session_bank_labels
    resume_session = button('RESUME SESSION',lambda:controller.resume_session(recovery_id))
    resume_session.disabled = True
    abandon = button('ABANDON PREVIOUS SESSION',
                     lambda: controller.abandon_previous(recovery_id, confirmed=confirm_abandon.value))
    abandon.button_type = 'danger'
    abandon.disabled = True
    confirm_abandon.param.watch(lambda event: setattr(abandon,'disabled',not event.new),'value')
    recovery = pn.Column(pn.pane.Markdown('## Unfinished session detected'),
                         recovery_message,
                         recovery_banks,recovery_status,resume_session,
                         confirm_abandon,abandon,visible=False)
    header, header_context = build_header(active_context, start) if setup is not None else build_header(name, period, start)
    spin = button('Spin',controller.spin)
    complete = pn.widgets.Button(name='Submit votes',button_type='primary',disabled=True)
    skip = pn.widgets.Button(name='Skip scoring',button_type='primary',disabled=True)
    # Bind controls to the selection that created them, not a mutable current
    # selection. A delayed browser event must never submit a later round.
    def voting_buttons(selected):
        def submit():
            controller.submit_draft(selection=selected)
        def discard():
            if selected is not controller.state.selection:
                raise RuntimeError('Stale round')
            controller.skip_scoring()
        return button('Submit votes',submit),button('Skip scoring',discard)
    def preview(*args):
        state = controller.state
        complete.disabled = True
        if state.phase != Phase.VOTING:
            return
        counts = state.draft_votes
        try:
            controller.preview_votes(*counts)
            complete.disabled = False
        except (ValueError, RuntimeError):
            pass
    def vote_change(index, event):
        nonlocal updating
        if not updating:
            command(lambda: controller.set_vote(index, event.new, selection=vote_selection))
            if votes[index].value != controller.state.draft_votes[index]:
                updating = True
                try:
                    votes[index].value = controller.state.draft_votes[index]
                finally:
                    updating = False
            preview()
    vote_visual = pn.Column(sizing_mode='stretch_width')
    vote_panel.objects = [vote_visual, pn.Row(complete, skip)]
    pause = button('Pause',controller.pause_timer)
    resume = button('Resume',controller.resume_timer)
    extend = button('Extend +30s',controller.extend_timer)
    finish = button('End response',controller.end_response)
    countdown = build_countdown(controller,pn.state.curdoc)
    abort = button('Abort round',controller.abort)
    all_present = button('Mark all present',lambda:controller.set_present(controller.randomizer.students))
    all_absent = button('Mark all absent',lambda:controller.set_present(()))
    def attendance_change(event):
        nonlocal updating
        if not updating:
            command(lambda:controller.set_present(event.new))
            if tuple(attendance.value)!=controller.state.present:
                updating=True
                try:
                    attendance.value=list(controller.state.present)
                finally:
                    updating=False
    attendance.param.watch(attendance_change,'value')
    advance = button('Next round',controller.advance)
    def change(event):
        if not updating:
            command(lambda:controller.configure(event.new))
    odds.param.watch(change,'value')
    def render(state):
        nonlocal updating, vote_selection, displayed_selection, recovery_id, complete, skip, votes, setup_locked
        updating = True
        try:
            p = state.phase
            render_timer_settings(state)
            name.disabled = period.disabled = p != Phase.NO_SESSION
            start.name = "START SESSION" if p == Phase.NO_SESSION else "STOP SESSION"
            start.button_type = "success" if p == Phase.NO_SESSION else "danger"
            start.disabled = p not in (Phase.NO_SESSION, Phase.READY, Phase.ROUND_COMPLETE)
            pending = getattr(controller,'unfinished_session',None) if p == Phase.NO_SESSION else None
            recovery.visible = pending is not None
            if setup is not None:
                locked = p != Phase.NO_SESSION or pending is not None
                render_management(locked)
                render_students(locked)
                render_banks(locked)
                if locked != setup_locked:
                    render_setup(locked)
                    setup_locked = locked
                setup.visible = p == Phase.NO_SESSION
            if pending is not None:
                key, class_label, period_label, started = pending
                if recovery_id != key:
                    confirm_abandon.value = False
                recovery_id = key
                recovery_message.object = f'Session {key}: {class_label} — Period {period_label}; started {started}'
                start.disabled = True
                resume_session.disabled = True
                recovery_banks.object = ''
                try:
                    snapshot=controller.recovery_status()
                    if setup is not None:
                        recovery_banks.object=session_bank_labels(controller.session_store.database,
                            snapshot.session['truth_bank_id'],snapshot.session['dare_bank_id'])
                    if snapshot.phase=='LEGACY':
                        recovery_status.object='Legacy session: abandonment only.'
                    else:
                        recovery_status.object=f'Saved phase: {snapshot.phase} | Rounds: {len(snapshot.rounds)}. Resume or confirm abandonment.'
                        resume_session.disabled=False
                except (RuntimeError,ValueError,OSError) as exc:
                    recovery_status.object=f'Recovery unavailable: {exc}'
            else:
                recovery_id = None
                confirm_abandon.value = False
            update_header(header_context, state)
            if setup is not None:
                active_context.visible = p != Phase.NO_SESSION
                active_context.object = ''
                if active_context.visible:
                    data=controller.session_store.master_data
                    active_context.object = f'{state.class_name} | Period {state.period}\n' + session_bank_labels(
                        controller.session_store.database,data.truth_id,data.dare_id)
            if p != Phase.NO_SESSION:
                name.value,period.value = state.class_name,state.period
            repeat.disabled = p != Phase.NO_SESSION
            repeat.value = controller.repeat_questions
            odds.disabled = p not in (Phase.NO_SESSION,Phase.READY)
            odds.value = state.truth_sectors
            probability.object = f'Truth: {state.truth_sectors/8:.1%} | Dare: {(8-state.truth_sectors)/8:.1%}'
            attendance.disabled = all_present.disabled = all_absent.disabled = p == Phase.NO_SESSION
            attendance.options = list(controller.randomizer.students) if controller.randomizer else []
            attendance.value = list(state.present)
            attendance_status.object = f"Present: {len(state.present)} | Absent: {len(state.scores)-len(state.present)}"
            spin.disabled = p != Phase.READY or not state.present
            abort.disabled = p not in (Phase.SPINNING, Phase.QUESTION_REVEALED, Phase.VOTING)
            vote_panel.visible = p == Phase.VOTING
            selected = state.selection if p == Phase.VOTING else None
            if selected is not vote_selection and selected is not None:
                complete, skip = voting_buttons(selected)
                votes = [pn.widgets.IntInput(name='',value=0,start=0,step=1,width=90,sizing_mode='fixed') for _ in range(3)]
                for i,w in enumerate(votes):
                    def changed(event,i=i,selected=selected):
                        if selected is vote_selection and selected is controller.state.selection:
                            vote_change(i,event)
                    w.param.watch(changed,'value')
                vote_panel.objects = [vote_visual,pn.Row(complete,skip)]
            skip.disabled = p != Phase.VOTING
            vote_selection = selected
            for w, count in zip(votes, state.draft_votes):
                w.value = count
            preview()
            if p == Phase.VOTING and state.teacher_evaluation:
                complete.visible = False
                weights = (100, 50, 0) if state.selection.mode == 'Truth' else (100, 0, -100)
                labels = ('👍 Thumbs up', 'Neutral / sideways', '👎 Thumbs down')
                def evaluation_button(index, selected):
                    return button(f'{labels[index]} ({weights[index]:+d})',
                                  lambda: controller.evaluate_single_player(index, selection=selected))
                vote_visual.objects = [pn.pane.Markdown('## Teacher Evaluation — Single player'),
                                       pn.Row(*(evaluation_button(i, state.selection) for i in range(3)))]
            elif p == Phase.VOTING:
                complete.visible = True
                vote_visual.objects = [build_vote_display(state, inputs=votes)]
            else:
                vote_visual.clear()
            active = p == Phase.QUESTION_REVEALED and state.timer is not None and not state.timer.finished
            pause.disabled = not active or state.timer.paused
            resume.disabled = not active or not state.timer.paused
            extend.disabled = finish.disabled = not active
            advance.disabled = p != Phase.ROUND_COMPLETE
            board.objects = build_leaderboard(state)
            selection = state.selection if p != Phase.SPINNING else None
            if selection is not displayed_selection:
                displayed_selection = selection
                question.clear()
                if selection is not None:
                    loaded=getattr(controller,'loaded_truth_bank' if selection.mode=='Truth' else 'loaded_dare_bank',None)
                    question.append(build_question_display(selection, loaded))
                    key = build_answer_key(selection, loaded)
                    if key is not None:
                        question.append(key)
        finally:
            updating = False
    bind(controller,pn.state.curdoc,render)
    controls = pn.Column(odds,probability,repeat,timer_settings,pn.pane.Markdown("## Attendance"),attendance_status,attendance,pn.Row(all_present,all_absent),pn.Row(spin,abort,advance),countdown,pn.Row(pause,resume,extend,finish),question,vote_panel, sizing_mode="stretch_width", min_width=0)
    body = pn.Row(controls, board, sizing_mode="stretch_width")
    game = pn.Column(header, error, recovery, *([setup] if setup is not None else []), body, sizing_mode="stretch_width")
    if management is None:
        return game
    return pn.Tabs(("Game", game), ("Classes", management), ("Students", students), ("Banks", banks), active=0, dynamic=False, sizing_mode="stretch_width", stylesheets=[".bk-tab { font-size: 18px !important; font-weight: 600; min-height: 48px; padding: 8px 20px !important; } .bk-tab.bk-active { border-bottom: 4px solid #166534 !important; }"])
