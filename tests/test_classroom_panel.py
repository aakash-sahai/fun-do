import pytest
from database.roster import RosterStore
from ui.admin.classrooms import build_classrooms
from test_bank_catalog import context
import panel as pn

def test_classroom_panel(context):
    _,db,_=context
    store=RosterStore(db)
    changes=[]
    view,render=build_classrooms(db,on_change=lambda:changes.append(True))
    widgets={w.name:w for w in view.select(pn.widgets.Widget)}
    widgets['Class name'].value='Math'
    widgets['Period'].value='2'
    widgets['Create classroom'].clicks+=1
    c,=store.list_classes()
    assert c.class_name=='Math'
    widgets['Class name'].value='Calculus'
    widgets['Create classroom'].clicks+=1
    assert store.get_class(c.class_id).class_name=='Calculus'
    widgets['Confirm archive'].value=True
    render(True)
    assert widgets['Archive classroom'].disabled
    widgets['Archive classroom'].clicks+=1
    assert store.get_class(c.class_id).active
    render(False)
    widgets['Confirm archive'].value=True
    widgets['Archive classroom'].clicks+=1
    assert not store.get_class(c.class_id).active
    widgets['Show archived classrooms'].value=True
    widgets['Classroom'].value=c.class_id
    widgets['Archive classroom'].clicks+=1
    assert store.get_class(c.class_id).active
    assert len(changes)==4

def test_demo_archive_preserves_enrollment(context):
    _,db,_=context
    store=RosterStore(db)
    key=store.seed_demo(('A','B'))
    before=store.list_enrollments(key)
    store.archive_class(key)
    assert not store.get_class(key).active
    assert store.list_enrollments(key)==before
    store.restore_class(key)
    assert store.get_class(key).active
