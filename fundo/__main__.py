"""Run from the repository root: python -m fundo {init-db,seed-demo,set-admin-password,serve}."""

import argparse
from getpass import getpass
from pathlib import Path
import sys

from fundo.database.store import DEFAULT_DB, Database, DatabaseError, initialize_database
from fundo.services.auth import AuthenticationError, set_admin_password
from fundo.services.audit import AuditService, audit_directory


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fun-Do classroom platform")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init-db", "upgrade-db", "seed-demo", "set-admin-password", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--db", type=Path, default=DEFAULT_DB)
        command.add_argument("--audit-dir", type=Path, help="Folder for JSON Lines audit files; default: sibling <db-name>-audit")
        if name == "set-admin-password":
            command.add_argument("--reset", action="store_true", help="Explicitly replace an existing password")
        if name == "serve":
            command.add_argument("--port", type=int, default=5006)
    args = parser.parse_args(argv)
    try:
        audit_dir = audit_directory(args.db, args.audit_dir)
        audit = AuditService(audit_dir)
        if args.command == "init-db":
            created = initialize_database(args.db)
            if created:
                audit.record("database.initialized", origin="CLI", after={"initialized": True})
            print(f"Fun-Do database {'created' if created else 'already initialized'}: {args.db}")
        elif args.command == "upgrade-db":
            from fundo.database.upgrade import upgrade_database
            from fundo.database.store import SCHEMA_VERSION
            backup = upgrade_database(args.db)
            if backup:
                audit.record("database.upgraded", origin="CLI", before={"schema": int(backup.name.rsplit(".v", 1)[1].split(".")[0])}, after={"schema": SCHEMA_VERSION})
                print(f"Fun-Do schema upgraded to {SCHEMA_VERSION}. Backup: {backup}")
            else:
                print(f"Fun-Do database already schema {SCHEMA_VERSION}.")
        elif args.command == "seed-demo":
            from fundo.database.demo import seed_demo
            db = Database(args.db)
            try:
                inserted = seed_demo(db)
            finally:
                db.close()
            if inserted:
                audit.record("demo.seeded", origin="CLI", after={"seeded": True})
            print("Synthetic demo classroom created." if inserted else "Demo already exists; unchanged.")
        elif args.command == "set-admin-password":
            db = Database(args.db)
            try:
                password = getpass("Admin password: ")
                if password != getpass("Confirm admin password: "):
                    raise AuthenticationError("Passwords do not match.")
                set_admin_password(db, password, reset=args.reset, audit=audit)
            finally:
                db.close()
            print("Teacher password configured." if not args.reset else "Teacher password replaced.")
        else:
            from fundo.app import serve
            if not 1 <= args.port <= 65535:
                parser.error("--port must be between 1 and 65535")
            serve(args.db, args.port, audit_dir=audit_dir)
        if audit.failure_count:
            print("Warning: the operation succeeded, but audit append failed.", file=sys.stderr)
    except (DatabaseError, AuthenticationError, ValueError, OSError) as exc:
        print(f"Fun-Do startup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
