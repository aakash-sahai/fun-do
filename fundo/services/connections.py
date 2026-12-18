"""Server-owned logical browser connections and shared command context."""
from dataclasses import dataclass
from enum import StrEnum
import threading
from uuid import uuid4

from fundo.core.types import Role
from fundo.services.auth import AuthService, AuthenticationError, Grant


class Surface(StrEnum):
    ADMIN = "admin"
    LIVE = "live"
    STUDENT = "student"


@dataclass(frozen=True)
class Connection:
    id: str
    surface: Surface
    grant_id: str | None
    principal_id: str | None


@dataclass(frozen=True)
class CommandContext:
    connection_id: str
    actor_id: str
    actor_role: Role
    subject_id: str
    origin: str = "DIRECT"


class ConnectionRegistry:
    def __init__(self, auth: AuthService):
        self._auth = auth
        self._lock = threading.RLock()
        self._connections: dict[str, Connection] = {}

    def open(self, surface: Surface, grant: Grant | None = None) -> Connection:
        if surface == Surface.ADMIN:
            if grant is None or self._auth.resolve_grant(grant.id) != grant or grant.role != Role.ADMIN:
                raise AuthenticationError("Admin sign-in required.")
        elif grant is not None:
            raise AuthenticationError("Authenticated public views are not implemented yet.")
        connection = Connection(str(uuid4()), surface, grant.id if grant else None,
                                grant.principal_id if grant else None)
        with self._lock:
            self._connections[connection.id] = connection
        return connection

    def close(self, connection_id: str):
        with self._lock:
            self._connections.pop(connection_id, None)

    def get(self, connection_id: str) -> Connection | None:
        with self._lock:
            return self._connections.get(connection_id)

    def require_admin(self, connection_id: str) -> CommandContext:
        """Called before *each* privileged operation; never use UI-supplied identity."""
        connection = self.get(connection_id)
        if connection is None or connection.surface != Surface.ADMIN or connection.grant_id is None:
            raise AuthenticationError("Admin sign-in required.")
        grant = self._auth.resolve_grant(connection.grant_id)
        if grant is None or grant.role != Role.ADMIN or grant.principal_id != connection.principal_id:
            self.close(connection_id)
            raise AuthenticationError("Admin access ended; sign in again.")
        return CommandContext(connection.id, grant.principal_id, grant.role, grant.principal_id)

    def snapshot(self) -> tuple[Connection, ...]:
        with self._lock:
            return tuple(self._connections.values())
