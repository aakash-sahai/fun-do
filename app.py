import panel as pn
from tornado.ioloop import IOLoop
from config import HOST, PORT
from engine.demo_data import STUDENTS, TRUTH, DARE
from engine.randomizer import Randomizer
from engine.session_controller import SessionController
from ui.game.layout import build_game
from ui.admin.layout import build_admin

def main():
    pn.extension('mathjax')
    loop = IOLoop.current()
    controller = SessionController(Randomizer(STUDENTS,TRUTH,DARE),loop.call_later)
    pn.serve({'game':lambda:build_game(controller),'admin':lambda:build_admin(controller)},address=HOST,port=PORT,show=False,title='Math Truth or Dare',loop=loop)

if __name__ == '__main__':
    main()
