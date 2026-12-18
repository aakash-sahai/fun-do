"""M8.1b credential, grant, connection and authenticated route acceptance."""

import asyncio
import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests
from sqlalchemy import select
from bokeh.protocol import Protocol
from bokeh.util.token import get_token_payload
from tornado.httpclient import HTTPRequest
from tornado.websocket import websocket_connect

from fundo.database.models import Credential, Principal, SessionExecution
from fundo.database.store import Database, initialize_database
from fundo.services.auth import AuthService, AuthenticationError, hash_password, set_admin_password, verify_password
from fundo.services.connections import ConnectionRegistry, Surface

PASSWORD = "synthetic-password-123"


@pytest.fixture
def auth_db(tmp_path):
    path = tmp_path / "auth.db"
    initialize_database(path)
    db = Database(path)
    try:
        yield db
    finally:
        db.close()


def test_hashing_and_initial_setup(auth_db):
    with pytest.raises(ValueError):
        hash_password("short")
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first)
    assert not verify_password("wrong", first)
    assert not verify_password(PASSWORD, "bad hash")
    auth = AuthService(auth_db)
    assert not auth.is_configured()
    assert auth.resolve_token("fake") is None
    principal_id = set_admin_password(auth_db, PASSWORD)
    assert auth.is_configured()
    with pytest.raises(AuthenticationError):
        set_admin_password(auth_db, "other-password")
    with auth_db.transaction() as tx:
        assert tx.get(Principal, principal_id).role == "ADMIN"
        saved_hash = tx.get(Credential, principal_id).password_hash
        assert PASSWORD not in saved_hash and verify_password(PASSWORD, saved_hash)
        assert tx.scalars(select(SessionExecution)).all() == []


def test_grants_connections_and_reset(auth_db):
    identity = set_admin_password(auth_db, PASSWORD)
    auth = AuthService(auth_db)
    registry = ConnectionRegistry(auth)
    token_a, a = auth.authenticate_admin(PASSWORD)
    token_b, b = auth.authenticate_admin(PASSWORD)
    assert token_a != token_b and a.id != b.id and a.principal_id == b.principal_id == identity
    assert auth.resolve_token(token_a) == a
    assert auth.resolve_token(a.id) is None  # grant identity is not a credential
    one = registry.open(Surface.ADMIN, a)
    two = registry.open(Surface.ADMIN, a)
    three = registry.open(Surface.ADMIN, b)
    public = registry.open(Surface.LIVE)
    student = registry.open(Surface.STUDENT)
    assert len({c.id for c in registry.snapshot()}) == 5
    assert registry.require_admin(one.id).actor_id == identity
    assert registry.require_admin(two.id).subject_id == identity
    for connection in [public, student]:
        with pytest.raises(AuthenticationError):
            registry.require_admin(connection.id)
    with pytest.raises(AuthenticationError):
        registry.open(Surface.ADMIN)
    registry.close(one.id)
    with pytest.raises(AuthenticationError):
        registry.require_admin(one.id)
    assert registry.require_admin(two.id).actor_id == identity
    auth.revoke(a.id)
    assert auth.resolve_token(token_a) is None
    with pytest.raises(AuthenticationError):
        registry.require_admin(two.id)
    assert registry.require_admin(three.id).actor_id == identity
    assert AuthService(auth_db).resolve_token(token_b) is None  # restart
    assert set_admin_password(auth_db, "replacement-password", reset=True) == identity
    assert auth.resolve_token(token_b) is None
    with pytest.raises(AuthenticationError):
        registry.require_admin(three.id)
    with pytest.raises(AuthenticationError):
        auth.authenticate_admin(PASSWORD)
    assert auth.authenticate_admin("replacement-password")[1].principal_id == identity
    with auth_db.transaction() as tx:
        assert tx.scalars(select(SessionExecution)).all() == []


def test_failed_login_throttling(auth_db):
    set_admin_password(auth_db, PASSWORD)
    clock = [0.]
    auth = AuthService(auth_db, clock=lambda: clock[0])
    for _ in range(5):
        with pytest.raises(AuthenticationError, match="Invalid"):
            auth.authenticate_admin("wrong")
    with pytest.raises(AuthenticationError, match="Too many"):
        auth.authenticate_admin(PASSWORD)
    clock[0] = 31.
    assert auth.authenticate_admin(PASSWORD)[1].role == "ADMIN"


def test_serve_requires_configured_password(auth_db):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "fundo", "serve", "--db", str(auth_db.path)],
        cwd=root, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 1
    assert "set-admin-password" in result.stderr


def test_http_and_websocket_authentication(auth_db, tmp_path):
    """Actual local server: independent sessions, route/token binding and logout."""
    set_admin_password(auth_db, PASSWORD)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    root = Path(__file__).resolve().parents[1]
    with (tmp_path / "server.log").open("w+") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "fundo", "serve", "--db", str(auth_db.path), "--port", str(port)],
            cwd=root, stdout=log, stderr=log,
        )
        try:
            deadline = time.monotonic() + 20
            while True:
                try:
                    if requests.get(base + "/login", timeout=1).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                if server.poll() is not None or time.monotonic() > deadline:
                    log.seek(0)
                    pytest.fail(f"Server did not start: {log.read()}")
                time.sleep(.1)

            def login_session():
                s = requests.Session()
                response = s.get(base + "/login", timeout=5)
                assert response.status_code == 200
                csrf = s.cookies["_xsrf"]
                response = s.post(base + "/login", data={"_xsrf": csrf, "password": PASSWORD},
                                  allow_redirects=False, timeout=5)
                assert response.status_code == 303
                assert "HttpOnly" in response.headers["Set-Cookie"]
                assert "SameSite=Strict" in response.headers["Set-Cookie"]
                return s

            def token(s, route):
                response = s.get(base + "/" + route, allow_redirects=False, timeout=5)
                assert response.status_code == 200
                return re.search(r'"token"\s*:\s*"([^"]+)"', response.text).group(1)

            def request(s, route):
                return HTTPRequest(base.replace("http:", "ws:") + "/" + route + "/ws",
                                   headers={"Cookie": "; ".join(f"{k}={v}" for k, v in s.cookies.items()),
                                            "Origin": base},
                                   connect_timeout=5, request_timeout=5)

            async def pull(s, route, t):
                ws = await asyncio.wait_for(websocket_connect(request(s, route), subprotocols=["bokeh", t]), 7)
                try:
                    fragments = [await asyncio.wait_for(ws.read_message(), 5) for _ in range(3)]
                    assert json.loads(fragments[0])["msgtype"] == "ACK"
                    msg = Protocol().create("PULL-DOC-REQ")
                    for part in (msg.header_json, msg.metadata_json, msg.content_json):
                        await ws.write_message(part)
                    fragments = [await asyncio.wait_for(ws.read_message(), 5) for _ in range(3)]
                    assert json.loads(fragments[0])["msgtype"] == "PULL-DOC-REPLY"
                    return fragments[2]
                finally:
                    ws.close()

            async def reject(s, route, t):
                from tornado.httpclient import HTTPClientError
                from tornado.websocket import WebSocketError
                try:
                    ws = await asyncio.wait_for(websocket_connect(request(s, route),
                                                subprotocols=["bokeh", t]), 7)
                except (HTTPClientError, WebSocketError):
                    return
                try:
                    assert await asyncio.wait_for(ws.read_message(), 5) is None
                finally:
                    ws.close()

            public = requests.Session()
            assert public.get(base + "/admin", allow_redirects=False, timeout=5).status_code == 302
            public.get(base + "/login", timeout=5)
            assert public.post(base + "/login", data={"password": PASSWORD},
                               allow_redirects=False, timeout=5).status_code == 403
            assert public.post(base + "/login", data={"_xsrf": public.cookies["_xsrf"], "password": "wrong"},
                               allow_redirects=False, timeout=5).status_code == 401
            a, b = login_session(), login_session()
            at, bt = token(a, "admin"), token(b, "admin")
            at2 = token(a, "admin")
            lt, st = token(public, "live"), token(public, "student")
            claim = get_token_payload(at)
            assert a.cookies["fundo_admin"] not in json.dumps(claim)
            assert claim["fundo_connection_auth"]["grant_id"] != get_token_payload(bt)["fundo_connection_auth"]["grant_id"]

            async def exercise():
                for session, route, t, needle in [
                    (a, "admin", at, "Teacher signed in"), (b, "admin", bt, "Teacher signed in"),
                    (public, "live", lt, "Waiting for a classroom session"),
                    (public, "student", st, "Student access is not enabled"),
                ]:
                    assert needle in await pull(session, route, t)
                first = await pull(a, "admin", at)
                second = await pull(a, "admin", at2)
                assert re.search(r"Connection ([0-9a-f]{8})", first).group(1) != re.search(r"Connection ([0-9a-f]{8})", second).group(1)
                await reject(public, "admin", at)
                await reject(b, "admin", at)
                await reject(a, "admin", lt)
                assert a.post(base + "/logout", allow_redirects=False, timeout=5).status_code == 403
                assert a.post(base + "/logout", data={"_xsrf": a.cookies["_xsrf"]},
                              allow_redirects=False, timeout=5).status_code == 303
                await reject(a, "admin", at)
                await reject(a, "admin", at2)
                assert "Teacher signed in" in await pull(b, "admin", bt)
                assert a.get(base + "/admin", allow_redirects=False, timeout=5).status_code == 302

            asyncio.run(exercise())
            from fundo.services.audit import AuditStore, audit_directory
            audit = AuditStore(audit_directory(auth_db.path))
            records = [record for name in audit.list_archives()
                       for record in audit.read_archive(name).records]
            assert [record["event_type"] for record in records] == [
                "auth.login_rejected", "auth.login_succeeded", "auth.login_succeeded", "auth.grant_revoked",
            ]
            assert PASSWORD not in json.dumps(records)
            assert b.cookies["fundo_admin"] not in json.dumps(records)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
