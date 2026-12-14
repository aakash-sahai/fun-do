import panel as pn
from test_bank_import_preview import context, DARE
from ui.admin.banks import build_banks

def test_import_panel(context):
    path,db,store=context
    changes=[]
    view,render=build_banks(db,on_change=lambda:changes.append(True),with_render=True)
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    w['Import mode'].value='DARE'
    w['Bank package'].value=DARE.read_bytes()
    before=path.read_bytes()
    w['Preview import'].clicks+=1
    assert not w['Import questions'].value.empty
    assert path.read_bytes()==before
    assert w['Publish import'].disabled
    w['Confirm publication'].value=True
    render(True)
    assert w['Publish import'].disabled
    assert w['Import questions'].value.empty
    render(False)
    w['Preview import'].clicks+=1
    w['Confirm publication'].value=True
    w['Publish import'].clicks+=1
    assert len(store.list_catalog())==1
    assert changes==[True]
    w['Preview import'].clicks+=1
    w['Bank package'].value=b'invalid'
    assert w['Publish import'].disabled
    w['Preview import'].clicks+=1
    assert w['Import questions'].value.empty
    assert w['Publish import'].disabled
