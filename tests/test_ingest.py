import hashlib
import os
import sqlite3

import pytest
from worker_handlers import CrashOnce, Slow

from library.cli import main
from library.convert import DoclingConverter, Worker
from library.discover import SourceError
from library.ingest import BusyError, ConversionError, exclusive, ingest, prune, status_lines


@pytest.fixture
def cli(source, db, converter, monkeypatch):
    """The real command line with the fake converter."""
    converter.__class__.__enter__ = lambda self: self
    converter.__class__.__exit__ = lambda self, *_: None
    monkeypatch.setattr("library.convert.DoclingConverter", lambda: converter)

    def run(command, *options):
        folder = [] if command == "status" else ["--source", str(source)]
        return main([command, "--db", str(db), *folder, *options])

    return run


def statuses(query):
    return dict(query("SELECT title, status FROM documents"))


def test_duplicate_files(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["same"])
    converter.add_pdf(source / "copy" / "b.pdf", ["same"])
    report = run_ingest()
    assert report.duplicates == 1
    assert len(converter.calls) == 1
    assert query("SELECT count(*) FROM documents") == [(1,)]
    assert query("SELECT path, document_id FROM document_paths ORDER BY path") == [("a.pdf", 1), ("copy/b.pdf", 1)]


def test_rerun_skips_unchanged(source, converter, run_ingest):
    converter.add_pdf(source / "a.pdf", ["one"])
    converter.add_epub(source / "b.epub", [("One", "# One")])
    run_ingest()
    converter.calls.clear()
    assert run_ingest().unchanged == 2
    assert converter.calls == []


def test_resume_after_interrupt(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", [f"page {n}" for n in range(1, 51)])
    converter.interrupt_at = 21
    with pytest.raises(KeyboardInterrupt):
        run_ingest()
    assert query("SELECT count(*) FROM units") == [(20,)]
    converter.interrupt_at = None
    converter.calls.clear()
    run_ingest()
    assert converter.calls == [("a.pdf", 21, 40), ("a.pdf", 41, 50)]
    assert query("SELECT position, markdown FROM units") == [(n, f"page {n}") for n in range(1, 51)]
    assert query("SELECT count(*) FROM chunks") == [(50,)]
    assert statuses(query) == {"a": "complete"}


def test_single_importer(source, converter, db, cli, run_ingest, capsys):
    gone = converter.add_pdf(source / "a.pdf", ["one"])
    converter.add_pdf(source / "b.pdf", ["two"])
    run_ingest()
    gone.unlink()
    before = db.read_bytes()
    with exclusive(db):
        for command in (["ingest"], ["prune", "--yes"]):
            assert cli(*command) != 0
            assert "already running" in capsys.readouterr().err
        with pytest.raises(BusyError):
            run_ingest()
    assert db.read_bytes() == before


def test_bad_page_is_partial(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["one", "two", "three"])
    converter.bad_pages = {2}
    run_ingest()
    assert query("SELECT position, markdown, error FROM units") == [
        (1, "one", None),
        (2, "", "page is damaged"),
        (3, "three", None),
    ]
    assert query("SELECT status, error FROM documents") == [("partial", "1 of 3 pages failed")]


def test_corrupt_file_continues(source, converter, cli, query, capsys):
    (source / "a.pdf").write_text("broken")
    converter.add_pdf(source / "b.pdf", ["fine"])
    assert cli("ingest") == 1
    assert "a.pdf: not a readable document" in capsys.readouterr().err
    assert statuses(query) == {"a": "failed", "b": "complete"}
    assert query("SELECT error FROM documents WHERE title = 'a'") == [("not a readable document",)]


def test_all_pages_failed_is_failed(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["one", "two"])
    converter.bad_pages = {1, 2}
    run_ingest()
    assert statuses(query) == {"a": "failed"}


def test_worker_death(source, db, query):
    (source / "a.pdf").write_text("x")
    converter = DoclingConverter()
    converter._worker = Worker(CrashOnce)
    messages = []
    with converter:
        ingest(source, db, converter, log=messages.append)
    assert any("process died (exit code 1" in message for message in messages)
    assert query("SELECT markdown FROM units") == [("page 1",), ("page 2",), ("page 3",)]
    assert statuses(query) == {"a": "complete"}


def test_worker_timeout_and_restart():
    worker = Worker(Slow, max_calls=2)
    try:
        with pytest.raises(ConversionError, match="no result after"):
            worker.call("nap", timeout=0.2)
        first, second, third = (worker.call("pid", timeout=30) for _ in range(3))
        assert first == second != third
    finally:
        worker.close()


def test_changed_file_replacement(source, converter, run_ingest, query):
    book = converter.add_pdf(source / "a.pdf", ["old text"])
    run_ingest()
    converter.add_pdf(book, [f"new {n}" for n in range(1, 31)])
    converter.interrupt_at = 21
    with pytest.raises(KeyboardInterrupt):
        run_ingest()
    served = """SELECT u.markdown FROM document_paths p JOIN documents d ON d.id = p.document_id
                JOIN units u ON u.document_id = d.id WHERE d.status = 'complete'"""
    assert query(served) == [("old text",)]
    converter.interrupt_at = None
    run_ingest()
    assert len(query(served)) == 30
    assert query("SELECT count(*) FROM documents") == [(1,)]
    assert query("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'old'") == [(0,)]


def test_failed_replacement_keeps_old(source, db, converter, run_ingest, query):
    book = converter.add_pdf(source / "a.pdf", ["old text"])
    run_ingest()
    book.write_text("broken now")
    run_ingest()
    assert query(
        "SELECT d.status, u.markdown FROM document_paths p JOIN documents d ON d.id = p.document_id JOIN units u ON u.document_id = d.id"
    ) == [("complete", "old text")]
    assert any("not a readable document (the previous version is still served)" in s for s in status_lines(db))
    assert run_ingest().unchanged == 1


def test_retry_failed(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["one", "two"])
    converter.bad_pages = {1, 2}
    run_ingest()
    assert statuses(query) == {"a": "failed"}
    converter.bad_pages = set()
    converter.calls.clear()
    assert run_ingest().unchanged == 1
    assert converter.calls == []
    run_ingest(retry_failed=True)
    assert converter.calls == [("a.pdf", 1, 2)]
    assert statuses(query) == {"a": "complete"}
    assert query("SELECT markdown, error FROM units") == [("one", None), ("two", None)]


def test_retry_partial_converts_only_bad_pages(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["one", "two"])
    converter.bad_pages = {2}
    run_ingest()
    converter.bad_pages = set()
    converter.calls.clear()
    run_ingest(retry_failed=True)
    assert converter.calls == [("a.pdf", 2, 2)]
    assert query("SELECT status, error FROM documents") == [("complete", None)]


@pytest.mark.parametrize("problem", ["changed", "unreadable"])
def test_failed_retry_keeps_good_pages(source, converter, run_ingest, query, monkeypatch, problem):
    book = converter.add_pdf(source / "a.pdf", ["one", "two"])
    converter.bad_pages = {2}
    run_ingest()
    converter.bad_pages = set()

    def fail(path):
        raise ConversionError("the conversion process died")

    if problem == "unreadable":
        monkeypatch.setattr(converter, "page_count", fail)
    else:
        original = converter.pdf_pages

        def touch(path, first, last):
            os.utime(book, (1, 1))
            return original(path, first, last)

        monkeypatch.setattr(converter, "pdf_pages", touch)
    report = run_ingest(retry_failed=True)
    assert report.failures
    assert statuses(query) == {"a": "partial"}
    assert query("SELECT markdown FROM units WHERE error IS NULL") == [("one",)]
    assert query("SELECT count(*) FROM chunks") == [(1,)]


def test_unreadable_file_is_in_status(source, db, converter, run_ingest):
    book = converter.add_pdf(source / "a.pdf", ["one"])
    converter.add_pdf(source / "b.pdf", ["two"])
    book.chmod(0)
    assert run_ingest().results == {"failed": 1, "complete": 1}
    assert "unreadable: a.pdf: cannot read the file: Permission denied" in status_lines(db)
    book.chmod(0o644)
    assert run_ingest().results == {"complete": 1}
    assert not any("unreadable" in line for line in status_lines(db))


@pytest.mark.parametrize("locked", ["OEBPS", "META-INF", "."])
def test_unreadable_epub_folder_continues(source, db, converter, run_ingest, locked):
    book = source / "Apple.epub"
    for name in ("META-INF/container.xml", "OEBPS/chapter.xhtml"):
        (book / name).parent.mkdir(parents=True)
        (book / name).write_text("x")
    converter.add_pdf(source / "b.pdf", ["two"])
    (book / locked).chmod(0)
    try:
        assert run_ingest().results == {"failed": 1, "complete": 1}
    finally:
        (book / locked).chmod(0o755)
    assert "unreadable: Apple.epub: cannot read the file: Permission denied" in status_lines(db)


def test_limit_must_be_positive(cli):
    with pytest.raises(SystemExit):
        cli("ingest", "--limit", "-1")


def test_prune_requires_yes(source, converter, cli, query, capsys):
    converter.add_pdf(source / "a.pdf", ["one"])
    gone = converter.add_pdf(source / "b.pdf", ["two"])
    cli("ingest")
    gone.unlink()
    cli("ingest")
    assert len(statuses(query)) == 2
    capsys.readouterr()
    assert cli("prune") == 0
    assert "b.pdf" in capsys.readouterr().out
    assert len(statuses(query)) == 2
    assert cli("prune", "--yes") == 0
    assert statuses(query) == {"a": "complete"}
    assert query("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'two'") == [(0,)]


def test_prune_refuses_missing_source(tmp_path, source, db, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["one"])
    run_ingest()
    empty = tmp_path / "empty"
    empty.mkdir()
    for folder in (tmp_path / "gone", empty):
        with pytest.raises(SourceError):
            prune(folder, db, yes=True)
        assert main(["prune", "--yes", "--source", str(folder), "--db", str(db)]) != 0
    assert len(statuses(query)) == 1


def test_status_report(source, converter, run_ingest, cli, capsys):
    converter.add_pdf(source / "good.pdf", ["one"])
    (source / "bad.pdf").write_text("broken")
    run_ingest()
    converter.add_pdf(source / "part.pdf", ["one", "two"])
    converter.bad_pages = {2}
    run_ingest()
    assert cli("status") == 0
    out = capsys.readouterr().out
    for line in (
        "complete: 1",
        "partial: 1",
        "failed: 1",
        "failed: bad.pdf: not a readable document",
        "partial: part.pdf: 1 of 2 pages failed",
        "  page 2: page is damaged",
    ):
        assert line in out.splitlines()


def test_source_unchanged(source, converter, run_ingest):
    converter.add_pdf(source / "deep" / "a.pdf", ["one"])
    (source / "bad.pdf").write_text("broken")

    def snapshot():
        return {
            str(path): (path.stat().st_size, path.stat().st_mtime_ns, path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest())
            for path in [source, *source.rglob("*")]
        }

    before = snapshot()
    run_ingest()
    assert snapshot() == before


def test_dry_run(source, db, converter, cli, capsys):
    converter.add_pdf(source / "a.pdf", ["one"])
    assert cli("ingest", "--dry-run") == 0
    assert "a.pdf" in capsys.readouterr().out
    assert not os.path.exists(db.parent)
    assert converter.calls == []


def test_match_and_limit(source, converter, run_ingest, query):
    for name in ("x/a.pdf", "x/b.pdf", "y/c.pdf"):
        converter.add_pdf(source / name, [name])
    run_ingest(match="x/*", limit=1)
    assert query("SELECT path FROM document_paths") == [("x/a.pdf",)]


def test_unencodable_text(source, converter, run_ingest, query):
    converter.add_pdf(source / "a.pdf", ["nul \x00 and \ud800 end"])
    run_ingest()
    assert query("SELECT markdown FROM units") == [("nul  and ? end",)]


def test_other_schema_version_is_a_clear_error(source, db, converter, run_ingest, cli, capsys):
    converter.add_pdf(source / "a.pdf", ["one"])
    run_ingest()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA user_version = 1")
    conn.close()
    for command in ("ingest", "status"):
        assert cli(command) != 0
        assert "move the old database away" in capsys.readouterr().err
