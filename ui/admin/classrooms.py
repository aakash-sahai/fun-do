"""Native classroom management controls; all writes use RosterStore."""
import panel as pn
from database.roster import RosterStore

def build_classrooms(database, *, on_change=lambda:None):
    store=RosterStore(database)
    catalog=pn.widgets.Select(name='Classroom',options={'New classroom':None})
    archived=pn.widgets.Checkbox(name='Show archived classrooms')
    name=pn.widgets.TextInput(name='Class name')
    period=pn.widgets.TextInput(name='Period')
    year=pn.widgets.TextInput(name='Academic year')
    save=pn.widgets.Button(name='Create classroom',button_type='primary')
    archive=pn.widgets.Button(name='Archive classroom',button_type='danger')
    confirm=pn.widgets.Checkbox(name='Confirm archive')
    refresh=pn.widgets.Button(name='Refresh classrooms')
    details=pn.pane.Str('')
    notice=pn.pane.Str('')
    locked=False
    updating=False
    selected=None
    def controls():
        for widget in (name,period,year,save,confirm):
            widget.disabled=locked
        archive.disabled=locked or selected is None or (selected.active and not confirm.value)
        archive.name='Restore classroom' if selected is not None and not selected.active else 'Archive classroom'
        save.name='Create classroom' if selected is None else 'Save changes'
    def load():
        nonlocal selected
        selected=store.get_class(catalog.value) if catalog.value is not None else None
        name.value=selected.class_name if selected else ''
        period.value=selected.period if selected else ''
        year.value=selected.academic_year if selected else ''
        confirm.value=False
        details.object=(f'{"Active" if selected.active else "Archived"} | Active enrollments: {len(store.list_enrollments(selected.class_id))}' if selected else 'Enter details to create a classroom.')
        controls()
    def reload(key=None):
        nonlocal updating
        updating=True
        try:
            options={'New classroom':None}
            options.update({f'{c.class_name} | Period {c.period} | {c.academic_year} [#{c.class_id}]'+(' (archived)' if not c.active else ''):c.class_id for c in store.list_classes(include_archived=archived.value)})
            catalog.options=options
            catalog.value=key if key in options.values() else None
            load()
        finally:
            updating=False
    def command(fn):
        try:
            if locked:
                raise RuntimeError('Management changes are locked during a session or recovery')
            key=fn()
            reload(key)
            on_change()
            notice.object='Classroom changes saved.'
        except (ValueError,RuntimeError) as exc:
            notice.object=str(exc)
    def persist():
        fields=(name.value,period.value,year.value)
        if selected is None:
            return store.create_class(*fields)
        return store.edit_class(selected.class_id,*fields).class_id
    def toggle():
        if selected is None:
            raise ValueError('Select a classroom')
        if selected.active:
            if not confirm.value:
                raise ValueError('Confirm archive first')
            return store.archive_class(selected.class_id).class_id
        return store.restore_class(selected.class_id).class_id
    catalog.param.watch(lambda event:load() if not updating else None,'value')
    archived.param.watch(lambda event:reload(catalog.value),'value')
    confirm.param.watch(lambda event:controls(),'value')
    save.on_click(lambda event:command(persist))
    archive.on_click(lambda event:command(toggle))
    refresh.on_click(lambda event:reload(catalog.value))
    def render(value):
        nonlocal locked
        if locked!=value:
            locked=value
            if locked:
                confirm.value=False
            controls()
    reload()
    return pn.Column(pn.Row(catalog,refresh),archived,details,name,pn.Row(period,year),pn.Row(save,confirm,archive),notice,sizing_mode='stretch_width'),render
