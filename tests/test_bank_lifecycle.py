"""Integrated package publication, historical content and recovery acceptance."""
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import base64
import pytest
from openpyxl import load_workbook
from database.connection import make_engine
from database.initialize_v4 import initialize_v4
from database.repository import Database
from database.question_banks import QuestionBankStore
from database.management import ManagementLocked
from database.startup import load_startup
from database.sessions import SessionStore
from database.recovery import read_snapshot
from database.diagnostics import report
from engine.session_controller import SessionController
from engine.truth_bank_loader import write_template
from test_roster_import_lifecycle import historical_rows

DARE=Path(__file__).parent/'fixtures'/'APPC_Sample_QB.zip'
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=')

def truth_package(tmp_path):
    workbook=tmp_path/'truth.xlsx'
    write_template(workbook,sample=True)
    wb=load_workbook(workbook)
    wb['Questions'].cell(2,4,'images/prompt.png')
    wb.save(workbook)
    wb.close()
    package=tmp_path/'truth.zip'
    with ZipFile(package,'w') as z:
        z.write(workbook,'QuestionBank.xlsx')
        z.writestr('images/prompt.png',PNG)
    return package

def revision(source,destination):
    with ZipFile(source) as z:
        entries={n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    wb=load_workbook(BytesIO(entries['QuestionBank.xlsx']))
    sheet=wb['Questions']
    # Change a prompt and reverse the published question order.
    rows=list(sheet.values)
    header,questions=rows[0],rows[1:]
    questions=[list(row) for row in questions if any(v is not None for v in row)]
    prompt=header.index('prompt')
    questions[0][prompt]+=' Explain your reasoning.'
    sheet.delete_rows(2,sheet.max_row-1)
    for row in reversed(questions):
        sheet.append(row)
    out=BytesIO()
    wb.save(out)
    wb.close()
    entries['QuestionBank.xlsx']=out.getvalue()
    with ZipFile(destination,'w') as z:
        for name,data in entries.items():
            z.writestr(name,data)
    return destination

def publish(store,source,mode,action):
    preview=store.preview_import(source,mode)
    assert preview.action==action
    result=store.commit_import(preview,confirmed=True)
    assert result.action==action
    return result.catalog

def controller(db,data):
    return SessionController(data.randomizer,lambda *args:None,session_store=SessionStore(db,data))

@pytest.mark.parametrize('mode',['TRUTH','DARE'])
def test_publication_history_and_recovery(tmp_path,mode):
    path=initialize_v4(tmp_path/'game.db')
    source=truth_package(tmp_path) if mode=='TRUTH' else DARE
    changed=revision(source,tmp_path/'revision.zip')
    engine=make_engine(path)
    try:
        db=Database(engine)
        s=QuestionBankStore(db)
        original=publish(s,source,mode,'CREATE')
        key=original.latest.bank_id
        identity=(original.external_bank_id,mode)
        content=s.loaded_bank(key)
        assert content.assets
        assert publish(s,source,mode,'REUSE').latest.bank_id==key
        data=load_startup(db,**{mode.lower()+'_bank_id':identity[0]})
        c=controller(db,data)
        c.start('Demo','Demo')
        c.configure(8 if mode=='TRUTH' else 0)
        c.spin()
        c._reveal(c.state.round_number,c.state.selection)
        c.end_response()
        c.complete_votes(1,0,0)
        sid=c.session_id
        snapshot=read_snapshot(path)
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        s=QuestionBankStore(db)
        before=path.read_bytes()
        p=s.preview_import(changed,mode)
        assert p.action=='NEW_VERSION'
        with pytest.raises(ManagementLocked):
            s.commit_import(p,confirmed=True)
        with pytest.raises(ManagementLocked):
            s.archive_bank(*identity)
        assert path.read_bytes()==before
        assert read_snapshot(path)==snapshot
        c=controller(db,load_startup(db))
        c.resume_session(sid)
        recovered=getattr(c.master_data,mode.lower())
        assert recovered==content
        assert sum(score for _,score in c.state.scores)==100
        c.end()
        history=historical_rows(path,sid)
        s.archive_bank(*identity)
        newer=publish(s,changed,mode,'NEW_VERSION')
        assert not newer.active
        assert newer.latest.bank_version==2
        assert s.current_id(*identity) is None
        assert s.loaded_bank(key)==content
        assert historical_rows(path,sid)==history
        revised=s.loaded_bank(newer.latest.bank_id)
        assert tuple(q.code for q in revised.bank.questions)==tuple(q.code for q in reversed(content.bank.questions))
        assert revised.bank.questions[-1].prompt!=content.bank.questions[0].prompt
        assert revised.assets==content.assets
        assert publish(s,changed,mode,'REUSE').latest.bank_id==newer.latest.bank_id
        s.restore_bank(*identity)
        assert report(path)[1]
    finally:
        engine.dispose()
    engine=make_engine(path)
    try:
        db=Database(engine)
        s=QuestionBankStore(db)
        assert s.current_id(*identity)==newer.latest.bank_id
        data=load_startup(db,**{mode.lower()+'_bank_id':identity[0]})
        assert getattr(data,mode.lower())==revised
        c=controller(db,data)
        c.start('Demo','Demo')
        assert all(score==0 for _,score in c.state.scores)
        c.end()
        assert historical_rows(path,sid)==history
        assert s.loaded_bank(key)==content
        assert report(path)[1]
    finally:
        engine.dispose()
