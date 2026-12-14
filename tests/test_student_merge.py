import pytest
from test_bank_catalog import context
from database.roster import RosterStore
from database.student_merge import preview_merge,commit_merge
from database.roster_import import parse_roster
from database.roster_preview import preview_import

def test_merge_preserves_enrollment_and_import_identity(context):
    _,db,_=context
    store=RosterStore(db)
    a=store.create_class('A','1')
    b=store.create_class('B','2')
    target=store.create_student('Carly')
    source=store.create_student('Carly',external_id='123')
    store.enroll(a,target)
    store.enroll(b,source)
    plan=preview_merge(db,source,target)
    with pytest.raises(ValueError):
        commit_merge(db,plan)
    commit_merge(db,plan,confirmed=True)
    assert store.get_student(source).display_name=='Carly'
    assert store.get_student(target).external_id=='123'
    assert not store.get_enrollment(b,source).active
    assert store.roster(b)[0].student_id==target
    assert [s.student_id for s in store.search_students('Carly')]==[target]
    with pytest.raises(ValueError):
        store.reactivate_enrollment(b,source)
    with db.transaction() as tx:
        assert tx.require(tx.models.StudentMerge,source).target_id==target

def test_conflict_and_stale_preview(context):
    _,db,_=context
    store=RosterStore(db)
    a=store.create_student('Alex',external_id='1')
    b=store.create_student('Alex',external_id='2')
    with pytest.raises(ValueError):
        preview_merge(db,a,b)
    c=store.create_student('Alex')
    plan=preview_merge(db,c,a)
    store.edit_student(c,display_name='Changed')
    with pytest.raises(ValueError):
        commit_merge(db,plan,confirmed=True)
    assert len(store.search_students('Changed'))==1
