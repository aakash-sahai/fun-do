import panel as pn
from tornado.ioloop import IOLoop
from config import HOST, PORT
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
    args = parser.parse_args()
    try:
        loaded = load_bank(args.dare_bank) if args.dare_bank else None
    except BankImportError as exc:
        parser.exit(1, f"Invalid question bank:\n{exc}\n")
    dare = loaded.bank.questions if loaded else DARE
    pn.extension('mathjax')
    loop = IOLoop.current()
    controller = SessionController(Randomizer(STUDENTS,TRUTH,dare),loop.call_later)
    controller.loaded_dare_bank = loaded
    pn.serve({'game':lambda:build_game(controller),'admin':lambda:build_admin(controller)},address=HOST,port=PORT,show=False,title='Math Truth or Dare',loop=loop)

if __name__ == '__main__':
    main()
