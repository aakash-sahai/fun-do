import panel as pn
from test_bank_catalog import context, DARE
from ui.admin.banks import build_banks

def test_lifecycle_controls(context):
    _,db,store=context
    store.seed_builtin()
    key=store.import_package(DARE)
    v=store.get_version(key)
    changes=[]
    view,render=build_banks(db,on_change=lambda:changes.append(True),with_render=True)
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    archive=w['Archive bank']
    restore=w['Restore bank']
    confirm=w['Confirm bank archive or restore']
    w['Bank'].value=('__builtin_truth__','TRUTH')
    assert archive.disabled and confirm.disabled
    w['Bank'].value=(v.external_bank_id,v.mode)
    assert archive.disabled and not confirm.disabled
    confirm.value=True
    assert not archive.disabled
    render(True)
    assert archive.disabled and restore.disabled and not confirm.value
    render(False)
    confirm.value=True
    archive.clicks+=1
    assert not store.get_catalog(v.external_bank_id,v.mode).active
    assert store.get_version(key)==v
    assert changes==[True]
    w['Show archived banks'].value=True
    w['Bank'].value=(v.external_bank_id,v.mode)
    confirm.value=True
    assert not restore.disabled
    restore.clicks+=1
    assert store.get_catalog(v.external_bank_id,v.mode).active
    assert store.get_version(key)==v
    assert changes==[True,True]
