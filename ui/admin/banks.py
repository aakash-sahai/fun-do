"""Bank catalog, published version inspection and lifecycle controls."""
import panel as pn
import pandas as pd
from database.question_banks import QuestionBankStore

def build_banks(database, *, on_change=lambda:None, with_render=False):
    pn.extension('tabulator')
    store=QuestionBankStore(database)
    mode=pn.widgets.Select(name='Bank mode',options=['All','TRUTH','DARE'])
    search=pn.widgets.TextInput(name='Search banks',placeholder='Name, ID or subject')
    archived=pn.widgets.Checkbox(name='Show archived banks')
    refresh=pn.widgets.Button(name='Refresh banks')
    bank=pn.widgets.Select(name='Bank',options={'Select bank':None})
    version=pn.widgets.Select(name='Bank version',options={'Select version':None})
    question=pn.widgets.Select(name='Inspect question',options={'Select question':None})
    status=pn.pane.Str('')
    lifecycle_notice=pn.pane.Str('')
    confirm=pn.widgets.Checkbox(name='Confirm bank archive or restore')
    archive=pn.widgets.Button(name='Archive bank',button_type='danger',disabled=True)
    restore=pn.widgets.Button(name='Restore bank',button_type='primary',disabled=True)
    locked=False
    selected=None

    def update_controls(event=None):
        confirm.disabled=locked or selected is None or selected.builtin
        archive.disabled=confirm.disabled or not confirm.value or not selected.active
        restore.disabled=confirm.disabled or not confirm.value or selected.active

    def render(locked_now):
        nonlocal locked
        if locked != locked_now:
            confirm.value=False
        locked=locked_now
        update_controls()

    def lifecycle(active):
        if locked or selected is None or selected.builtin or not confirm.value:
            return
        key=(selected.external_bank_id,selected.mode)
        try:
            current=store.get_catalog(*key)
            if current.active != selected.active or current.active == active:
                raise ValueError('Bank status changed; refresh and confirm again.')
            if active:
                store.restore_bank(*key)
            else:
                store.archive_bank(*key)
            confirm.value=False
            reload()
            on_change()
            lifecycle_notice.object='Bank restored.' if active else 'Bank archived. Published versions and session history retained.'
        except (ValueError,RuntimeError) as exc:
            confirm.value=False
            lifecycle_notice.object=str(exc)

    confirm.param.watch(update_controls,'value')
    archive.on_click(lambda event:lifecycle(False))
    restore.on_click(lambda event:lifecycle(True))
    metadata=pn.pane.Str('',styles={'white-space':'pre-wrap'})
    detail=pn.pane.Str('',styles={'white-space':'pre-wrap'})
    columns=['Name','External ID','Mode','Subject','Version','Questions','Sessions','Status','Built-in']
    catalog=pn.widgets.Tabulator(pd.DataFrame(columns=columns),name='Bank catalog',
        disabled=True,show_index=False,pagination='local',page_size=12,sizing_mode='stretch_width')
    vcols=['Version','Name','Questions','Sessions','Imported']
    history=pn.widgets.Tabulator(pd.DataFrame(columns=vcols),name='Version history',
        disabled=True,show_index=False,sizing_mode='stretch_width')
    qcols=['Position','Code','Type','Topic','Prompt']
    questions=pn.widgets.Tabulator(pd.DataFrame(columns=qcols),name='Bank questions',
        disabled=True,show_index=False,pagination='local',page_size=15,sizing_mode='stretch_width')
    loaded=None
    updating=False

    def inspect_question(event=None):
        detail.object=''
        if loaded is None or question.value is None:
            return
        q=loaded.bank.questions[question.value]
        lines=[q.prompt]
        lines.extend(f'{chr(65+i)}. {o}' for i,o in enumerate(q.options))
        for label,attr in [('Correct answer','correct_answer'),('Worked solution','worked_solution'),
                           ('Timer (minutes)','time_minutes'),('Prompt image','prompt_image'),
                           ('Solution image','solution_image'),('Exemplar','exemplar_file')]:
            value=getattr(q,attr,None)
            if value is not None and value!='':
                lines.append(f'{label}: {value}')
        detail.object='\n'.join(lines)

    def inspect_version(event=None):
        nonlocal loaded
        loaded=None
        metadata.object=detail.object=''
        question.options={'Select question':None}
        question.value=None
        questions.value=pd.DataFrame(columns=qcols)
        if bank.value is None or version.value is None:
            return
        try:
            v=store.get_version(version.value)
            loaded=store.loaded_bank(v.bank_id)
            metadata.object='\n'.join([f'{v.name} | {v.mode} | Version {v.bank_version}',
                f'External ID: {v.external_bank_id}',f'Subject: {v.subject}',
                f'Questions: {v.question_count} | Sessions: {v.session_count}',
                f'Imported: {v.imported_at}',f'Description: {v.description or ""}',
                f'Default timer (seconds): {v.default_time_seconds if v.default_time_seconds is not None else "Global"}'])
            qs=loaded.bank.questions
            questions.value=pd.DataFrame([[i+1,q.code,getattr(q,'question_type','VERBAL'),
                getattr(q,'topic',''),q.prompt] for i,q in enumerate(qs)],columns=qcols)
            question.options={'Select question':None,**{f'{i+1}. {q.code}':i for i,q in enumerate(qs)}}
        except (ValueError,RuntimeError) as exc:
            status.object=str(exc)

    def inspect_bank(event=None):
        nonlocal selected
        if updating:
            return
        selected=None
        confirm.value=False
        lifecycle_notice.object=''
        update_controls()
        version.options={'Select version':None}
        version.value=None
        history.value=pd.DataFrame(columns=vcols)
        if bank.value is not None:
            try:
                selected=store.get_catalog(*bank.value)
                update_controls()
                versions=store.list_versions(*bank.value)
                history.value=pd.DataFrame([[v.bank_version,v.name,v.question_count,v.session_count,v.imported_at]
                    for v in versions],columns=vcols)
                version.options={f'v{v.bank_version}'+(' (latest)' if i==0 else ''):v.bank_id
                    for i,v in enumerate(versions)}
                version.value=versions[0].bank_id
            except (ValueError,RuntimeError) as exc:
                status.object=str(exc)
        inspect_version()

    def reload(event=None):
        nonlocal updating
        status.object=''
        try:
            rows=store.list_catalog(mode=None if mode.value=='All' else mode.value,
                                    include_archived=archived.value)
            term=search.value.strip().casefold()
            rows=[b for b in rows if term in ' '.join((b.latest.name,b.external_bank_id,b.latest.subject)).casefold()]
            catalog.value=pd.DataFrame([[b.latest.name,b.external_bank_id,b.mode,b.latest.subject,
                b.latest.bank_version,b.latest.question_count,b.latest.session_count,
                'Active' if b.active else 'Archived','Yes' if b.builtin else 'No'] for b in rows],columns=columns)
            old=bank.value
            opts={'Select bank':None,**{f'{b.latest.name} [{b.mode}: {b.external_bank_id}]':(b.external_bank_id,b.mode) for b in rows}}
            updating=True
            try:
                bank.options=opts
                bank.value=old if old in opts.values() else None
            finally:
                updating=False
            inspect_bank()
            status.object=f'{len(rows)} banks'
        except (ValueError,RuntimeError) as exc:
            status.object=str(exc)

    for widget in (mode,search,archived):
        widget.param.watch(reload,'value')
    refresh.on_click(reload)
    bank.param.watch(inspect_bank,'value')
    version.param.watch(inspect_version,'value')
    question.param.watch(inspect_question,'value')
    reload()
    view=pn.Column(pn.pane.Markdown('## Question Bank Management'),
        pn.Row(mode,search,archived,refresh),status,catalog,bank,
        pn.Row(confirm,archive,restore),lifecycle_notice,
        pn.pane.Markdown('### Version history'),history,version,metadata,
        pn.pane.Markdown('### Ordered questions'),questions,question,detail,
        sizing_mode='stretch_width')

    return (view,render) if with_render else view
