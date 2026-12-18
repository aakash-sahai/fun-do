"""Local credentials and process-lifetime authenticated grants.

Cookies contain random bearer tokens; only their digests are retained here.
Grant IDs are server-side identities, not accepted as bearer credentials.
"""
from dataclasses import dataclass
import hashlib
import hmac
import secrets
import threading
from time import monotonic

from sqlalchemy import select
from fundo.core.types import Role
from fundo.database.models import Credential, Principal, utc_now
from fundo.database.store import Database

_ITERATIONS = 600_000
_MAX_PASSWORD = 1024


class AuthenticationError(RuntimeError):
    pass


def hash_password(password: str) -> str:
    if not isinstance(password, str) or not 8 <= len(password) <= _MAX_PASSWORD:
        raise ValueError("Choose a password from 8 to 1024 characters.")
    salt = secrets.token_bytes(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${result.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    if not isinstance(password, str) or len(password) > _MAX_PASSWORD:
        return False
    try:
        scheme, rounds, salt_hex, result_hex = encoded.split("$")
        salt, result = bytes.fromhex(salt_hex), bytes.fromhex(result_hex)
        if scheme != "pbkdf2_sha256" or int(rounds) != _ITERATIONS or len(salt) != 16 or len(result) != 32:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rounds))
        return hmac.compare_digest(actual, result)
    except (AttributeError, ValueError, TypeError):
        return False


def set_admin_password(db: Database, password: str, *, reset=False, audit=None):
    encoded = hash_password(password)
    with db.transaction() as tx:
        principal = tx.scalar(select(Principal).where(Principal.role == Role.ADMIN))
        if principal is None:
            if reset:
                raise AuthenticationError("Admin password is not configured; use set-admin-password.")
            principal = Principal(role=Role.ADMIN)
            tx.add(principal)
            tx.flush()
        credential = tx.get(Credential, principal.id)
        if credential is not None and not reset:
            raise AuthenticationError("Admin password already configured. Use --reset to replace it.")
        if credential is None:
            if reset:
                raise AuthenticationError("Admin password is not configured; omit --reset.")
            tx.add(Credential(principal_id=principal.id, password_hash=encoded))
        else:
            credential.password_hash = encoded
            credential.updated_at = utc_now()
        principal.active = True
        principal_id = principal.id
    # Append only after the database transaction committed. Never log the hash.
    if audit is not None:
        audit.record("auth.password_reset" if reset else "auth.password_configured",
                     actor_role="SYSTEM", subject_id=principal_id,
                     origin="CLI", before={"configured": bool(reset)}, after={"configured": True})
    return principal_id


@dataclass(frozen=True)
class Grant:
    id: str
    principal_id: str
    role: Role


@dataclass(frozen=True)
class _Record:
    grant: Grant
    token_digest: str
    credential_fingerprint: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class AuthService:
    def __init__(self, db: Database, *, clock=monotonic, audit=None):
        self._db = db
        self._clock = clock
        self._audit = audit
        self._lock = threading.RLock()
        self._by_id: dict[str, _Record] = {}
        self._by_digest: dict[str, str] = {}
        self._failures = 0
        self._retry_at = 0.0

    def _admin_credential(self):
        with self._db.transaction() as tx:
            row = tx.execute(
                select(Principal.id, Credential.password_hash)
                .join(Credential, Credential.principal_id == Principal.id)
                .where(Principal.role == Role.ADMIN, Principal.active.is_(True))
            ).one_or_none()
            return tuple(row) if row else None

    def is_configured(self):
        return self._admin_credential() is not None

    def authenticate_admin(self, password: str) -> tuple[str, Grant]:
        with self._lock:
            if self._clock() < self._retry_at:
                raise AuthenticationError("Too many attempts. Try again in 30 seconds.")
            credential = self._admin_credential()
            if credential is None or not verify_password(password, credential[1]):
                self._failures += 1
                if self._failures >= 5:
                    self._retry_at = self._clock() + 30
                    self._failures = 0
                if self._audit is not None:
                    self._audit.record("auth.login_rejected", actor_role="ANONYMOUS", origin="HTTP",
                                       after={"throttled": self._clock() < self._retry_at})
                raise AuthenticationError("Invalid password.")
            self._failures = 0
            token = secrets.token_urlsafe(32)
            grant = Grant(secrets.token_hex(16), credential[0], Role.ADMIN)
            record = _Record(grant, _digest(token), _digest(credential[1]))
            self._by_id[grant.id] = record
            self._by_digest[record.token_digest] = grant.id
            if self._audit is not None:
                self._audit.record("auth.login_succeeded", actor_id=grant.principal_id, actor_role="ADMIN",
                                   subject_id=grant.principal_id, origin="HTTP", after={"authenticated": True})
            return token, grant

    def resolve_token(self, token: str | None) -> Grant | None:
        if not token or len(token) > 256:
            return None
        with self._lock:
            grant_id = self._by_digest.get(_digest(token))
            return self.resolve_grant(grant_id) if grant_id else None

    def resolve_grant(self, grant_id: str) -> Grant | None:
        """Internal use only: checks current DB credential and principal status."""
        with self._lock:
            record = self._by_id.get(grant_id)
            if record is None:
                return None
            current = self._admin_credential()
            if current is None or current[0] != record.grant.principal_id or not hmac.compare_digest(
                record.credential_fingerprint, _digest(current[1])
            ):
                self.revoke(grant_id, reason="credential_changed")
                return None
            return record.grant

    def revoke(self, grant_id: str, *, reason="explicit"):
        with self._lock:
            record = self._by_id.pop(grant_id, None)
            if record is not None:
                self._by_digest.pop(record.token_digest, None)
                if self._audit is not None:
                    # Only known non-secret reason codes are logged.
                    reason = reason if reason in {"logout", "relogin", "credential_changed", "explicit"} else "explicit"
                    self._audit.record("auth.grant_revoked",
                                       actor_id=record.grant.principal_id if reason != "credential_changed" else None,
                                       actor_role="ADMIN" if reason != "credential_changed" else "SYSTEM",
                                       subject_id=record.grant.principal_id,
                                       origin="HTTP" if reason in {"logout", "relogin"} else "SYSTEM",
                                       before={"authenticated": True}, after={"authenticated": False, "reason": reason})
