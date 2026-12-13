"""End-to-end acceptance of persistent authoring and historical gameplay."""
from io import BytesIO
import pytest
from database.bank_drafts import DraftStore
from database.connection import make_engine
from database.repository import Database, RecordNotFound, UnitOfWork
from database.question_banks import QuestionBankStore
from database.initialize_v4 import initialize_v4
from database.management import ManagementLocked
from database.startup import load_startup
from database.recovery import read_snapshot
from database.diagnostics import report
from engine.question_bank import duration_seconds
from test_bank_lifecycle import controller, PNG
from test_bank_catalog import context, DARE
from test_roster_import_lifecycle import historical_rows

def publish(s,d):
    return s.publish_draft(s.preview_publication(d.draft_id,expected_revision=d.revision),confirmed=True)

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_authoring_lifecycle(tmp_path,mode):
    path=initialize_v4(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        banks=QuestionBankStore(db)
        s=DraftStore(db)
        d=s.open_draft('authored',mode)
        d=s.update_metadata(d.draft_id,expected_revision=0,name='Authored',subject='Math')
        fields=dict(prompt='First prompt',question_id='Q1',prompt_image='images/a.png')
        if mode=='DARE':
            fields.update(correct_answer='1',time_seconds=7)
        d,q=s.add_question(d.draft_id,expected_revision=d.revision,**fields)
        d,a=s.put_asset(d.draft_id,'images/a.png',PNG,expected_revision=d.revision)
        assert s.validate_draft(d.draft_id).can_publish
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        banks=QuestionBankStore(db)
        s=DraftStore(db)
        assert s.open_draft('authored',mode)==d
        original=publish(s,d).catalog
        key=original.latest.bank_id
        old=banks.loaded_bank(key)
        d=s.open_draft('authored',mode)
        q=s.list_questions(d.draft_id)[0]
        d,copy=s.duplicate_question(d.draft_id,q.draft_question_id,expected_revision=d.revision,new_code='Q2')
        d,copy=s.update_question(d.draft_id,copy.draft_question_id,expected_revision=d.revision,prompt='Second prompt')
        d,copy=s.move_question(d.draft_id,copy.draft_question_id,expected_revision=d.revision,direction='up')
        p=s.preview_publication(d.draft_id,expected_revision=d.revision)
        data=load_startup(db,**{mode.lower()+'_bank_id':'authored'})
        c=controller(db,data)
        c.start('Demo','Demo')
        c.configure(8 if mode=='TRUTH' else 0)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        sid=c.session_id
        snapshot=read_snapshot(path)
        with pytest.raises(ManagementLocked):
            s.publish_draft(p,confirmed=True)
        assert s.get_draft(d.draft_id)==d
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        banks=QuestionBankStore(db)
        s=DraftStore(db)
        assert read_snapshot(path)==snapshot
        c=controller(db,load_startup(db))
        c.resume_session(sid)
        assert getattr(c.master_data,mode.lower())==old
        if mode=='DARE':
            assert duration_seconds(c.state.selection.question.time_minutes)==7
        c.end_response()
        c.complete_votes(1,0,0)
        c.end()
        history=historical_rows(path,sid)
        result=publish(s,d)
        assert result.action=='NEW_VERSION'
        newkey=result.catalog.latest.bank_id
        assert [q.code for q in banks.loaded_bank(newkey).bank.questions]==['Q2','Q1']
        assert banks.loaded_bank(key)==old
        assert historical_rows(path,sid)==history
        with pytest.raises(RecordNotFound):
            s.get_draft(d.draft_id)
        duplicate=s.duplicate_bank(key,'historical-copy')
        copykey=publish(s,duplicate).catalog.latest.bank_id
        assert banks.loaded_bank(copykey).bank.questions==old.bank.questions
        assert banks.loaded_bank(copykey).assets==old.assets
        package=banks.export_bank(key)
        from engine.question_bank_loader import load_bank
        from engine.truth_bank_loader import load_truth_bank
        restored=(load_truth_bank if mode=='TRUTH' else load_bank)(BytesIO(package.content))
        assert restored.bank.questions==old.bank.questions
        assert restored.assets==old.assets
        # Import the historical package into an independent database.
        other=initialize_v4(tmp_path/'other.db')
        other_engine=make_engine(other)
        try:
            other_db=Database(other_engine)
            other_banks=QuestionBankStore(other_db)
            p=other_banks.preview_import(BytesIO(package.content),mode)
            imported=other_banks.commit_import(p,confirmed=True)
            assert other_banks.loaded_bank(imported.catalog.latest.bank_id)==old
            c2=controller(other_db,load_startup(other_db,**{mode.lower()+'_bank_id':'authored'}))
            c2.start('Demo','Demo')
            c2.end()
            assert report(other)[1]
        finally:
            other_engine.dispose()
        assert historical_rows(path,sid)==history
        assert report(path)[1]
    finally:
        engine.dispose()

def test_duplicate_rollback(context,monkeypatch):
    path,db,banks=context
    key=banks.import_package(DARE)
    s=DraftStore(db)
    before=path.read_bytes()
    original=UnitOfWork.add
    def fail(self,model,**values):
        if model is self.models.DraftAsset:
            raise RuntimeError('Injected asset copy failure')
        return original(self,model,**values)
    monkeypatch.setattr(UnitOfWork,'add',fail)
    with pytest.raises(RuntimeError,match='Injected asset copy failure'):
        s.duplicate_bank(key,'copy')
    assert s.list_drafts()==()
    assert path.read_bytes()==before
