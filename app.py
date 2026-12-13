import panel as pn
from tornado.ioloop import IOLoop
from config import HOST, PORT, DB_PATH
from pathlib import Path
from engine.session_controller import SessionController
from ui.game.layout import build_game
from ui.admin.layout import build_admin

def main():
    import argparse
    from engine.question_bank_loader import load_bank, BankImportError
    parser = argparse.ArgumentParser()
    dare_group=parser.add_mutually_exclusive_group()
    dare_group.add_argument("--dare-bank", help="Import Dare question bank ZIP")
    dare_group.add_argument("--dare-bank-id", help="Existing external Dare Bank ID")
    truth_group=parser.add_mutually_exclusive_group()
    truth_group.add_argument("--truth-bank", help="Import Truth XLSX or ZIP")
    truth_group.add_argument("--truth-bank-id", help="Existing external Truth Bank ID")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="Schema v4 settings database")
    args = parser.parse_args()
    try:
        if args.dare_bank:
            load_bank(args.dare_bank)
        if args.truth_bank:
            from engine.truth_bank_loader import load_truth_bank
            load_truth_bank(args.truth_bank)
    except BankImportError as exc:
        parser.exit(1, f"Invalid question bank:\n{exc}\n")
    from database.initialize_v4 import initialize_v4
    from database.connection import make_engine
    from database.repository import Database
    from database.settings import SettingsStore
    try:
        initialize_v4(args.db)
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f'Database initialization failed: {exc}\n')
    engine = make_engine(args.db)
    try:
        from database.startup import load_startup, load_selected, InvalidSessionSelection
        from database.question_banks import QuestionBankStore
        database=Database(engine)
        # Explicit CLI imports remain supported, without creating a demo roster.
        banks=QuestionBankStore(database)
        with database.transaction() as tx:
            pending=bool(tx.list(tx.models.GameSession,filters={'status':'ACTIVE'}))
        if pending and (args.truth_bank or args.dare_bank):
            raise RuntimeError('Bank imports are locked during an active session')
        if not pending:
            banks.seed_builtin()
            if args.truth_bank: banks.import_truth(args.truth_bank)
            if args.dare_bank: banks.import_package(args.dare_bank)
        from database.session_preferences import SessionPreferencesStore
        from dataclasses import replace
        preferences=SessionPreferencesStore(database).load()
        if args.truth_bank_id or args.dare_bank_id:
            preferences=replace(preferences,
                truth_external_id=args.truth_bank_id or preferences.truth_external_id,
                dare_external_id=args.dare_bank_id or preferences.dare_external_id)
        data=None
        if not pending:
            try: data=load_selected(database,preferences=preferences)
            except InvalidSessionSelection: pass
        pn.extension('mathjax')
        loop=IOLoop.current()
        from database.sessions import SessionStore
        controller=SessionController(data.randomizer if data else None,loop.call_later,settings_store=SettingsStore(database),session_store=SessionStore(database,data))
        controller._use_master_data(data)
        pn.serve({'game':lambda:build_game(controller),'admin':lambda:build_admin(controller)},address=HOST,port=PORT,show=False,title='Math Truth or Dare',loop=loop)
    except (ValueError,RuntimeError,OSError) as exc:
        parser.exit(1,f'Application startup failed: {exc}\n')
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
