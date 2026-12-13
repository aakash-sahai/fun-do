from pathlib import Path
import pytest
from database.connection import make_engine
from database.initialize_v3 import initialize_v3
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.startup import load_startup
from database.sessions import SessionStore
from database.question_banks import QuestionBankStore
from database.recovery import read_snapshot
from database.diagnostics import report
from engine.session_controller import SessionController
from engine.truth_bank_loader import write_template

DARE=Path(__file__).parent/'fixtures'/'APPC_Sample_QB.zip'

def controller(db,data):
    return SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))

def test_fresh_v4_import_and_seed(tmp_path):
    path=initialize_v4(tmp_path/'game.db')
    package=tmp_path/'truth.xlsx'
    write_template(package,sample=True)
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db,truth_package=package,dare_package=DARE)
        again=load_startup(db,truth_package=package,dare_package=DARE)
        assert (data.truth_id,data.dare_id)==(again.truth_id,again.dare_id)
        with db.transaction() as tx:
            m=tx.models
            assert len(tx.list(m.BankCatalog))==4
            assert len(tx.list(m.BankItemOrder))==len(tx.list(m.QuestionBankItem))
            assert tx.require(m.SessionPreferences,1).class_id is None
        c=controller(db,data)
        c.start('APPC','2')
        before=path.read_bytes()
        with pytest.raises(RuntimeError,match='locked'):
            load_startup(db,dare_package=DARE)
        with pytest.raises(RuntimeError,match='locked'):
            QuestionBankStore(db).import_truth(package)
        load_startup(db)
        assert path.read_bytes()==before
        c.end()
        assert report(path)[1]
    finally:
        engine.dispose()

@pytest.mark.parametrize('phase',['READY','SPINNING','RESPONDING','VOTING','ROUND_COMPLETE'])
def test_migrate_and_resume(tmp_path,phase):
    path=initialize_v3(tmp_path/'game.db')
    engine=make_engine(path)
    try:
        db=Database(engine)
        data=load_startup(db,dare_package=DARE)
        c=controller(db,data)
        c.start('APPC','2')
        c.configure(8)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        c.advance()
        if phase!='READY':
            c.spin()
            if phase!='SPINNING':
                c._reveal(c.state.round_number,c.state.selection)
                if phase=='RESPONDING':
                    c.pause_timer()
                else:
                    c.end_response()
                    c.set_vote(0,1)
                    if phase=='ROUND_COMPLETE':
                        c.submit_draft()
        sid=c.session_id
        snapshot=read_snapshot(path)
        assert snapshot.phase==phase
    finally:
        engine.dispose()
    initialize_v4(path,migrate=True)
    assert read_snapshot(path)==snapshot
    engine=make_engine(path)
    try:
        db=Database(engine)
        startup=load_startup(db)
        restored=controller(db,startup)
        restored.resume_session(sid)
        assert restored.master_data.dare_id==data.dare_id
        assert restored.state.scores==c.state.scores
        if phase in ('SPINNING','RESPONDING'):
            restored.end_response()
        if phase in ('SPINNING','RESPONDING','VOTING'):
            restored.set_vote(0,1)
            restored.submit_draft()
        if restored.state.phase.value=='ROUND_COMPLETE':
            restored.advance()
        restored.end()
        assert report(path)[1]
        restored.start('New','3')
        assert all(score==0 for _,score in restored.state.scores)
        restored.end()
    finally:
        engine.dispose()

def test_archived_reimport_preserves_catalog(tmp_path):
    engine=make_engine(initialize_v4(tmp_path/'game.db'))
    try:
        db=Database(engine)
        store=QuestionBankStore(db)
        key=store.import_package(DARE)
        with db.transaction() as tx:
            bank=tx.require(tx.models.QuestionBank,key)
            identity=(bank.external_bank_id,bank.mode)
            tx.update(tx.models.BankCatalog,identity,active=0)
        assert store.import_package(DARE)==key
        assert store.current_id(*identity) is None
        assert store.loaded_bank(key).bank.questions
    finally:
        engine.dispose()

def test_truth_cli_refuses_v3(tmp_path):
    from database.import_truth import main
    path=initialize_v3(tmp_path/'game.db')
    package=tmp_path/'truth.xlsx'
    write_template(package,sample=True)
    before=path.read_bytes()
    with pytest.raises(SystemExit) as exc:
        main([str(package),'--db',str(path)])
    assert exc.value.code==1
    assert path.read_bytes()==before
