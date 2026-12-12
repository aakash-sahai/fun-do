import panel as pn
from config import HOST, PORT
from database.initialize import initialize
from ui.game.layout import build_game
from ui.admin.layout import build_admin

def main():
    initialize()
    pn.extension("tabulator", "katex")
    pn.serve({"game": build_game, "admin": build_admin}, address=HOST, port=PORT, show=False, title="Math Truth or Dare")

if __name__ == "__main__":
    main()
