from ui.admin.session_context import session_bank_labels
from test_bank_catalog import context
from test_selected_startup import prepare_selected_class
from database.startup import load_selected
from test_bank_lifecycle import controller

def test_exact_session_labels(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    data=load_selected(db)
    c=controller(db,data)
    c.start_selected()
    labels=session_bank_labels(db,data.truth_id,data.dare_id)
    assert 'Truth: '+data.truth.bank.bank_name+' (v1)' in labels
    assert 'Dare: '+data.dare.bank.bank_name+' (v1)' in labels
    assert labels.splitlines()==[f'Truth: {data.truth.bank.bank_name} (v1)',
                                 f'Dare: {data.dare.bank.bank_name} (v1)']
    other=controller(db,data)
    snapshot=other.recovery_status()
    assert session_bank_labels(db,snapshot.session['truth_bank_id'],snapshot.session['dare_bank_id'])==labels
    other.resume_session(c.session_id)
    assert session_bank_labels(db,other.master_data.truth_id,other.master_data.dare_id)==labels
    other.end()
