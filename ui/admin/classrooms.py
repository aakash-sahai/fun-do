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
    student_search=pn.widgets.TextInput(name='Search available students')
    available=pn.widgets.MultiSelect(name='Available students',size=10,sizing_mode='stretch_width')
    enrolled=pn.widgets.MultiSelect(name='Enrolled students',size=10,sizing_mode='stretch_width')
    add=pn.widgets.Button(name='Enroll selected',button_type='primary')
    remove=pn.widgets.Button(name='Remove selected',button_type='danger')
    refresh_roster=pn.widgets.Button(name='Refresh roster')
    roster_notice=pn.pane.Str('')
    roster_panel=pn.Column(pn.pane.Markdown('## Classroom roster'),student_search,refresh_roster,
        pn.Row(pn.Column(available,add,sizing_mode='stretch_width'),
               pn.Column(enrolled,remove,sizing_mode='stretch_width'),sizing_mode='stretch_width'),
        roster_notice,sizing_mode='stretch_width')
    locked=False
    updating=False
    selected=None
    def roster_controls():
        blocked=locked or selected is None or not selected.active or (
            selected.class_name,selected.period,selected.academic_year)==('Demo','Demo','')
        add.disabled=blocked or not available.value
        remove.disabled=blocked or not enrolled.value
    def reload_roster():
        def label(s):
            return f'{s.display_name} [#{s.student_id}]'
        members=store.list_enrollments(selected.class_id) if selected else ()
        ids={e.student.student_id for e in members}
        choices={label(s):s.student_id for s in store.search_students(student_search.value)
                 if s.student_id not in ids and not (s.external_id or '').startswith('__demo__:')}
        current={label(e.student):e.student.student_id for e in members}
        for widget,options in ((available,choices),(enrolled,current)):
            old=list(widget.value)
            widget.options=options
            widget.value=[key for key in old if key in options.values()]
        roster_panel.visible=selected is not None
        roster_controls()
    def change_roster(active):
        completed=0
        try:
            if locked or selected is None or not selected.active:
                raise RuntimeError('Select an active classroom outside a game session')
            for key in list(available.value if active else enrolled.value):
                if active:
                    store.enroll(selected.class_id,key)
                else:
                    store.deactivate_enrollment(selected.class_id,key)
                completed+=1
            roster_notice.object=f'{completed} enrollment(s) updated.'
        except (ValueError,RuntimeError) as exc:
            roster_notice.object=f'{completed} enrollment(s) updated. {exc}'
        finally:
            load()
            on_change()
    def controls():
        for widget in (name,period,year,save,confirm):
            widget.disabled=locked
        archive.disabled=locked or selected is None or (selected.active and not confirm.value)
        archive.name='Restore classroom' if selected is not None and not selected.active else 'Archive classroom'
        save.name='Create classroom' if selected is None else 'Save changes'
        roster_controls()
    def load():
        nonlocal selected
        selected=store.get_class(catalog.value) if catalog.value is not None else None
        name.value=selected.class_name if selected else ''
        period.value=selected.period if selected else ''
        year.value=selected.academic_year if selected else ''
        confirm.value=False
        details.object=(f'{"Active" if selected.active else "Archived"} | Active enrollments: {len(store.list_enrollments(selected.class_id))}' if selected else 'Enter details to create a classroom.')
        controls()
        reload_roster()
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
    student_search.param.watch(lambda event:reload_roster(),'value')
    available.param.watch(lambda event:roster_controls(),'value')
    enrolled.param.watch(lambda event:roster_controls(),'value')
    refresh_roster.on_click(lambda event:reload_roster())
    add.on_click(lambda event:change_roster(True))
    remove.on_click(lambda event:change_roster(False))
    reload()
    return pn.Column(pn.Row(catalog,refresh),archived,details,name,pn.Row(period,year),pn.Row(save,confirm,archive),notice,roster_panel,sizing_mode='stretch_width'),render
