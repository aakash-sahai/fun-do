"""Composition root for the Fun-Do runtime. Legacy app.py remains separate."""

from pathlib import Path
import secrets

from fundo.database.store import DEFAULT_DB, Database, DatabaseError
from fundo.services.foundation import get_foundation_status


def build_routes(db_path: Path):
    """Pure shell factories for preview/unit tests, not an HTTP server."""
    status = get_foundation_status(db_path)
    from fundo.ui.shells import admin_shell, live_shell, student_shell

    return {
        "admin": lambda: admin_shell(status),
        "live": lambda: live_shell(status),
        "student": lambda: student_shell(status),
    }


def build_secured_apps(status, auth, connections, audit=None, modules=None, roster=None, content=None):
    """Bind each Bokeh document to authenticated server-owned context."""
    import panel as pn
    from bokeh.application.handlers.handler import Handler
    from bokeh.application import Application
    from bokeh.application.handlers.function import FunctionHandler
    from fundo.services.auth import AuthenticationError
    from fundo.services.connections import Surface
    from fundo.ui.auth_pages import CLAIM, grant_from_request
    from fundo.ui.shells import admin_shell, live_shell, student_shell

    def factory(surface):
        def view(doc):
            session_context = doc.session_context if doc else None
            claim = session_context.token_payload.get(CLAIM) if session_context else None
            if not isinstance(claim, dict) or claim.get("app") != "/" + surface.value:
                return pn.pane.Markdown("Access denied. Open the application from its own URL.")
            grant_id = claim.get("grant_id")
            grant = auth.resolve_grant(grant_id) if surface == Surface.ADMIN and grant_id else None
            try:
                connection = connections.open(surface, grant)
            except AuthenticationError:
                return pn.pane.Markdown("Access ended. [Sign in](/login).")

            def cleanup(session_context):
                connections.close(connection.id)

            doc.on_session_destroyed(cleanup)
            if surface == Surface.ADMIN:
                # These shell operations are read-only. Every future privileged
                # command must use this same authorization boundary.
                connections.require_admin(connection.id)
                authorize = lambda: connections.require_admin(connection.id)
                shell = admin_shell(status, authenticated=True, connection_id=connection.id, audit=audit, authorize=authorize,
                                    registry=modules.registry if modules else None, roster=roster, content=content)
                audit_notice = pn.pane.Markdown("", sizing_mode="stretch_width", visible=False,
                                                styles={"background": "#fff3d4", "color": "#684500", "padding": "8px"})
                result = pn.Column(audit_notice, shell, sizing_mode="stretch_width")

                def check_audit_health():
                    count = audit.failure_count if audit is not None else 0
                    audit_notice.visible = bool(count)
                    audit_notice.object = (f"**Audit warning:** {count} record(s) could not be appended. "
                                           "Classroom operation continues. Check the configured audit folder." if count else "")

                check_audit_health()

                def check_access():
                    try:
                        connections.require_admin(connection.id)
                        check_audit_health()
                    except AuthenticationError:
                        result.objects = [pn.pane.Markdown("## Admin access ended. [Sign in again](/login).")]
                        doc.remove_periodic_callback(callback)

                callback = doc.add_periodic_callback(check_access, 2000)
                return result
            if surface == Surface.LIVE:
                return live_shell(status)
            return student_shell(status)
        def modify_document(doc):
            view(doc).server_doc(doc, title="Fun-Do")

        return modify_document

    class RequestClaim(Handler):
        def __init__(self, surface):
            super().__init__()
            self.surface = surface

        def process_request(self, request):
            grant = grant_from_request(auth, request) if self.surface == Surface.ADMIN else None
            return {CLAIM: {"app": "/" + self.surface.value, "grant_id": grant.id if grant else None}}

        def modify_document(self, doc):
            pass

    # Use Bokeh's public Application API and Panel's public server_doc.
    # Panel.io.server.build_applications is absent in older Panel releases.
    return {
        "/" + surface.value: Application(
            FunctionHandler(factory(surface)), RequestClaim(surface)
        )
        for surface in Surface
    }


def serve(db_path: Path = DEFAULT_DB, port: int = 5006, *, audit_dir=None):
    status = get_foundation_status(db_path)
    from fundo.services.auth import AuthService
    from fundo.services.audit import AuditService, audit_directory
    from fundo.services.connections import ConnectionRegistry
    from fundo.services.modules import build_module_services
    from fundo.services.roster import RosterService
    from fundo.challenges.shared import register_shared_challenges
    from fundo.services.challenge_catalog import ChallengeCatalog
    from fundo.ui.auth_pages import COOKIE, make_auth_provider
    import panel as pn

    db = Database(db_path)
    try:
        audit = AuditService(audit_directory(db_path, audit_dir))
        auth = AuthService(db, audit=audit)
        if not auth.is_configured():
            raise DatabaseError("Teacher password not configured. Run set-admin-password first.")
        connections = ConnectionRegistry(auth)
        pn.extension()
        modules = build_module_services(db, connections, audit, register_shared_challenges)
        roster = RosterService(db, connections, audit)
        content = ChallengeCatalog(db, modules.registry, connections, audit)
        apps = build_secured_apps(status, auth, connections, audit, modules, roster, content)
        # Localhost-only until LAN security and connectivity acceptance.
        pn.serve(
            apps, address="127.0.0.1", port=port, show=False,
            title="Fun-Do", autoreload=False,
            auth_provider=make_auth_provider(auth, port),
            cookie_secret=secrets.token_urlsafe(32),
            secret_key=secrets.token_bytes(32), sign_sessions=True,
            xsrf_cookies=True, exclude_cookies=[COOKIE, "_xsrf"],
            include_headers=["User-Agent"],
            websocket_origin=[f"127.0.0.1:{port}", f"localhost:{port}"],
            check_unused_sessions_milliseconds=5000,
            unused_session_lifetime_milliseconds=10000,
        )
    finally:
        db.close()
