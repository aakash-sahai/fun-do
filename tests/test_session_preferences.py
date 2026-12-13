import pytest
from database.session_preferences import SessionPreferencesStore
from database.roster import RosterStore
from database.repository import Database, RecordNotFound
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from test_bank_lifecycle import controller
from test_bank_catalog import context, DARE

def selections(db,banks):
    cid=RosterStore(db).create_class('Math','1')
    banks.seed_builtin()
    return dict(class_id=cid,truth_external_id='__builtin_truth__',
                dare_external_id='__builtin_dare__')

def test_initial_unset(context):
    path,db,banks=context
    before=path.read_bytes()
    p=SessionPreferencesStore(db).load()
    assert not p.complete
    assert (p.class_id,p.truth_external_id,p.dare_external_id)==(None,None,None)
    assert path.read_bytes()==before

def test_persistence_and_clear(context):
    path,db,banks=context
    s=SessionPreferencesStore(db)
    values=selections(db,banks)
    p=s.save(**values)
    assert p.complete
    engine=make_engine(path)
    try:
        other=SessionPreferencesStore(Database(engine))
        assert other.load()==p
        before=path.read_bytes()
        assert other.save(**values)==p
        assert path.read_bytes()==before
        assert not other.save(**dict(values,dare_external_id=None)).complete
        assert s.load().dare_external_id is None
    finally:
        engine.dispose()

@pytest.mark.parametrize('field,value,error',[
    ('class_id',True,ValueError),
    ('class_id',999,RecordNotFound),
    ('truth_external_id','__builtin_dare__',RecordNotFound),
    ('dare_external_id','missing',RecordNotFound),
    ('dare_external_id','',ValueError),
])
def test_invalid_atomic(context,field,value,error):
    path,db,banks=context
    s=SessionPreferencesStore(db)
    values=selections(db,banks)
    p=s.save(**values)
    before=path.read_bytes()
    with pytest.raises(error):
        s.save(**dict(values,**{field:value}))
    assert s.load()==p
    assert path.read_bytes()==before

def test_archived_selection_retained(context):
    path,db,banks=context
    values=selections(db,banks)
    key=banks.import_package(DARE)
    values['dare_external_id']=banks.get_version(key).external_bank_id
    s=SessionPreferencesStore(db)
    p=s.save(**values)
    banks.archive_bank(values['dare_external_id'],'DARE')
    assert s.load()==p
    with pytest.raises(ValueError,match='archived'):
        s.save(**values)
    banks.restore_bank(values['dare_external_id'],'DARE')
    RosterStore(db).archive_class(values['class_id'])
    assert s.load()==p
    with pytest.raises(ValueError,match='archived'):
        s.save(**values)

def test_management_lock(context):
    path,db,banks=context
    values=selections(db,banks)
    s=SessionPreferencesStore(db)
    p=s.save(**values)
    c=controller(db,load_startup(db))
    c.start('Demo','Demo')
    before=path.read_bytes()
    assert s.load()==p
    with pytest.raises(ManagementLocked):
        s.save(**dict(values,class_id=None))
    assert path.read_bytes()==before
    c.end()
