import panel as pn
from database.roster import RosterStore
from ui.admin.students import build_students
from test_bank_catalog import context

def widgets(view):
    return {w.name:w for w in view.select(pn.widgets.Widget)}

def test_student_create_edit_search(context):
    _,db,_=context
    store=RosterStore(db)
    changes=[]
    view,render=build_students(db,on_change=lambda:changes.append(True))
    w=widgets(view)
    w['Display name'].value='Alex'
    w['External ID'].value='001'
    w['First name'].value='Alexandra'
    w['Last name'].value='Smith'
    w['Create student'].clicks+=1
    s,=store.search_students('001')
    assert s.first_name=='Alexandra' and s.last_name=='Smith'
    assert w['Student'].value==s.student_id
    w['Display name'].value='Alex S'
    w['Create student'].clicks+=1
    assert store.get_student(s.student_id).display_name=='Alex S'
    w['Search students'].value='SMITH'
    assert s.student_id in w['Student'].options.values()
    w['Search students'].value='missing'
    assert list(w['Student'].options.values())==[None]
    assert len(changes)==2

def test_student_validation_and_lock(context):
    _,db,_=context
    store=RosterStore(db)
    key=store.create_student('Alex',external_id='001')
    view,render=build_students(db)
    w=widgets(view)
    w['Create student'].clicks+=1
    assert len(store.search_students())==1
    w['Display name'].value='Other'
    w['External ID'].value='001'
    w['Create student'].clicks+=1
    assert len(store.search_students())==1
    render(True)
    assert w['Create student'].disabled
    w['Student'].value=key
    assert w['Display name'].disabled
    w['Display name'].value='Changed'
    w['Create student'].clicks+=1
    assert store.get_student(key).display_name=='Alex'
    render(False)
    assert not w['Create student'].disabled

def test_reserved_demo_student_read_only(context):
    _,db,_=context
    store=RosterStore(db)
    store.seed_demo(('Alex','Sam'))
    s,=store.search_students('Alex')
    view,render=build_students(db)
    w=widgets(view)
    w['Student'].value=s.student_id
    assert w['Create student'].disabled
    w['Display name'].value='Changed'
    w['Create student'].clicks+=1
    assert store.get_student(s.student_id)==s
