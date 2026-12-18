"""Run from the repository root: python -m fundo {init-db,seed-demo,serve}."""

import argparse
from pathlib import Path
import sys

from fundo.database.store import DEFAULT_DB, Database, DatabaseError, initialize_database


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fun-Do classroom platform")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init-db", "seed-demo", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--db", type=Path, default=DEFAULT_DB)
        if name == "serve":
            command.add_argument("--port", type=int, default=5006)
    args = parser.parse_args(argv)
    try:
        if args.command == "init-db":
            created = initialize_database(args.db)
            print(f"Fun-Do database {'created' if created else 'already initialized'}: {args.db}")
        elif args.command == "seed-demo":
            from fundo.database.demo import seed_demo
            db = Database(args.db)
            try:
                inserted = seed_demo(db)
            finally:
                db.close()
            print("Synthetic demo classroom created." if inserted else "Demo already exists; unchanged.")
        else:
            from fundo.app import serve
            if not 1 <= args.port <= 65535:
                parser.error("--port must be between 1 and 65535")
            serve(args.db, args.port)
    except (DatabaseError, OSError) as exc:
        print(f"Fun-Do startup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
