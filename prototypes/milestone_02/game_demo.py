"""Run: python -m prototypes.milestone_02.game_demo"""
import panel as pn
from engine.randomizer import Question, Randomizer, mode_labels
from ui.components.wheel import Wheel
from ui.game.wheels import WheelCoordinator
from ui.game.question_display import build_question_display

pn.extension('mathjax')
STUDENTS = ('Alex','Jordan','Sam','Taylor','Morgan','Casey','Riley','Jamie')
TRUTH = tuple(Question(f'T{i+1:02}', 'Truth', p) for i,p in enumerate([
    'What skill would you like to learn before graduation?',
    'What college or career option would you like to explore?',
    'What school activity would you recommend to a new student?',
    'What study habit has helped you most?',
    'What makes a group project successful?']))
DARE = (Question('D01','Dare',r'Find the inverse of $f(x)=2x+3$.'),
        Question('D02','Dare',r'Find the zeros of $f(x)=x^2-9$.',('3 only','−3 only','−3 and 3','0')),
        Question('D03','Dare',r'Solve $\log_2(x)=5$.'),
        Question('D04','Dare',r'Find the horizontal asymptote of $f(x)=\frac{2x+1}{x-3}$.'),
        Question('D05','Dare',r'Find $g(f(2))$ if $f(x)=x+1$ and $g(x)=x^2$.'),
        Question('D06','Dare',r'Find the average rate of change of $f(x)=x^2$ from $x=1$ to $x=4$.'))

def build():
    doc = pn.state.curdoc
    selector = Randomizer(STUDENTS, TRUTH, DARE)
    wheels = (Wheel(STUDENTS,title='Student'), Wheel(mode_labels(4),title='Mode',label_colors={'Truth':'#285e86','Dare':'#a65b32'}),
              Wheel([f'Slot {i+1}' for i in range(selector.slots)],title='Question'))
    coordinator = WheelCoordinator(selector,*wheels)
    probability = pn.widgets.IntSlider(name='Truth sectors (out of 8)',start=0,end=8,step=1,value=4)
    odds = pn.pane.Str("Truth: 50% | Dare: 50%")
    def update_odds(event):
        wheels[1].set_labels(mode_labels(event.new))
        odds.object = f"Truth: {event.new/8:.1%} | Dare: {(8-event.new)/8:.1%}"
    probability.param.watch(update_odds, "value")
    fps = pn.widgets.Select(name='Target FPS',options=[15,20,30,60],value=30)
    stagger = pn.widgets.Checkbox(name='Stagger stops (3 / 4 / 5 s)',value=True)
    spin = pn.widgets.Button(name='Spin all three',button_type='primary')
    status = pn.pane.Str('Ready')
    result = pn.Column()
    controls = (probability,fps,stagger,spin)
    stopped = {}
    def enable():
        for c in controls: c.disabled = False
    def done(selection):
        try:
            result.objects = [build_question_display(selection)]
            status.object = f'Selected: {selection.student} | {selection.mode} | {selection.question.code}'
        except Exception as exc:
            import traceback
            traceback.print_exc()
            status.object = f'Question display error: {exc}'
        finally:
            enable()
    def stop(which,label):
        stopped[which] = label
        status.object = ' | '.join(f'{("Student","Mode","Question slot")[i]}: {stopped[i]}' for i in sorted(stopped))
    def error(exc):
        status.object = f'Error: {exc}. Reload prototype before retrying.'
    def start(event):
        for c in controls: c.disabled = True
        stopped.clear()
        result.clear()
        status.object = 'Spinning…'
        try:
            coordinator.spin(doc,truth_sectors=probability.value,durations=(3,4,5) if stagger.value else (4,4,4),fps=fps.value,on_stop=stop,on_complete=done,on_error=error)
        except Exception as exc:
            error(exc)
    spin.on_click(start)
    return pn.Column('# Milestone 2 — Three-wheel orchestration',pn.Row(probability,fps,stagger,spin),odds,pn.Row(*(pn.pane.Bokeh(w.figure) for w in wheels)),status,result)

if __name__ == '__main__':
    pn.serve(build,port=5008,address='localhost',show=True)
