"""In-memory bank authoring foundation; no publication or database writes."""
from dataclasses import dataclass, field
import panel as pn
import pandas as pd
from engine.question_bank import duration_seconds, minutes_from_seconds

@dataclass
class BankDraft:
    mode: str
    bank_id: str = ''
    name: str = ''
    subject: str = ''
    description: str = ''
    timer_seconds: int = 0
    questions: list = field(default_factory=list)
    assets: dict = field(default_factory=dict)
    source_version: int | None = None
    editing: bool = False

    @classmethod
    def from_version(cls, store, key, *, duplicate):
        v=store.get_version(key)
        if not duplicate and v.external_bank_id.startswith('__builtin_'):
            raise ValueError('Built-in banks can only be duplicated')
        loaded=store.loaded_bank(key)
        b=loaded.bank
        return cls(v.mode,'' if duplicate else b.bank_id,
            b.bank_name+' copy' if duplicate else b.bank_name,
            b.subject,b.description,duration_seconds(b.default_time_minutes) or 0,
            list(b.questions),dict(loaded.assets),key,not duplicate)

def build_drafts(store, source_key):
    mode=pn.widgets.Select(name='New draft mode',options=['TRUTH','DARE'])
    new=pn.widgets.Button(name='Create new draft')
    duplicate=pn.widgets.Button(name='Duplicate selected version')
    edit=pn.widgets.Button(name='Edit selected version')
    discard=pn.widgets.Button(name='Discard draft',button_type='danger')
    confirm=pn.widgets.Checkbox(name='Confirm discard draft')
    identity=pn.widgets.TextInput(name='Draft bank ID')
    name=pn.widgets.TextInput(name='Draft bank name')
    subject=pn.widgets.TextInput(name='Draft subject')
    description=pn.widgets.TextAreaInput(name='Draft description')
    timer=pn.widgets.IntInput(name='Draft default timer (seconds; 0 = global)',start=0,value=0)
    notice=pn.pane.Str('')
    summary=pn.pane.Str('')
    cols=['Position','Code','Topic','Prompt']
    table=pn.widgets.Tabulator(pd.DataFrame(columns=cols),name='Draft questions',disabled=True,show_index=False)
    draft=None
    locked=False
    updating=False
    fields=(identity,name,subject,description,timer)

    def refresh_source():
        key=source_key()
        v=store.get_version(key) if key is not None else None
        busy=locked or draft is not None
        mode.disabled=new.disabled=busy
        duplicate.disabled=busy or v is None
        edit.disabled=busy or v is None or v.external_bank_id.startswith('__builtin_')
        confirm.disabled=locked or draft is None
        discard.disabled=confirm.disabled or not confirm.value
        for w in fields:
            w.disabled=locked or draft is None
        if draft is not None:
            identity.disabled=locked or draft.editing
            subject.disabled=locked or draft.mode=='TRUTH'
            timer.disabled=locked or draft.mode=='TRUTH'

    def render(value):
        nonlocal locked
        if locked != value:
            confirm.value=False
        locked=value
        refresh_source()

    def show():
        nonlocal updating
        updating=True
        try:
            identity.value=draft.bank_id if draft else ''
            name.value=draft.name if draft else ''
            subject.value=draft.subject if draft else ''
            description.value=draft.description if draft else ''
            timer.value=draft.timer_seconds if draft else 0
            table.value=pd.DataFrame([[i+1,q.code,q.topic,q.prompt] for i,q in enumerate(draft.questions)] if draft else [],columns=cols)
            summary.object=(f'{draft.mode} draft | {len(draft.questions)} questions | {len(draft.assets)} assets | Not published' if draft else 'No active draft')
            confirm.value=False
        finally:
            updating=False
        refresh_source()

    def start(kind):
        nonlocal draft
        if locked or draft is not None:
            return
        try:
            if kind=='new':
                draft=BankDraft(mode.value,subject='School life' if mode.value=='TRUTH' else '')
            elif source_key() is not None:
                draft=BankDraft.from_version(store,source_key(),duplicate=kind=='duplicate')
            notice.object='Draft is in memory only. Discard before starting another draft.'
            show()
        except (ValueError,RuntimeError) as exc:
            notice.object=str(exc)

    def changed(event):
        if updating or locked or draft is None:
            return
        if not draft.editing:
            draft.bank_id=identity.value
        draft.name=name.value
        draft.description=description.value
        if draft.mode=='DARE':
            draft.subject=subject.value
            draft.timer_seconds=timer.value

    def clear(event):
        nonlocal draft
        if locked or draft is None or not confirm.value:
            return
        draft=None
        notice.object='Draft discarded. Published content unchanged.'
        show()

    for w in fields:
        w.param.watch(changed,'value')
    confirm.param.watch(lambda event:refresh_source(),'value')
    new.on_click(lambda event:start('new'))
    duplicate.on_click(lambda event:start('duplicate'))
    edit.on_click(lambda event:start('edit'))
    discard.on_click(clear)
    show()
    return pn.Column(pn.pane.Markdown('### Bank drafts'),pn.Row(mode,new,duplicate,edit),
        summary,notice,*fields,table,pn.Row(confirm,discard),sizing_mode='stretch_width'),render,refresh_source
