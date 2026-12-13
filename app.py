import panel as pn
from tornado.ioloop import IOLoop
from config import HOST, PORT, DB_PATH
from pathlib import Path
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from ui.game.layout import build_game
from ui.admin.layout import build_admin

def main():
    import argparse
    from engine.question_bank_loader import load_bank, BankImportError
    parser = argparse.ArgumentParser()
    parser.add_argument("--dare-bank", help="Validated Dare question bank ZIP")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="Schema v2 settings database")
    args = parser.parse_args()
    try:
        loaded = load_bank(args.dare_bank) if args.dare_bank else None
    except BankImportError as exc:
        parser.exit(1, f"Invalid question bank:\n{exc}\n")
    dare = loaded.bank.questions if loaded else DARE
    from database.initialize_v2 import initialize_v2
    from database.connection import make_engine
    from database.repository import Database
    from database.settings import SettingsStore
    try:
        initialize_v2(args.db)
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f'Database initialization failed: {exc}\n')
    engine = make_engine(args.db)
    pn.extension('mathjax')
    loop = IOLoop.current()
    controller = SessionController(Randomizer(STUDENTS,TRUTH,dare),loop.call_later,
                                   settings_store=SettingsStore(Database(engine)))
    controller.loaded_dare_bank = loaded
    try:
        pn.serve({'game':lambda:build_game(controller),'admin':lambda:build_admin(controller)},address=HOST,port=PORT,show=False,title='Math Truth or Dare',loop=loop)
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
