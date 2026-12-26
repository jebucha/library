"""SQLite schema and connections."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import LibraryError

SCHEMA_VERSION = 2

# Documents in these states are visible to clients.
SERVED = "('complete', 'partial')"

SCHEMA = f"""
CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('pdf', 'epub')),
    unit_count INTEGER,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'complete', 'partial', 'failed')),
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- document_id is the served version; pending_document_id is a newer version
-- of the file that is unfinished or failed.
CREATE TABLE document_paths (
    path TEXT PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    pending_document_id INTEGER REFERENCES documents(id),
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL
);
CREATE INDEX document_paths_document ON document_paths(document_id);
CREATE INDEX document_paths_pending ON document_paths(pending_document_id);

-- Files that could not be read, so their content is unknown.
CREATE TABLE unreadable_files (
    path TEXT PRIMARY KEY,
    error TEXT NOT NULL
);

-- A unit is a page of a PDF or a section of an EPUB.
CREATE TABLE units (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    label TEXT,
    markdown TEXT NOT NULL,
    error TEXT,
    PRIMARY KEY (document_id, position)
) WITHOUT ROWID;

CREATE TABLE chunks (
    id INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    heading TEXT NOT NULL,
    text TEXT NOT NULL,
    UNIQUE (document_id, position, seq)
);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    heading, text, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER chunks_after_insert AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, heading, text) VALUES (new.id, new.heading, new.text);
END;
CREATE TRIGGER chunks_after_delete AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, heading, text)
    VALUES ('delete', old.id, old.heading, old.text);
END;
CREATE TRIGGER chunks_after_update AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, heading, text)
    VALUES ('delete', old.id, old.heading, old.text);
    INSERT INTO chunks_fts(rowid, heading, text) VALUES (new.id, new.heading, new.text);
END;

PRAGMA user_version = {SCHEMA_VERSION};
"""


class SchemaError(LibraryError):
    """The database was made by a different version of this tool."""


def _check_version(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION:
        raise SchemaError(
            f"the database has schema version {version}, but this tool needs {SCHEMA_VERSION}; "
            "move the old database away and import again"
        )


def open_writer(path: Path) -> sqlite3.Connection:
    """Open the database for importing, creating it when needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        # A read-only mount cannot provide the shared memory that WAL needs.
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA foreign_keys = ON")
        if conn.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0:
            conn.executescript(f"BEGIN IMMEDIATE;{SCHEMA}COMMIT;")
            path.chmod(0o644)  # the container user must be able to read it
        _check_version(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def open_reader(path: Path) -> sqlite3.Connection:
    """Open the database so that SQLite refuses every write."""
    conn = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        _check_version(conn)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
