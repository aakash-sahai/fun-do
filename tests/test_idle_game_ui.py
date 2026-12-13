from bokeh.document import Document
import panel as pn
from engine.session_controller import SessionController
from ui.game.layout import build_game

def test_idle_game_renders():
    controller=SessionController(None,lambda *args:None)
    with pn.io.state.set_curdoc(Document()):
        view=build_game(controller)
        assert view is not None
