"""Minimal role-specific UI shells with a protected Admin view."""

import panel as pn

from fundo import MILESTONE
from fundo.services.foundation import FoundationStatus


def _header(name):
    return pn.pane.Markdown(
        f"# Fun-Do · {name}",
        styles={"background": "#142d50", "color": "white", "padding": "8px 18px"},
        sizing_mode="stretch_width",
    )


def _status(status):
    return pn.pane.Markdown(
        f"**Foundation ready** · SQLite schema {status.schema_version} · {MILESTONE}",
        styles={"color": "#14603b"},
        sizing_mode="stretch_width",
    )


def _unavailable(message):
    return pn.pane.Markdown(message, sizing_mode="stretch_width")


def admin_shell(status: FoundationStatus, *, authenticated=False, connection_id=None, audit=None, authorize=None, registry=None, roster=None, content=None):
    configuration = _unavailable("Display profiles · Audit archive · Settings")
    if authenticated and audit is not None and authorize is not None:
        open_archive = pn.widgets.Button(name="Audit archive", sizing_mode="stretch_width")
        configuration = pn.Column(_unavailable("Display profiles · Settings"), open_archive)
    if authenticated and registry is not None and authorize is not None:
        from fundo.ui.module_catalog import build_module_catalog
        configuration = pn.Column(configuration, build_module_catalog(registry))
    planning = _unavailable("Session plans · Classrooms · Content")
    if authenticated and roster is not None and authorize is not None:
        open_roster = pn.widgets.Button(name="Roster management", sizing_mode="stretch_width")
        planning = pn.Column(_unavailable("Session plans · Content"), open_roster)
    if authenticated and content is not None and authorize is not None:
        open_content = pn.widgets.Button(name="Challenge catalog", sizing_mode="stretch_width")
        planning = pn.Column(planning, open_content)
    navigation = pn.Accordion(
        ("Planning", planning),
        ("Configuration", configuration),
        active=[],
        width=245,
    )
    tabs = pn.Tabs(
        ("Session", _unavailable("No classroom session is running.")),
        ("Participants", _unavailable("Participant management is not enabled yet.")),
        ("Activity", _unavailable("Activity modules will register their own controls.")),
        ("Results", _unavailable("No session results available.")),
        dynamic=True,
        sizing_mode="stretch_width",
    )
    main = pn.Column(tabs, sizing_mode="stretch_width")
    if authenticated and audit is not None and authorize is not None:
        from fundo.ui.audit_viewer import build_audit_viewer
        from fundo.services.auth import AuthenticationError
        back = pn.widgets.Button(name="Back to classroom", width=175)

        def show_archive(event):
            try:
                authorize()
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]
                return
            main.objects = [back, build_audit_viewer(audit.store, authorize)]

        def show_classroom(event):
            try:
                authorize()
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]
                return
            main.objects = [tabs]

        open_archive.on_click(show_archive)
        back.on_click(show_classroom)
    if authenticated and roster is not None and authorize is not None:
        from fundo.ui.roster import build_roster_panel
        from fundo.services.auth import AuthenticationError
        roster_back = pn.widgets.Button(name="Back to classroom", width=175)

        def show_roster(event):
            try:
                authorize()
                main.objects = [roster_back, build_roster_panel(roster, connection_id)]
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]

        def exit_roster(event):
            try:
                authorize()
                main.objects = [tabs]
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]

        open_roster.on_click(show_roster)
        roster_back.on_click(exit_roster)
    if authenticated and content is not None and authorize is not None:
        from fundo.ui.challenge_catalog import build_challenge_catalog
        from fundo.services.auth import AuthenticationError
        content_back = pn.widgets.Button(name="Back to classroom", width=175)

        def show_content(event):
            try:
                authorize()
                main.objects = [content_back, build_challenge_catalog(content, connection_id)]
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]

        def exit_content(event):
            try:
                authorize()
                main.objects = [tabs]
            except AuthenticationError:
                main.objects = [pn.pane.Markdown("**Admin access ended.**")]

        open_content.on_click(show_content)
        content_back.on_click(exit_content)
    return pn.Column(
        _header("Admin"), _status(status),
        pn.pane.Markdown(
            f"**Teacher signed in** · Connection {connection_id[:8]} · [Sign out](/logout)"
            if authenticated else "Local preview — teacher sign-in required on the server."
        ),
        pn.Row(navigation, main, sizing_mode="stretch_width"),
        pn.pane.Markdown("[Open Live](/live) · [Open Student](/student)"),
        sizing_mode="stretch_width",
    )


def live_shell(status: FoundationStatus):
    return pn.Column(
        _header("Live"), _status(status),
        pn.pane.Markdown("## Waiting for a classroom session"),
        sizing_mode="stretch_width",
    )


def student_shell(status: FoundationStatus):
    return pn.Column(
        _header("Student"), _status(status),
        pn.pane.Markdown("## Student access is not enabled yet"),
        sizing_mode="stretch_width",
    )
