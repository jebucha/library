import os

import pytest

from library.cli import main
from library.discover import SourceError, scan, sha256


def test_only_supported_files(tmp_path, source, converter, run_ingest, query):
    converter.add_pdf(source / "deep" / "er" / "A.PDF", ["a"])
    converter.add_epub(source / "b.epub", [("One", "# One")])
    for name in ("page.html", "bundle.zip", "deep/notes.html"):
        (source / name).write_text("x")
    report = run_ingest()
    assert query("SELECT path FROM document_paths ORDER BY path") == [("b.epub",), ("deep/er/A.PDF",)]
    assert report.skipped == {".html": 2, ".zip": 1}


def test_epub_folder_is_one_book(source):
    book = source / "Apple.epub"
    (book / "META-INF").mkdir(parents=True)
    (book / "META-INF" / "container.xml").write_text("<container/>")
    (book / "mimetype").write_text("application/epub+zip")
    (book / "extra.pdf").write_bytes(b"part of the book")
    (source / "empty.epub").mkdir()
    (found,) = scan(source).files
    assert (found.path, found.format, found.title) == ("Apple.epub", "epub", "Apple")
    before = sha256(book)
    assert before == sha256(book)
    assert found.unchanged()
    (book / "chapter.xhtml").write_text("new")
    assert not found.unchanged()
    assert sha256(book) != before


def test_missing_or_empty_source(tmp_path, source, converter, run_ingest, db, capsys):
    converter.add_pdf(source / "a.pdf", ["a"])
    run_ingest()
    before = db.read_bytes()
    empty = tmp_path / "empty"
    empty.mkdir()
    for folder, message in ((tmp_path / "gone", "not found"), (empty, "is it mounted")):
        assert main(["ingest", "--source", str(folder), "--db", str(db)]) != 0
        assert message in capsys.readouterr().err
    assert db.read_bytes() == before


def test_symlink_outside_source(tmp_path, source):
    (tmp_path / "secret.pdf").write_bytes(b"x")
    (source / "real.pdf").write_bytes(b"y")
    (source / "out.pdf").symlink_to(tmp_path / "secret.pdf")
    (source / "in.pdf").symlink_to(source / "real.pdf")
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "c.pdf").write_bytes(b"z")
    (source / "linked").symlink_to(tmp_path / "folder")
    assert [f.path for f in scan(source).files] == ["in.pdf", "real.pdf"]


def test_undecodable_paths_are_skipped(source, converter, run_ingest, query):
    for name in (b"Caf\xe9/a.pdf", b"\xe9\xf0\x9f\x98\x80.pdf"):
        converter.add_pdf(source / os.fsdecode(name), ["lost"])
    converter.add_pdf(source / "zoo.pdf", ["kept"])
    report = run_ingest()
    assert report.skipped == {"(path is not UTF-8)": 2}
    assert query("SELECT path FROM document_paths") == [("zoo.pdf",)]


def test_unreadable_folder_stops_the_scan(source):
    (source / "a.pdf").write_bytes(b"x")
    locked = source / "locked"
    locked.mkdir(mode=0)
    try:
        with pytest.raises(SourceError):
            scan(source)
    finally:
        locked.chmod(0o755)
