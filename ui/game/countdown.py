import panel as pn


def build_countdown(controller, doc):
    label = pn.pane.Str('', styles={'font-size':'40px','font-weight':'bold'})
    bar = pn.indicators.Progress(value=0, max=100, sizing_mode='stretch_width')
    panel = pn.Column(label, bar, visible=False)
    def update():
        timer = controller.state.timer
        panel.visible = timer is not None and not timer.finished
        if timer is None: return
        now = controller.clock()
        seconds = timer.seconds(now)
        label.object = f'{seconds//60:02d}:{seconds%60:02d}' + (' — Paused' if timer.paused else ' — Response ended' if timer.finished else '')
        label.styles = {'font-size':'40px','font-weight':'bold','color':'#b91c1c' if seconds <= 10 else '#184d35'}
        bar.value = min(100, int(100*timer.remaining(now)/timer.total))
    doc.add_periodic_callback(update, 200)
    update()
    return panel
