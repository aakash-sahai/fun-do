import panel as pn
from test_bank_catalog import context
from database.roster import RosterStore
from ui.admin.students import build_students

def test_merge_panel(context):
    _,db,_=context
    store=RosterStore(db)
    a=store.create_class('A','1')
    b=store.create_class('B','2')
    primary=store.create_student('Carly')
    duplicate=store.create_student('Carly')
    store.enroll(a,primary)
    store.enroll(b,duplicate)
    changes=[]
    view,render=build_students(db,on_change=lambda:changes.append(True))
    w={x.name:x for x in view.select(pn.widgets.Widget)}
    w['Primary student'].value=primary
    w['Duplicate student'].value=duplicate
    w['Preview merge'].clicks+=1
    assert w['Merge students'].disabled
    w['Confirm student merge'].value=True
    assert not w['Merge students'].disabled
    render(True)
    assert w['Merge students'].disabled
    render(False)
    w['Preview merge'].clicks+=1
    w['Confirm student merge'].value=True
    w['Merge students'].clicks+=1
    assert store.roster(b)[0].student_id==primary
    assert duplicate not in w['Duplicate student'].options.values()
    assert changes==[True]
