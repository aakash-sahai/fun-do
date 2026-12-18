"""Explicit, backed-up Fun-Do schema 1/2 -> 3 upgrade. Not a legacy migration."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3

from sqlalchemy.dialects.sqlite import dialect
from sqlalchemy.schema import CreateIndex, CreateTable
from fundo.database.models import Base
from fundo.database.content_constraints import CONTENT_TABLES, CONTENT_TRIGGERS
from fundo.database.store import APPLICATION_ID, SCHEMA_VERSION, DatabaseError, verify_database

NEW_COLUMNS = {"first_name", "last_name", "external_id", "merged_into_id"}


def upgrade_database(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise DatabaseError("Database not found. Run init-db first.")
    try:
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise DatabaseError("Not a Fun-Do database. Legacy migration is unsupported.")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                conn.rollback()
                verify_database(path)
                return None
            if version not in (1, 2):
                raise DatabaseError("Only Fun-Do schema 1 or 2 can be upgraded to schema 3.")
            backup = path.with_name(path.name + f".v{version}.bak")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables & CONTENT_TABLES:
                raise DatabaseError("Partially upgraded schema; original unchanged.")
            for table in Base.metadata.sorted_tables:
                if table.name in CONTENT_TABLES:
                    continue
                expected = set(table.columns.keys()) - (NEW_COLUMNS if version == 1 and table.name == "student" else set())
                existing = {r[1] for r in conn.execute(f'PRAGMA table_info("{table.name}")')}
                if not expected <= existing or (version == 1 and table.name == "student" and NEW_COLUMNS & existing):
                    raise DatabaseError("Incomplete or partially upgraded schema; original unchanged.")
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise DatabaseError("Database has foreign key errors; original unchanged.")
            # Exclusive file creation protects any existing backup. The write
            # reservation freezes source data while a separate read connection copies it.
            fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(backup)) as dst:
                    src.backup(dst)
            if version == 1:
                for column in ("first_name", "last_name", "external_id"):
                    conn.execute(f"ALTER TABLE student ADD COLUMN {column} VARCHAR(200)")
                conn.execute("ALTER TABLE student ADD COLUMN merged_into_id VARCHAR(36) REFERENCES student(id) "
                             "CHECK(merged_into_id IS NULL OR (archived = 1 AND merged_into_id <> id))")
                conn.execute("CREATE UNIQUE INDEX uq_student_external_id ON student(external_id)")
            for table in Base.metadata.sorted_tables:
                if table.name in CONTENT_TABLES:
                    conn.execute(str(CreateTable(table).compile(dialect=dialect())))
                    for index in table.indexes:
                        conn.execute(str(CreateIndex(index).compile(dialect=dialect())))
            for ddl in CONTENT_TRIGGERS:
                conn.execute(ddl)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
        verify_database(path)
        return backup
    except (sqlite3.Error, OSError) as exc:
        raise DatabaseError(f"Upgrade failed. Inspect the database and backup before retrying: {exc}") from exc
