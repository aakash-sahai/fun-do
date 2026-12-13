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
    parser.add_argument("--db", type=Path, default=DB_PATH, help="Schema v3 settings database")
    args = parser.parse_args()
    try:
        if args.dare_bank:
            load_bank(args.dare_bank)
        if args.truth_bank:
            from engine.truth_bank_loader import load_truth_bank
            load_truth_bank(args.truth_bank)
    except BankImportError as exc:
        parser.exit(1, f"Invalid question bank:\n{exc}\n")
    from database.initialize_v3 import initialize_v3
    from database.connection import make_engine
    from database.repository import Database
    from database.settings import SettingsStore
    try:
        initialize_v3(args.db)
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f'Database initialization failed: {exc}\n')
    engine = make_engine(args.db)
    try:
        from database.startup import load_startup
        database=Database(engine)
        data=load_startup(database,truth_bank_id=args.truth_bank_id,dare_bank_id=args.dare_bank_id,
                          truth_package=args.truth_bank,dare_package=args.dare_bank)
        pn.extension('mathjax')
        loop=IOLoop.current()
        from database.sessions import SessionStore
        controller=SessionController(data.randomizer,loop.call_later,settings_store=SettingsStore(database),session_store=SessionStore(database,data))
        controller.loaded_truth_bank=data.truth
        controller.loaded_dare_bank=data.dare
        controller.master_data=data
        print(f'Truth: {data.truth.bank.bank_name} ({len(data.truth.bank.questions)} questions)')
        print(f'Dare: {data.dare.bank.bank_name} ({len(data.dare.bank.questions)} questions)')
        print(f'Roster: {len(data.randomizer.students)} students')
        pn.serve({'game':lambda:build_game(controller),'admin':lambda:build_admin(controller)},address=HOST,port=PORT,show=False,title='Math Truth or Dare',loop=loop)
    except (ValueError,RuntimeError,OSError) as exc:
        parser.exit(1,f'Application startup failed: {exc}\n')
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
