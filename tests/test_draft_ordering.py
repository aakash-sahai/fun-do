import pytest
from database.bank_drafts import DraftStore, StaleDraftRevision
from database.repository import Database, RecordNotFound, UnitOfWork, ConstraintViolation
from database.connection import make_engine
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from engine.session_controller import SessionController
from test_bank_catalog import context, DARE

def populated(db):
    s=DraftStore(db)
    d=s.open_draft('new','DARE')
    for code in ('A','B','C'):
        d,q=s.add_question(d.draft_id,expected_revision=d.revision,question_id=code,prompt=code)
    return s,d,s.list_questions(d.draft_id)

def test_moves_and_restart(context):
    path,db,banks=context
    s,d,(a,b,c)=populated(db)
    d,moved=s.move_question(d.draft_id,b.draft_question_id,expected_revision=3,direction='up')
    assert d.revision==4 and moved.position==1 and moved.payload==b.payload
    assert [q.draft_question_id for q in s.list_questions(d.draft_id)]==[b.draft_question_id,a.draft_question_id,c.draft_question_id]
    d,moved=s.move_question(d.draft_id,b.draft_question_id,expected_revision=4,direction='down')
    assert d.revision==5 and s.list_questions(d.draft_id)==(a,b,c)
    engine=make_engine(path)
    try:
        other=DraftStore(Database(engine))
        assert other.get_draft(d.draft_id)==d
        assert other.list_questions(d.draft_id)==(a,b,c)
    finally:
        engine.dispose()

@pytest.mark.parametrize('index,direction',[(0,'up'),(2,'down')])
def test_boundary(context,index,direction):
    path,db,banks=context
    s,d,qs=populated(db)
    before=path.read_bytes()
    assert s.move_question(d.draft_id,qs[index].draft_question_id,expected_revision=3,direction=direction)==(d,qs[index])
    assert path.read_bytes()==before

def test_single_question(context):
    path,db,banks=context
    s=DraftStore(db)
    d=s.open_draft('single','TRUTH')
    d,q=s.add_question(d.draft_id,expected_revision=0)
    before=path.read_bytes()
    for direction in ('up','down'):
        assert s.move_question(d.draft_id,q.draft_question_id,expected_revision=1,direction=direction)==(d,q)
    assert path.read_bytes()==before

def test_guards(context):
    path,db,banks=context
    s,d,qs=populated(db)
    other=s.open_draft('other','DARE')
    before=path.read_bytes()
    with pytest.raises(ValueError):
        s.move_question(d.draft_id,qs[0].draft_question_id,expected_revision=3,direction='left')
    with pytest.raises(StaleDraftRevision):
        s.move_question(d.draft_id,qs[0].draft_question_id,expected_revision=2,direction='up')
    with pytest.raises(RecordNotFound):
        s.move_question(other.draft_id,qs[0].draft_question_id,expected_revision=0,direction='down')
    assert path.read_bytes()==before

def test_rollback(context,monkeypatch):
    path,db,banks=context
    s,d,qs=populated(db)
    update=UnitOfWork.update
    def fail(self,model,key,**values):
        if model is self.models.DraftQuestion and key==qs[1].draft_question_id:
            raise ConstraintViolation('injected swap failure')
        return update(self,model,key,**values)
    monkeypatch.setattr(UnitOfWork,'update',fail)
    before=path.read_bytes()
    with pytest.raises(ConstraintViolation,match='injected'):
        s.move_question(d.draft_id,qs[0].draft_question_id,expected_revision=3,direction='down')
    assert path.read_bytes()==before
    assert s.list_questions(d.draft_id)==qs and s.get_draft(d.draft_id)==d

def test_published_isolation_and_lock(context):
    path,db,banks=context
    key=banks.import_package(DARE)
    original=banks.loaded_bank(key)
    v=banks.get_version(key)
    s=DraftStore(db)
    d=s.open_draft(v.external_bank_id,v.mode)
    qs=s.list_questions(d.draft_id)
    d,moved=s.move_question(d.draft_id,qs[0].draft_question_id,expected_revision=0,direction='down')
    assert d.asset_count==len(original.assets)
    assert banks.loaded_bank(key)==original and banks.get_version(key)==v
    data=load_startup(db)
    c=SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))
    c.start('Demo','Demo')
    before=path.read_bytes()
    with pytest.raises(ManagementLocked):
        s.move_question(d.draft_id,moved.draft_question_id,expected_revision=1,direction='up')
    engine=make_engine(path)
    try:
        with pytest.raises(ManagementLocked):
            DraftStore(Database(engine)).move_question(d.draft_id,moved.draft_question_id,expected_revision=1,direction='up')
        assert path.read_bytes()==before
    finally:
        engine.dispose()
    c.end()
    d,moved=s.move_question(d.draft_id,moved.draft_question_id,expected_revision=1,direction='up')
    assert s.list_questions(d.draft_id)==qs
