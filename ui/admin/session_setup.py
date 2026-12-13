"""Native Panel controls for explicit persistent session selection."""
import panel as pn
from dataclasses import replace
from database.roster import RosterStore
from database.question_banks import QuestionBankStore
from database.session_preferences import SessionPreferencesStore

def build_session_setup(database, *, with_refresh=False):
    store=SessionPreferencesStore(database)
    roster=RosterStore(database)
    banks=QuestionBankStore(database)
    classroom=pn.widgets.Select(name='Classroom',options={'Select classroom':None})
    truth=pn.widgets.Select(name='Truth bank',options={'Select Truth bank':None})
    dare=pn.widgets.Select(name='Dare bank',options={'Select Dare bank':None})
    refresh=pn.widgets.Button(name='Refresh selections')
    notice=pn.pane.Str('')
    def reload(preserve=False):
        previous = proposed() if preserve else store.load()
        p=previous
        classes={'Select classroom':None}
        classes.update({f'{c.class_name} | Period {c.period} | {c.academic_year} [#{c.class_id}]':c.class_id
                        for c in roster.list_classes()})
        classroom.options=classes
        classroom.value=p.class_id if p.class_id in classes.values() else None
        for widget,mode,saved in ((truth,'TRUTH',p.truth_external_id),(dare,'DARE',p.dare_external_id)):
            options={f'Select {mode.title()} bank':None}
            options.update({f'{b.latest.name} (v{b.latest.bank_version}) [{b.external_bank_id}]':b.external_bank_id
                            for b in banks.list_catalog(mode=mode)})
            widget.options=options
            widget.value=saved if saved in options.values() else None
        notice.object='Saved selection unavailable; choose a replacement.' if any(
            saved is not None and widget.value is None for widget,saved in
            ((classroom,p.class_id),(truth,p.truth_external_id),(dare,p.dare_external_id))) else ''
    def proposed():
        return replace(store.load(),class_id=classroom.value,
                       truth_external_id=truth.value,dare_external_id=dare.value)
    def render(locked):
        for widget in (classroom,truth,dare,refresh):
            widget.disabled=locked
        if not locked:
            reload()
    refresh.on_click(lambda event:reload())
    view=pn.Column(pn.pane.Markdown('## Session setup'),classroom,truth,dare,refresh,notice,
                   sizing_mode='stretch_width')
    result = (view,proposed,render)
    return (*result,lambda:reload(preserve=True)) if with_refresh else result
