"""Integrity checks and snapshot backup of the database.

Runs on the host under the same lock as ingest and prune, so it can never
compete with an import. The server container never runs this: it cannot
write.
"""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import LibraryError, source_path
from .db import open_writer
from .ingest import exclusive

# The exact names this tool writes: library-YYYYMMDDTHHMMSSZ.db. A looser
# pattern would delete unrelated files such as library-notes.db.
SNAPSHOT = re.compile(r"library-\d{8}T\d{6}Z\.db")


@dataclass
class MaintenanceReport:
    snapshot: Path
    removed: list[Path] = field(default_factory=list)


def _check(conn: sqlite3.Connection, db: Path) -> None:
    """Refuse to snapshot a database that is not sound."""
    problem = conn.execute("PRAGMA quick_check").fetchone()[0]
    if problem != "ok":
        raise LibraryError(f"{db}: the integrity check failed: {problem}")
    violation = conn.execute("PRAGMA foreign_key_check").fetchone()
    if violation:
        table, rowid, parent, index = violation
        raise LibraryError(
            f"{db}: foreign key violation in {table}: row {rowid} "
            f"references a missing {parent} row (constraint {index})"
        )


def _snapshots(dest: Path) -> list[Path]:
    """The tool's own snapshot files, oldest first (names sort by time)."""
    return sorted(p for p in dest.iterdir() if p.is_file() and SNAPSHOT.fullmatch(p.name))


def maintenance(db: Path, dest: Path, keep: int) -> MaintenanceReport:
    """Check the database, snapshot it into `dest`, and trim old snapshots.

    Raises LibraryError when the database is damaged or unsound or the
    destination is unusable, FileNotFoundError when the database is missing,
    and BusyError when an import holds the lock.
    """
    if not db.exists():
        raise FileNotFoundError(f"database not found: {db}")
    dest = dest.expanduser().resolve()
    source = source_path().expanduser().resolve()
    if dest.is_relative_to(source):
        raise LibraryError(f"the destination must be outside the source folder: {dest}")
    if not dest.is_dir():
        raise LibraryError(f"the destination folder does not exist: {dest}")

    with exclusive(db), closing(open_writer(db)) as conn:
        _check(conn, db)
        stamp = datetime.now(timezone.utc).strftime("library-%Y%m%dT%H%M%SZ.db")
        snapshot = dest / stamp
        try:
            # The bound parameter keeps the path out of the SQL text.
            conn.execute("VACUUM INTO ?", (str(snapshot),))
        except sqlite3.Error as error:
            raise LibraryError(f"cannot write the snapshot {snapshot}: {error}") from None
        removed = []
        current = _snapshots(dest)
        for old in current[: max(0, len(current) - keep)]:
            old.unlink()
            removed.append(old)
    return MaintenanceReport(snapshot=snapshot, removed=removed)