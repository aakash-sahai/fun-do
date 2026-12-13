from bokeh.document import Document
from panel.io.server import set_curdoc
from engine.session_controller import SessionController
from ui.game.layout import build_game

def test_idle_game_renders():
    controller=SessionController(None,lambda *args:None)
    with set_curdoc(Document()):
        view=build_game(controller)
        assert view.get_root() is not None
