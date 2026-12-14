import panel as pn
from test_bank_catalog import context
from ui.admin.banks import build_banks

def test_catalog_inspection(context):
    path,db,store=context
    truth,dare=store.seed_builtin()
    before=path.read_bytes()
    view=build_banks(db)
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    assert len(w['Bank catalog'].value)==2
    w['Bank mode'].value='TRUTH'
    assert len(w['Bank catalog'].value)==1
    w['Bank'].value=('__builtin_truth__','TRUTH')
    assert w['Bank version'].value==truth
    assert len(w['Bank questions'].value)==5
    w['Inspect question'].value=0
    w['Search banks'].value='nonexistent'
    assert w['Bank catalog'].value.empty
    assert w['Bank questions'].value.empty
    assert path.read_bytes()==before

def test_archived_catalog(context):
    _,db,store=context
    store.seed_builtin()
    from test_bank_catalog import DARE
    key=store.import_package(DARE)
    v=store.get_version(key)
    store.archive_bank(v.external_bank_id,v.mode)
    view=build_banks(db)
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    assert len(w['Bank catalog'].value)==2
    w['Show archived banks'].value=True
    assert len(w['Bank catalog'].value)==3
    w['Bank'].value=(v.external_bank_id,v.mode)
    assert w['Bank version'].value==key
    assert len(w['Bank questions'].value)==v.question_count
