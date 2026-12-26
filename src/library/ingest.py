"""Import loop, prune and status."""

import fcntl
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Protocol

from .chunk import passages
from .config import BATCH_PAGES, LibraryError
from .db import SERVED, open_reader, open_writer, transaction
from .discover import SourceFile, scan, sha256


class ConversionError(Exception):
    """A file or page could not be converted."""


class FileChangedError(Exception):
    """The file is no longer the version that was hashed."""


class BusyError(LibraryError):
    """Another import holds the lock."""


@dataclass(frozen=True)
class Unit:
    """A page of a PDF or a section of an EPUB."""

    position: int
    label: str
    markdown: str


class Converter(Protocol):
    """Every method raises ConversionError when it fails."""

    def page_count(self, path: Path) -> int: ...
    def pdf_pages(self, path: Path, first: int, last: int) -> list[Unit]: ...
    def epub_sections(self, path: Path) -> list[Unit]: ...


@dataclass
class Report:
    skipped: Counter[str]
    unchanged: int = 0
    duplicates: int = 0
    planned: list[str] = field(default_factory=list)
    results: Counter[str] = field(default_factory=Counter)
    failures: list[tuple[str, str]] = field(default_factory=list)


@contextmanager
def exclusive(db: Path) -> Iterator[None]:
    """Allow one writer at a time. The lock ends with the process."""
    db.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{db}.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BusyError(f"an import is already running on {db}") from None
        yield


def _clean(text: str) -> str:
    """Drop characters that SQLite text cannot hold."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def _current(conn: sqlite3.Connection, file: SourceFile) -> sqlite3.Row | None:
    """The newest document of an unchanged file."""
    return conn.execute(
        """SELECT d.* FROM document_paths p
           JOIN documents d ON d.id = coalesce(p.pending_document_id, p.document_id)
           WHERE p.path = ? AND p.size = ? AND p.mtime_ns = ?""",
        (file.path, file.size, file.mtime_ns),
    ).fetchone()


def _needs_work(document: sqlite3.Row | None, retry_failed: bool) -> bool:
    if document is None or document["status"] == "in_progress":
        return True
    return retry_failed and document["status"] in ("partial", "failed")


def _delete_orphans(conn: sqlite3.Connection) -> int:
    return conn.execute(
        """DELETE FROM documents WHERE id NOT IN (
               SELECT document_id FROM document_paths
               UNION SELECT pending_document_id FROM document_paths
               WHERE pending_document_id IS NOT NULL)"""
    ).rowcount


def _register(conn: sqlite3.Connection, file: SourceFile, digest: str) -> sqlite3.Row:
    """Link the path to the document with this content, creating it if new.
    A served older version stays linked until the new one can be served."""
    with transaction(conn):
        conn.execute(
            """INSERT INTO documents (sha256, title, format, status)
               VALUES (?, ?, ?, 'in_progress') ON CONFLICT (sha256) DO NOTHING""",
            (digest, file.title, file.format),
        )
        document = conn.execute("SELECT * FROM documents WHERE sha256 = ?", (digest,)).fetchone()
        old = conn.execute(
            f"""SELECT p.document_id, d.status IN {SERVED} AS served FROM document_paths p
                JOIN documents d ON d.id = p.document_id WHERE p.path = ?""",
            (file.path,),
        ).fetchone()
        ready = document["status"] in ("complete", "partial")
        keep_old = old and old["served"] and old["document_id"] != document["id"] and not ready
        conn.execute(
            """INSERT INTO document_paths (path, document_id, pending_document_id, size, mtime_ns)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (path) DO UPDATE SET document_id = excluded.document_id,
                   pending_document_id = excluded.pending_document_id,
                   size = excluded.size, mtime_ns = excluded.mtime_ns""",
            (
                file.path,
                old["document_id"] if keep_old else document["id"],
                document["id"] if keep_old else None,
                file.size,
                file.mtime_ns,
            ),
        )
        _delete_orphans(conn)
    return document


def _finish(conn: sqlite3.Connection, document_id: int, status: str, error: str | None) -> None:
    with transaction(conn):
        conn.execute(
            """UPDATE documents SET status = ?, error = ?,
               updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?""",
            (status, error, document_id),
        )
        if status != "failed":
            conn.execute(
                """UPDATE document_paths SET document_id = ?, pending_document_id = NULL
                   WHERE pending_document_id = ?""",
                (document_id, document_id),
            )
            _delete_orphans(conn)


def _store(
    conn: sqlite3.Connection, document: sqlite3.Row, units: list[Unit], error: str | None = None
) -> None:
    """Save units and their passages in one transaction."""
    with transaction(conn):
        for unit in units:
            key = (document["id"], unit.position)
            conn.execute("DELETE FROM chunks WHERE document_id = ? AND position = ?", key)
            markdown = _clean(unit.markdown)
            conn.execute(
                "INSERT OR REPLACE INTO units (document_id, position, label, markdown, error) VALUES (?, ?, ?, ?, ?)",
                (*key, _clean(unit.label), markdown, error),
            )
            before = conn.execute(
                """SELECT heading FROM chunks WHERE document_id = ? AND position < ?
                   ORDER BY position DESC, seq DESC LIMIT 1""",
                key,
            ).fetchone()
            conn.executemany(
                "INSERT INTO chunks (uid, document_id, position, seq, heading, text) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (f"{document['sha256'][:16]}:{unit.position}:{seq}", *key, seq, p.heading, p.text)
                    for seq, p in enumerate(passages(markdown, before["heading"] if before else ""), 1)
                ],
            )


def _require_unchanged(file: SourceFile) -> None:
    if not file.unchanged():
        raise FileChangedError("the file changed during the import; run ingest again")


def _batches(positions: list[int]) -> Iterator[tuple[int, int]]:
    """Group sorted positions into runs of at most BATCH_PAGES."""
    start = 0
    for index in range(1, len(positions) + 1):
        if (
            index == len(positions)
            or positions[index] != positions[index - 1] + 1
            or index - start == BATCH_PAGES
        ):
            yield positions[start], positions[index - 1]
            start = index


def _convert_pdf(
    conn: sqlite3.Connection,
    document: sqlite3.Row,
    file: SourceFile,
    converter: Converter,
    log: Callable[[str], None],
) -> None:
    path = file.full_path

    def convert(first: int, last: int) -> list[Unit]:
        units = converter.pdf_pages(path, first, last)
        _require_unchanged(file)  # never mix pages of two versions
        return units

    count = converter.page_count(path)
    if count < 1:
        raise ConversionError("the PDF has no pages")
    conn.execute("UPDATE documents SET unit_count = ? WHERE id = ?", (count, document["id"]))
    done = {
        row["position"]
        for row in conn.execute(
            "SELECT position FROM units WHERE document_id = ? AND error IS NULL", (document["id"],)
        )
    }
    for first, last in _batches([n for n in range(1, count + 1) if n not in done]):
        started = time.monotonic()
        try:
            _store(conn, document, convert(first, last))
        except ConversionError as error:
            log(f"  pages {first}-{last}: {error}; retrying one page at a time")
            for page in range(first, last + 1):
                try:
                    _store(conn, document, convert(page, page))
                except ConversionError as page_error:
                    log(f"  page {page}: {page_error}")
                    _store(conn, document, [Unit(page, str(page), "")], str(page_error))
        log(f"  pages {first}-{last} of {count} ({time.monotonic() - started:.0f} s)")


def _import_document(
    conn: sqlite3.Connection,
    document: sqlite3.Row,
    file: SourceFile,
    converter: Converter,
    log: Callable[[str], None],
) -> tuple[str, str | None]:
    """Convert one document and return its final status and error."""
    try:
        if file.format == "pdf":
            _convert_pdf(conn, document, file, converter, log)
        else:
            units = converter.epub_sections(file.full_path)
            _require_unchanged(file)
            if not units:
                raise ConversionError("the EPUB has no text")
            _store(conn, document, units)
            conn.execute(
                "UPDATE documents SET unit_count = ? WHERE id = ?", (len(units), document["id"])
            )
    except (ConversionError, FileChangedError) as error:
        if document["status"] == "partial":  # keep serving the good pages
            status, message = "partial", f"retry failed: {error}"
        else:
            with transaction(conn):
                conn.execute("DELETE FROM units WHERE document_id = ?", (document["id"],))
                conn.execute("DELETE FROM chunks WHERE document_id = ?", (document["id"],))
            status, message = "failed", str(error)
    else:
        total, bad = conn.execute(
            "SELECT count(*), count(error) FROM units WHERE document_id = ?", (document["id"],)
        ).fetchone()
        status = "failed" if bad == total else "partial" if bad else "complete"
        message = f"{bad} of {total} pages failed" if bad else None
    _finish(conn, document["id"], status, message)
    return status, message


def ingest(
    source: Path,
    db: Path,
    converter: Converter,
    *,
    match: str | None = None,
    limit: int | None = None,
    retry_failed: bool = False,
    dry_run: bool = False,
    log: Callable[[str], None] = lambda message: None,
) -> Report:
    found = scan(source)
    report = Report(found.skipped)
    files = [f for f in found.files if match is None or fnmatchcase(f.path, match)]

    if dry_run:
        with closing(open_reader(db) if db.exists() else sqlite3.connect(":memory:")) as conn:
            for file in files:
                if db.exists() and not _needs_work(_current(conn, file), retry_failed):
                    report.unchanged += 1
                else:
                    report.planned.append(file.path)
        report.planned = report.planned[:limit]
        return report

    with exclusive(db), closing(open_writer(db)) as conn:
        present = {file.path for file in found.files}
        for row in conn.execute("SELECT path FROM unreadable_files").fetchall():
            if row["path"] not in present:
                conn.execute("DELETE FROM unreadable_files WHERE path = ?", (row["path"],))
        for file in files:
            if not _needs_work(_current(conn, file), retry_failed):
                report.unchanged += 1
                continue
            if limit is not None and report.results.total() >= limit:
                break
            log(file.path)
            conn.execute("DELETE FROM unreadable_files WHERE path = ?", (file.path,))
            try:
                document = _register(conn, file, sha256(file.full_path))
                if not _needs_work(document, retry_failed):
                    report.duplicates += 1
                    log("  same content as an imported file")
                    continue
                status, error = _import_document(conn, document, file, converter, log)
            except OSError as problem:
                status, error = "failed", f"cannot read the file: {problem.strerror or problem}"
                conn.execute("INSERT INTO unreadable_files (path, error) VALUES (?, ?)", (file.path, error))
            log(f"  {status}{f': {error}' if error else ''}")
            report.results[status] += 1
            if error:
                report.failures.append((file.path, error))
    return report


def prune(source: Path, db: Path, *, yes: bool = False) -> list[str]:
    """List paths that are gone from the source, and forget them when `yes`."""
    present = {file.path for file in scan(source).files}

    def gone(conn: sqlite3.Connection) -> list[str]:
        paths = conn.execute("SELECT path FROM document_paths ORDER BY path")
        return [row["path"] for row in paths if row["path"] not in present]

    if not yes:
        with closing(open_reader(db)) as conn:
            return gone(conn)
    if not db.exists():
        raise FileNotFoundError(f"database not found: {db}")
    with exclusive(db), closing(open_writer(db)) as conn:
        paths = gone(conn)
        with transaction(conn):
            conn.executemany("DELETE FROM document_paths WHERE path = ?", [(p,) for p in paths])
            _delete_orphans(conn)
        return paths


def status_lines(db: Path) -> list[str]:
    with closing(open_reader(db)) as conn:
        counts = dict(conn.execute("SELECT status, count(*) FROM documents GROUP BY status"))
        lines = [f"{name}: {counts.get(name, 0)}" for name in ("complete", "partial", "failed", "in_progress")]
        documents = conn.execute(
            """SELECT d.id, d.status, d.error, min(p.path) AS path,
                      max(p.pending_document_id = d.id) AS replacing
               FROM documents d
               JOIN document_paths p ON d.id IN (p.document_id, p.pending_document_id)
               WHERE d.status IN ('partial', 'failed') GROUP BY d.id ORDER BY path"""
        ).fetchall()
        for row in documents:
            note = " (the previous version is still served)" if row["replacing"] else ""
            lines.append(f"{row['status']}: {row['path']}: {row['error']}{note}")
            for unit in conn.execute(
                "SELECT position, error FROM units WHERE document_id = ? AND error IS NOT NULL ORDER BY position",
                (row["id"],),
            ):
                lines.append(f"  page {unit['position']}: {unit['error']}")
        for row in conn.execute("SELECT path, error FROM unreadable_files ORDER BY path"):
            lines.append(f"unreadable: {row['path']}: {row['error']}")
        return lines
