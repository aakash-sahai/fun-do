"""Global student directory, independent of classroom enrollment."""
import panel as pn
import pandas as pd
pn.extension('tabulator')
from io import BytesIO
from database.roster_import import parse_roster
from database.roster_preview import preview_import
from database.roster_commit import commit_import
from database.roster_template import template_bytes
from database.roster import RosterStore
from database.student_merge import preview_merge, commit_merge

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
    target=pn.widgets.Select(name='Import classroom',options={'Select classroom':None})
    upload=pn.widgets.FileInput(name='Roster file',accept='.csv,.xlsx')
    preview_button=pn.widgets.Button(name='Preview roster',button_type='primary')
    confirm=pn.widgets.Checkbox(name='Confirm roster import')
    commit=pn.widgets.Button(name='Import roster',button_type='success')
    report=pn.pane.Str('',styles={'white-space':'pre-wrap'})
    columns=['Row','External ID','First name','Last name','Display name','Action','Warnings / Errors']
    summary=pn.pane.Str('',visible=False)
    preview_table=pn.widgets.Tabulator(pd.DataFrame(columns=columns),name='Roster preview',
        disabled=True,show_index=False,visible=False,pagination='local',page_size=15,
        sizing_mode='stretch_width',layout='fit_data_stretch',
        formatters={'External ID':{'type':'plaintext'},'First name':{'type':'plaintext'},
                    'Last name':{'type':'plaintext'},'Display name':{'type':'plaintext'},
                    'Warnings / Errors':{'type':'plaintext'}})
    def color_action(value):
        color={'CREATE':'#dcfce7','ENROLL':'#dbeafe','REACTIVATE':'#fef3c7',
               'UNCHANGED':'#e5e7eb','ERROR':'#fee2e2'}.get(value,'transparent')
        return f'background-color: {color}; color: #111827; font-weight: 600'
    preview_table.style.map(color_action,subset=['Action'])
    refresh_classes=pn.widgets.Button(name='Refresh import classrooms')
    plan=None
    downloads=[pn.widgets.FileDownload(name=f'Download {fmt.upper()} template',
        filename=f'roster.{fmt}',callback=lambda fmt=fmt:BytesIO(template_bytes(fmt))) for fmt in ('csv','xlsx')]
    locked=False
    updating=False
    selected=None
    merge_source=pn.widgets.Select(name='Duplicate student',options={'Select duplicate':None})
    merge_target=pn.widgets.Select(name='Primary student',options={'Select primary':None})
    merge_preview=pn.widgets.Button(name='Preview merge',button_type='primary')
    merge_confirm=pn.widgets.Checkbox(name='Confirm student merge')
    merge_apply=pn.widgets.Button(name='Merge students',button_type='danger')
    merge_report=pn.pane.Str('',styles={'white-space':'pre-wrap'})
    merge_plan=None
    def merge_controls():
        merge_source.disabled=merge_target.disabled=locked
        merge_preview.disabled=locked or None in (merge_source.value,merge_target.value) or merge_source.value==merge_target.value
        merge_confirm.disabled=locked or merge_plan is None
        merge_apply.disabled=merge_confirm.disabled or not merge_confirm.value
    def invalidate_merge(event=None):
        nonlocal merge_plan
        merge_plan=None
        merge_confirm.value=False
        merge_report.object=''
        merge_controls()
    def refresh_merge():
        options={f'{s.display_name} [#{s.student_id}] | {s.external_id or "No external ID"}':s.student_id
                 for s in store.search_students() if not (s.external_id or '').startswith('__demo__:')}
        for widget,label in ((merge_source,'Select duplicate'),(merge_target,'Select primary')):
            old=widget.value
            new={label:None,**options}
            if widget.options!=new:
                widget.options=new
                widget.value=old if old in new.values() else None
        invalidate_merge()
    def show_merge(event):
        nonlocal merge_plan
        invalidate_merge()
        try:
            if locked:
                raise RuntimeError('Management changes are locked')
            merge_plan=preview_merge(database,merge_source.value,merge_target.value)
            p=merge_plan
            lines=[f'Archive: {p.source.display_name} [#{p.source.student_id}] | External ID: {p.source.external_id or "None"}',
                   f'Retain: {p.target.display_name} [#{p.target.student_id}] | External ID: {p.target.external_id or p.source.external_id or "None"}',
                   'Historical game records remain unchanged.']
            for e in p.enrollments:
                action='Consolidate active enrollment' if e.source_active else 'Preserve inactive enrollment'
                lines.append(f'{e.classroom.class_name} | Period {e.classroom.period}: {action}')
            merge_report.object='\\n'.join(lines)
        except (ValueError,RuntimeError) as exc:
            merge_report.object=str(exc)
        merge_controls()
    def apply_merge(event):
        try:
            if locked:
                raise RuntimeError('Management changes are locked')
            p=commit_merge(database,merge_plan,confirmed=merge_confirm.value)
            invalidate()
            reload(p.target.student_id)
            on_change()
            merge_report.object=f'Merge complete: student #{p.source.student_id} archived under #{p.target.student_id}.'
        except (ValueError,RuntimeError) as exc:
            invalidate_merge()
            merge_report.object=str(exc)
    merge_source.param.watch(invalidate_merge,'value')
    merge_target.param.watch(invalidate_merge,'value')
    merge_confirm.param.watch(lambda event:merge_controls(),'value')
    merge_preview.on_click(show_merge)
    merge_apply.on_click(apply_merge)
    def import_controls():
        upload.disabled=locked
        preview_button.disabled=locked or target.value is None or not upload.value
        confirm.disabled=locked or plan is None or not plan.can_commit
        commit.disabled=confirm.disabled or not confirm.value
    def invalidate(event=None):
        nonlocal plan
        plan=None
        confirm.value=False
        report.object=''
        summary.object=''
        summary.visible=False
        preview_table.value=pd.DataFrame(columns=columns)
        preview_table.visible=False
        import_controls()
    def refresh_targets(event=None):
        old=target.value
        options={'Select classroom':None}
        options.update({f'{c.class_name} | Period {c.period} [#{c.class_id}]':c.class_id
            for c in store.list_classes() if (c.class_name,c.period,c.academic_year)!=('Demo','Demo','')})
        if options!=target.options:
            target.options=options
            target.value=old if old in options.values() else None
            invalidate()
    def preview_file(event):
        nonlocal plan
        invalidate()
        try:
            if locked:
                raise RuntimeError('Management changes are locked')
            plan=preview_import(database,target.value,parse_roster(upload.value,filename=upload.filename))
            counts={action:sum(r.action==action for r in plan.rows)
                    for action in ('CREATE','ENROLL','REACTIVATE','UNCHANGED','ERROR')}
            summary.object=(f'{plan.classroom.class_name} | Period {plan.classroom.period} | '
                            +' | '.join(f'{action}: {count}' for action,count in counts.items()))
            preview_table.value=pd.DataFrame([
                [r.source.row_number,r.source.external_id or '',r.source.first_name or '',
                 r.source.last_name or '',r.source.display_name,r.action,
                 '; '.join(r.warnings+r.errors)] for r in plan.rows],columns=columns)
            preview_table.visible=True
            summary.visible=True
        except (ValueError,RuntimeError) as exc:
            report.object=str(exc)
        import_controls()
    def apply_file(event):
        try:
            if locked:
                raise RuntimeError('Management changes are locked')
            result=commit_import(database,plan,confirmed=confirm.value)
            invalidate()
            reload(catalog.value)
            on_change()
            report.object=f'Import complete: {result.created} created, {result.enrolled} enrolled, {result.reactivated} reactivated, {result.unchanged} unchanged.'
        except (ValueError,RuntimeError) as exc:
            invalidate()
            report.object=str(exc)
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
            refresh_merge()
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
            invalidate()
            invalidate_merge()
    target.param.watch(invalidate,'value')
    upload.param.watch(invalidate,'value')
    confirm.param.watch(lambda event:import_controls(),'value')
    refresh_classes.on_click(refresh_targets)
    preview_button.on_click(preview_file)
    commit.on_click(apply_file)
    refresh_targets()
    import_controls()
    reload()
    return pn.Column(pn.Row(search,refresh),catalog,details,fields['display_name'],
                     pn.Row(fields['first_name'],fields['last_name']),fields['external_id'],
                     save,notice,pn.pane.Markdown('## Bulk roster import'),pn.Row(*downloads),target,refresh_classes,upload,preview_button,summary,preview_table,confirm,commit,report,pn.pane.Markdown('## Merge students'),merge_target,merge_source,merge_preview,merge_report,merge_confirm,merge_apply,sizing_mode='stretch_width'),render
