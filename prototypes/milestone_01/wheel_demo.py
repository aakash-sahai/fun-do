"""Run from project root: python -m prototypes.milestone_01.wheel_demo"""
import panel as pn
from ui.components.wheel import Wheel

pn.extension()


def build():
    doc = pn.state.curdoc
    count = pn.widgets.Select(name='Student sectors', options=[2,5,10,20,30], value=10)
    duration = pn.widgets.FloatSlider(name='Duration (seconds)', start=1, end=8, step=.5, value=4)
    fps = pn.widgets.Select(name='Target FPS', options=[15,20,30,60], value=30)
    target = pn.widgets.Select(name='Student outcome', options=['Random']+[f'Student {i+1}' for i in range(count.value)])
    single = pn.widgets.Button(name='Spin student wheel', button_type='primary')
    triple = pn.widgets.Button(name='Spin all three', button_type='success')
    status = pn.pane.Markdown('Ready')
    wheels = [Wheel([f'Student {i+1}' for i in range(count.value)], title='Student'), Wheel(['Truth','Dare'], title='Mode'), Wheel([f'Q{i+1}' for i in range(12)], title='Question')]
    controls = [count,duration,fps,target,single,triple]

    def replace(event):
        labels = [f'Student {i+1}' for i in range(event.new)]
        wheels[0].set_labels(labels)
        target.options = ['Random'] + labels
        target.value = 'Random'
    count.param.watch(replace, 'value')

    def spin(all_three):
        active = wheels if all_three else wheels[:1]
        results = {}
        for control in controls:
            control.disabled = True
        status.object = 'Spinning…'
        def done(wheel, index, label):
            results[wheel.figure.title.text] = label
            status.object = ' | '.join(f'{k}: **{v}**' for k,v in results.items())
            if len(results) == len(active):
                for control in controls:
                    control.disabled = False
        for wheel in active:
            index = wheels[0].labels.index(target.value) if wheel is wheels[0] and target.value != 'Random' else None
            wheel.spin(doc, index=index, duration=duration.value, fps=fps.value, on_complete=lambda i,l,w=wheel: done(w,i,l))
    single.on_click(lambda event: spin(False))
    triple.on_click(lambda event: spin(True))
    return pn.Column('# Milestone 1 — Wheel prototype', pn.Row(count,duration,fps,target), pn.Row(single,triple), pn.Row(*(pn.pane.Bokeh(w.figure) for w in wheels)), status)


if __name__ == '__main__':
    pn.serve(build, port=5007, address='localhost', show=True)
