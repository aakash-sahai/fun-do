"""Password-only local login; Bokeh HTTP and WebSocket admission."""

import asyncio
from html import escape

from bokeh.server.auth_provider import AuthProvider
from bokeh.util.token import get_token_payload
from tornado.web import RequestHandler, HTTPError

from fundo.services.auth import AuthService, AuthenticationError

COOKIE = "fundo_admin"
PUBLIC = {"/live", "/student"}
CLAIM = "fundo_connection_auth"


def grant_from_request(auth, request):
    cookie = request.cookies.get(COOKIE)
    return auth.resolve_token(getattr(cookie, "value", cookie))


def _page(title, form):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fun-Do · {escape(title)}</title><style>
body{{margin:0;background:#eff3f8;color:#142d50;font:16px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}}
main{{max-width:380px;width:calc(100% - 64px);padding:32px;border:1px solid #d2dbe7;background:white;border-radius:12px}}
label,input,button{{display:block;width:100%;box-sizing:border-box}} input{{padding:12px;border:1px solid #8398ad;border-radius:6px;margin:8px 0 18px;font:inherit}}
button{{background:#142d50;color:white;border:0;border-radius:6px;padding:12px;font:inherit;cursor:pointer}} a{{color:#142d50}}
.error{{color:#a82022}} .danger{{background:#a82022}}
</style></head><body><main><h1>Fun-Do</h1><h2>{escape(title)}</h2>{form}</main></body></html>"""


def make_auth_provider(auth: AuthService, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class LocalHandler(RequestHandler):
        def prepare(self):
            if self.request.host.lower() not in allowed_hosts:
                raise HTTPError(403)
            self.set_header("Cache-Control", "no-store")
            self.set_header("X-Content-Type-Options", "nosniff")
            self.set_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")

    class LoginHandler(LocalHandler):
        def show_form(self, error=""):
            note = f'<p class="error">{escape(error)}</p>' if error else ""
            self.write(_page("Teacher sign-in", f"""
{note}<form method="post" action="/login">{self.xsrf_form_html()}
<label for="password">Admin password</label><input id="password" name="password" type="password" autocomplete="current-password" maxlength="1024" required autofocus>
<button type="submit">Sign in</button></form><p><a href="/live">Live display</a> · <a href="/student">Student</a></p>"""))

        def get(self):
            if grant_from_request(auth, self.request):
                self.redirect("/admin")
            else:
                self.show_form()

        async def post(self):
            # Password is POST body only; never log or echo it.
            try:
                token, _ = await asyncio.to_thread(auth.authenticate_admin, self.get_body_argument("password", ""))
            except AuthenticationError as exc:
                self.set_status(401)
                self.show_form(str(exc))
                return
            previous = grant_from_request(auth, self.request)
            if previous:
                auth.revoke(previous.id, reason="relogin")
            self.set_cookie(COOKIE, token, httponly=True, samesite="Strict", path="/")
            self.redirect("/admin", status=303)

    class LogoutHandler(LocalHandler):
        def get(self):
            if grant_from_request(auth, self.request) is None:
                self.redirect("/login")
                return
            self.write(_page("Sign out", f"""<p>Sign out of this browser only?</p>
<form method="post" action="/logout">{self.xsrf_form_html()}<button class="danger" type="submit">Sign out</button></form>
<p><a href="/admin">Cancel</a></p>"""))

        def post(self):
            grant = grant_from_request(auth, self.request)
            if grant:
                auth.revoke(grant.id, reason="logout")
            self.clear_cookie(COOKIE, path="/")
            self.redirect("/login", status=303)

    class Provider(AuthProvider):
        @property
        def login_url(self):
            return "/login"

        @property
        def login_handler(self):
            return LoginHandler

        @property
        def logout_handler(self):
            return LogoutHandler

        @property
        def logout_url(self):
            return "/logout"

        @property
        def get_user(self):
            return self.admit

        def admit(self, handler):
            request = handler.request
            if request.host.lower() not in allowed_hosts:
                return None
            # Context identifies the actual app, not user query-string data.
            context = getattr(handler, "application_context", None)
            app = getattr(context, "url", None)
            public = app in PUBLIC
            if app not in PUBLIC | {"/admin", None}:
                return None
            grant = None if public else grant_from_request(auth, request)
            if not public and grant is None:
                return None
            # Clients cannot supply pre-existing document IDs or URL tokens.
            if any(key in request.arguments for key in ("bokeh-session-id", "bokeh-token")) or request.headers.get("Bokeh-Session-Id"):
                return None
            # For WebSockets, match the server-signed token's route and grant
            # to the present cookie; Bokeh separately verifies its signature.
            if request.headers.get("Upgrade", "").lower() == "websocket":
                parts = [part.strip() for part in request.headers.get("Sec-WebSocket-Protocol", "").split(",")]
                if len(parts) != 2 or parts[0] != "bokeh":
                    return None
                try:
                    claim = get_token_payload(parts[1]).get(CLAIM)
                except Exception:
                    return None
                if claim != {"app": app, "grant_id": grant.id if grant else None}:
                    return None
            return "public" if public else grant.principal_id

    return Provider()
