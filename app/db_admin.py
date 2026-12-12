"""Verify, back up, or restore a synthetic gateway database to a new file."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import mkstemp
from time import monotonic

from app.migrations import SCHEMA_VERSION

CORE_TABLES = {"wallets", "logins", "frozen_sessions", "profiles", "events", "notifications"}
VERSION_1_TABLES = {"authentication_failures", "session_revocations", "security_activity",
                    "payment_context", "investigations", "notification_outbox"}


def open_snapshot(path):
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=2)


def check_database(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if not 0 <= version <= SCHEMA_VERSION:
        raise RuntimeError("Unsupported gateway database version")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
    expected = CORE_TABLES | VERSION_1_TABLES if version >= 1 else CORE_TABLES
    if not expected <= tables:
        raise RuntimeError("The file is missing gateway tables")
    if version >= 2:
        columns = {row[1] for row in db.execute("PRAGMA table_info(payment_context)")}
        if not {"recipient_id", "recipient_country"} <= columns:
            raise RuntimeError("The payment context schema does not match the database version")
    if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]:
        raise RuntimeError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("SQLite foreign key check failed")
    return version


def copy_database(source, destination):
    destination = Path(destination).absolute()
    if os.path.lexists(destination):
        raise RuntimeError("Destination already exists")
    with closing(open_snapshot(source)) as original:
        fd, temporary = mkstemp(prefix=".gateway-snapshot-", dir=destination.parent)
        os.close(fd)
        staging = Path(temporary)
        try:
            deadline = monotonic() + 30

            def check_deadline(*_):
                if monotonic() >= deadline:
                    raise TimeoutError("SQLite snapshot timed out")

            with closing(sqlite3.connect(staging, timeout=2)) as snapshot:
                original.backup(snapshot, pages=128, progress=check_deadline, sleep=.05)
                snapshot.execute("PRAGMA journal_mode = DELETE")
                version = check_database(snapshot)
            # Same-directory publication is atomic and never overwrites a destination.
            os.link(staging, destination)
            return version
        finally:
            staging.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("check", "backup", "restore"):
        action = actions.add_parser(name)
        action.add_argument("source", type=Path)
        if name != "check":
            action.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "check":
            with closing(open_snapshot(args.source)) as db, db:
                db.execute("BEGIN")
                version = check_database(db)
        else:
            version = copy_database(args.source, args.destination)
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Gateway database operation failed ({type(error).__name__})\n")
    print(f"SQLite integrity and foreign keys verified (schema {version})")


if __name__ == "__main__":
    main()
