"""Versioned SQLite bootstrap and short-lived transactional ORM sessions."""

from contextlib import contextmanager, closing
from pathlib import Path
import json
import os
import sqlite3

from sqlalchemy import create_engine, event, URL
from sqlalchemy.orm import sessionmaker

from fundo.database.models import Base

SCHEMA_VERSION = 3
APPLICATION_ID = 0x46554E44  # FUND
DEFAULT_DB = Path("data/fun-do.db")


class DatabaseError(RuntimeError):
    """An absent, unsupported, damaged or uninitialized database."""


def verify_database(path: Path | str) -> int:
    """Read-only identity and version check; never implicitly creates a database."""
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise DatabaseError(f"Fun-Do database not found: {path}. Run init-db first.")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            application_id = conn.execute("PRAGMA application_id").fetchone()[0]
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if application_id != APPLICATION_ID:
                raise DatabaseError(
                    "Not a Fun-Do database. No legacy migration is supported; "
                    "choose a new database path."
                )
            if version != SCHEMA_VERSION:
                raise DatabaseError(
                    f"Unsupported Fun-Do schema {version}; expected {SCHEMA_VERSION}. "
                    "For Fun-Do schema 1 or 2, stop the server and run upgrade-db; no automatic upgrades."
                )
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            for table in Base.metadata.sorted_tables:
                if table.name not in tables:
                    raise DatabaseError(f"Incomplete Fun-Do schema: missing {table.name}.")
                # Only fixed ORM-owned table names are used here.
                columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table.name}")')}
                if not set(table.columns.keys()) <= columns:
                    raise DatabaseError(f"Incomplete Fun-Do schema: missing columns in {table.name}.")
    except sqlite3.Error as exc:
        raise DatabaseError(f"Cannot read Fun-Do database: {exc}") from exc
    return version


def _engine(path: Path):
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(path)),
        json_serializer=lambda obj: json.dumps(obj, allow_nan=False, ensure_ascii=False),
    )

    @event.listens_for(engine, "connect")
    def settings(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()

    return engine


def initialize_database(path: Path | str = DEFAULT_DB) -> bool:
    """Create a new database, or verify an existing valid one without writes.

    Returns True if created. Existing unknown/empty/legacy files are not replaced.
    A failed fresh initialization remains unrecognized and is never silently retried.
    """
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        verify_database(path)
        return False
    os.close(fd)
    engine = _engine(path)
    try:
        with engine.begin() as conn:
            # Explicit BEGIN makes the SQLite DDL and schema markers atomic.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(conn)
            from fundo.database.content_constraints import CONTENT_TRIGGERS
            for ddl in CONTENT_TRIGGERS:
                conn.exec_driver_sql(ddl)
            conn.exec_driver_sql(f"PRAGMA application_id={APPLICATION_ID}")
            conn.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")
    except Exception as exc:
        raise DatabaseError(
            f"Fresh initialization failed at {path}; inspect the file and choose "
            "a fresh path rather than overwriting it."
        ) from exc
    finally:
        engine.dispose()
    verify_database(path)
    return True


class Database:
    """One engine per application; each operation has an independent session."""

    def __init__(self, path: Path | str = DEFAULT_DB):
        self.path = Path(path).expanduser().resolve()
        verify_database(self.path)
        self.engine = _engine(self.path)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def transaction(self):
        with self._sessions.begin() as session:
            yield session

    def close(self):
        self.engine.dispose()
