import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from library.cli import main
from library.db import SCHEMA_VERSION, open_reader
from library.ingest import exclusive

SNAPSHOT = __import__("re").compile(r"library-\d{8}T\d{6}Z\.db")


@pytest.fixture
def dest(tmp_path: Path) -> Path:
    folder = tmp_path / "backups"
    folder.mkdir()
    return folder


@pytest.fixture
def imported(source, db, converter, run_ingest) -> Path:
    """A database with one imported book holding a searchable phrase."""
    converter.add_pdf(source / "a.pdf", ["zebra crossing over the road"])
    run_ingest()
    return db


def run_maintenance(db: Path, dest: Path, *options: str) -> int:
    return main(["maintenance", "--db", str(db), "--dest", str(dest), *options])


def snapshots(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if SNAPSHOT.fullmatch(p.name))


def counts(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return [
            conn.execute("SELECT count(*) FROM documents").fetchone(),
            conn.execute("SELECT count(*) FROM units").fetchone(),
            conn.execute("SELECT count(*) FROM chunks").fetchone(),
        ]
    finally:
        conn.close()


def digest(db: Path) -> bytes:
    return hashlib.sha256(db.read_bytes()).digest()


def test_healthy_database_proceeds(imported, dest):
    assert run_maintenance(imported, dest) == 0
    assert len(snapshots(dest)) == 1


def test_snapshot_matches_database(imported, dest):
    assert run_maintenance(imported, dest) == 0
    snapshot = snapshots(dest)[0]
    assert counts(snapshot) == counts(imported)
    # The snapshot is a working database: it passes the reader's own checks
    # and its full-text search finds the imported text.
    with open_reader(snapshot) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        hits = conn.execute(
            "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'zebra'"
        ).fetchone()[0]
    assert hits == 1


def test_corrupt_database_blocks_snapshot(imported, dest, capsys):
    with open(imported, "r+b") as damaged:
        damaged.write(b"not a sqlite header!!")  # overwrites the 16-byte magic
    before = digest(imported)
    assert run_maintenance(imported, dest) != 0
    assert str(imported) in capsys.readouterr().err
    assert snapshots(dest) == []
    assert digest(imported) == before


def test_foreign_key_violation_blocks_snapshot(imported, dest, capsys):
    conn = sqlite3.connect(imported, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO chunks (uid, document_id, position, seq, heading, text)"
        " VALUES ('orphan', 999, 1, 1, 'h', 't')"
    )
    conn.close()
    assert run_maintenance(imported, dest) != 0
    error = capsys.readouterr().err
    assert "chunks" in error and "documents" in error
    assert snapshots(dest) == []


def test_missing_database(db, dest, capsys):
    assert main(["maintenance", "--db", str(db), "--dest", str(dest)]) != 0
    assert "database not found" in capsys.readouterr().err
    # The refusal comes before any lock or writer: nothing is created.
    assert not db.exists()
    assert not Path(f"{db}.lock").exists()


def test_unwritable_destination(imported, dest, capsys):
    before = digest(imported)
    # A regular file is not a folder.
    blocker = dest.parent / "blocker"
    blocker.write_text("not a folder")
    assert run_maintenance(imported, blocker) != 0
    assert str(blocker) in capsys.readouterr().err
    # An existing folder without write permission.
    locked = dest.parent / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        if os.geteuid() == 0:  # root ignores the permission bits
            pytest.skip("root can write anywhere")
        assert run_maintenance(imported, locked) != 0
        assert "cannot write the snapshot" in capsys.readouterr().err
    finally:
        locked.chmod(0o700)
    assert snapshots(dest) == []
    assert digest(imported) == before


def test_destination_inside_source_rejected(imported, dest, monkeypatch, capsys):
    monkeypatch.setenv("LIBRARY_SOURCE", str(imported.parent.parent / "books"))
    inside = Path(os.environ["LIBRARY_SOURCE"]) / "backups"
    inside.mkdir(parents=True)
    assert run_maintenance(imported, inside) != 0
    assert "outside the source folder" in capsys.readouterr().err
    assert list(inside.iterdir()) == []


def test_destination_from_environment(imported, dest, monkeypatch, tmp_path):
    monkeypatch.setenv("LIBRARY_BACKUPS", str(dest))
    assert main(["maintenance", "--db", str(imported)]) == 0
    assert len(snapshots(dest)) == 1
    # --dest overrides the environment.
    other = tmp_path / "other"
    other.mkdir()
    assert main(["maintenance", "--db", str(imported), "--dest", str(other)]) == 0
    assert len(snapshots(other)) == 1
    assert len(snapshots(dest)) == 1


def test_retention_keeps_newest(imported, dest):
    for n in range(1, 10):
        (dest / f"library-202001{n:02d}T000000Z.db").write_bytes(b"old")
    (dest / "library-notes.db").write_bytes(b"keep me")
    assert run_maintenance(imported, dest) == 0
    names = sorted(p.name for p in dest.iterdir())
    # Nine old plus the run's snapshot: keeping the newest 7 deletes 3.
    assert "library-20200101T000000Z.db" not in names
    assert "library-20200102T000000Z.db" not in names
    assert "library-20200103T000000Z.db" not in names
    assert "library-20200104T000000Z.db" in names
    assert "library-notes.db" in names
    assert len(snapshots(dest)) == 7


def test_lock_busy_skips(imported, dest, capsys):
    before = digest(imported)
    with exclusive(imported):
        assert run_maintenance(imported, dest) == 0
    assert "an import is already running" in capsys.readouterr().out
    assert snapshots(dest) == []
    assert digest(imported) == before


def test_schedule_files():
    root = Path(__file__).parent.parent
    service = (root / "deploy" / "library-maintenance.service").read_text()
    timer = (root / "deploy" / "library-maintenance.timer").read_text()
    crontab = (root / "deploy" / "library-maintenance.crontab").read_text()
    readme = (root / "README.md").read_text()
    assert "Type=oneshot" in service and "maintenance" in service
    assert "OnCalendar=daily" in timer
    assert "maintenance" in crontab
    assert "## Maintain the database" in readme
    for word in ("LIBRARY_BACKUPS", "restore", "free space", "library-maintenance.timer"):
        assert word in readme