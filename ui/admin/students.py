"""Global student directory, independent of classroom enrollment."""
import panel as pn
from database.roster import RosterStore

def build_students(database, *, on_change=lambda:None):
    store=RosterStore(database)
    search=pn.widgets.TextInput(name='Search students',placeholder='Name or external ID')
    catalog=pn.widgets.Select(name='Student',options={'New student':None})
    refresh=pn.widgets.Button(name='Refresh students')
    fields={key:pn.widgets.TextInput(name=label) for key,label in (
        ('display_name','Display name'),('external_id','External ID'),
        ('first_name','First name'),('last_name','Last name'))}
    save=pn.widgets.Button(name='Create student',button_type='primary')
    details=pn.pane.Str('')
    notice=pn.pane.Str('')
    locked=False
    updating=False
    selected=None
    def controls():
        reserved=selected is not None and (selected.external_id or '').startswith('__demo__:')
        for widget in (*fields.values(),save):
            widget.disabled=locked or reserved
        save.name='Create student' if selected is None else 'Save student changes'
        details.object=('Reserved Demo student — read only' if reserved else
                        f'Student ID: {selected.student_id}' if selected else 'Enter details to create a student.')
    def load():
        nonlocal selected
        selected=store.get_student(catalog.value) if catalog.value is not None else None
        for key,widget in fields.items():
            widget.value=(getattr(selected,key) or '') if selected else ''
        controls()
    def reload(key=None):
        nonlocal updating
        updating=True
        try:
            options={'New student':None}
            options.update({f'{s.display_name} [#{s.student_id}]'+(f' | {s.external_id}' if s.external_id else ''):s.student_id
                            for s in store.search_students(search.value)})
            catalog.options=options
            catalog.value=key if key in options.values() else None
            load()
        finally:
            updating=False
    def persist(event):
        try:
            if locked:
                raise RuntimeError('Management changes are locked during a session or recovery')
            if selected is not None and (selected.external_id or '').startswith('__demo__:'):
                raise ValueError('Reserved Demo student — read only')
            values={key:widget.value for key,widget in fields.items()}
            if selected is None:
                key=store.create_student(**values)
            else:
                key=store.edit_student(selected.student_id,**values).student_id
            # A renamed or newly created record may not match the old search.
            updating_search(key)
            on_change()
            notice.object='Student changes saved.'
        except (ValueError,RuntimeError) as exc:
            notice.object=str(exc)
    def updating_search(key):
        search.value=''
        reload(key)
    catalog.param.watch(lambda event:load() if not updating else None,'value')
    search.param.watch(lambda event:reload(catalog.value),'value')
    refresh.on_click(lambda event:reload(catalog.value))
    save.on_click(persist)
    def render(value):
        nonlocal locked
        if locked!=value:
            locked=value
            controls()
    reload()
    return pn.Column(pn.Row(search,refresh),catalog,details,fields['display_name'],
                     pn.Row(fields['first_name'],fields['last_name']),fields['external_id'],
                     save,notice,sizing_mode='stretch_width'),render
