"""Composition root for the Fun-Do runtime. Legacy app.py remains separate."""

from pathlib import Path

from fundo.database.store import DEFAULT_DB
from fundo.services.foundation import get_foundation_status


def build_routes(db_path: Path):
    # Database validation precedes importing or starting UI machinery.
    status = get_foundation_status(db_path)
    from fundo.ui.shells import admin_shell, live_shell, student_shell

    # Factories allocate independent Panel widgets for each browser connection.
    return {
        "admin": lambda: admin_shell(status),
        "live": lambda: live_shell(status),
        "student": lambda: student_shell(status),
    }


def serve(db_path: Path = DEFAULT_DB, port: int = 5006):
    routes = build_routes(db_path)
    import panel as pn

    pn.extension()
    # No LAN bind or real student access before authentication and policy review.
    pn.serve(routes, address="127.0.0.1", port=port, show=False,
             title="Fun-Do", autoreload=False)
