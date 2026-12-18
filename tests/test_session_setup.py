from ui.admin.session_setup import build_session_setup
from test_bank_catalog import context
from test_selected_startup import prepare_selected_class
from database.session_preferences import SessionPreferencesStore

def test_setup_unset(context):
    path,db,banks=context
    before=path.read_bytes()
    view,proposed,render=build_session_setup(db)
    render(False)
    assert not proposed().complete
    assert path.read_bytes()==before

def test_setup_saved_and_locked(context):
    path,db,banks=context
    p,ids,key=prepare_selected_class(db,banks)
    view,proposed,render=build_session_setup(db)
    render(False)
    assert proposed()==p
    render(True)
    assert all(view[i].disabled for i in range(1,5))
    render(False)
    banks.archive_bank(p.dare_external_id,'DARE')
    render(False)
    assert proposed().dare_external_id is None
    assert SessionPreferencesStore(db).load()==p
