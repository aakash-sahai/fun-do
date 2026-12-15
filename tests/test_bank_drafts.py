import panel as pn
from test_bank_import_preview import context, DARE
from ui.admin.bank_drafts import build_drafts, BankDraft

def test_draft_foundation(context):
    path,db,store=context
    truth,dare=store.seed_builtin()
    key=store.import_package(DARE)
    before=path.read_bytes()
    selected=[truth]
    view,render,refresh=build_drafts(store,lambda:selected[0])
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    assert w['Edit selected version'].disabled
    w['Duplicate selected version'].clicks+=1
    assert len(w['Draft questions'].value)==5
    assert w['Draft bank ID'].value==''
    assert w['Create new draft'].disabled
    render(True)
    assert w['Draft bank name'].disabled
    render(False)
    w['Confirm discard draft'].value=True
    w['Discard draft'].clicks+=1
    selected[0]=key
    refresh()
    w['Edit selected version'].clicks+=1
    assert w['Draft bank ID'].disabled
    w['Draft bank name'].value='Edited'
    assert path.read_bytes()==before
    w['Confirm discard draft'].value=True
    w['Discard draft'].clicks+=1
    w['Create new draft'].clicks+=1
    assert w['Draft questions'].value.empty
    assert path.read_bytes()==before

def test_duplicate_assets(context):
    _,db,store=context
    key=store.import_package(DARE)
    loaded=store.loaded_bank(key)
    draft=BankDraft.from_version(store,key,duplicate=True)
    assert draft.questions==list(loaded.bank.questions)
    assert draft.assets==dict(loaded.assets)
    assert not draft.bank_id
