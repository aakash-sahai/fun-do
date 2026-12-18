"""Exercise roster import controls and persistence through Panel callbacks."""
import panel as pn
from database.roster import RosterStore
from ui.admin.students import build_students
from test_bank_catalog import context

def build_import_controls(db):
    store=RosterStore(db)
    cid=store.create_class('Import test','4')
    changes=[]
    view,render=build_students(db,on_change=lambda:changes.append(True))
    widgets={w.name:w for w in view.select(pn.widgets.Widget)}
    widgets['Import classroom'].value=cid
    return store,cid,changes,widgets,render

def upload(w,raw):
    w['Roster file'].filename='roster.csv'
    w['Roster file'].value=raw
    w['Preview roster'].clicks+=1

def test_preview_confirm_commit_and_reimport(context):
    _,db,_=context
    store,cid,changes,w,render=build_import_controls(db)
    raw=b'external_id,display_name\n001,Alex\n002,Jordan'
    upload(w,raw)
    table=w['Roster preview']
    assert table.visible and table.disabled
    assert list(table.value['Action'])==['CREATE','CREATE']
    assert not store.roster(cid)
    assert w['Import roster'].disabled
    w['Confirm roster import'].value=True
    assert not w['Import roster'].disabled
    w['Import roster'].clicks+=1
    assert {s.display_name for s in store.roster(cid)}=={'Alex','Jordan'}
    assert changes==[True]
    assert not table.visible
    w['Preview roster'].clicks+=1
    assert list(table.value['Action'])==['UNCHANGED','UNCHANGED']

def test_preview_invalidation_and_lock(context):
    _,db,_=context
    store,cid,changes,w,render=build_import_controls(db)
    upload(w,b'external_id,display_name\n001,Alex')
    w['Confirm roster import'].value=True
    render(True)
    assert w['Roster file'].disabled
    assert w['Import roster'].disabled
    assert not w['Roster preview'].visible
    w['Import roster'].clicks+=1
    assert not store.roster(cid)
    render(False)
    w['Preview roster'].clicks+=1
    assert w['Roster preview'].visible
    w['Import classroom'].value=None
    assert not w['Roster preview'].visible
    assert not w['Confirm roster import'].value
    assert w['Import roster'].disabled

def test_invalid_upload_cannot_commit(context):
    _,db,_=context
    store,cid,changes,w,render=build_import_controls(db)
    upload(w,b'external_id,display_name\n001,Alex\n001,Jordan')
    assert not w['Roster preview'].visible
    assert w['Confirm roster import'].disabled
    assert w['Import roster'].disabled
    assert not store.roster(cid)
    assert not changes
