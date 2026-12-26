"""Shared fixtures. Only the Docling worker is replaced; files, hashing and
SQLite are real."""

import json
import sqlite3
from pathlib import Path

import pytest

from library.ingest import ConversionError, Unit, ingest


class FakeConverter:
    """Reads page texts from JSON files that stand in for books."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.bad_pages: set[int] = set()
        self.interrupt_at: int | None = None

    def add_pdf(self, path: Path, pages: list[str]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(pages))
        return path

    def add_epub(self, path: Path, parts: list[tuple[str, str]]) -> Path:
        return self.add_pdf(path, parts)

    @staticmethod
    def _load(path: Path) -> list:
        try:
            return json.loads(path.read_text())
        except ValueError:
            raise ConversionError("not a readable document") from None

    def page_count(self, path: Path) -> int:
        return len(self._load(path))

    def pdf_pages(self, path: Path, first: int, last: int) -> list[Unit]:
        self.calls.append((path.name, first, last))
        if self.interrupt_at is not None and first >= self.interrupt_at:
            raise KeyboardInterrupt
        if self.bad_pages & set(range(first, last + 1)):
            raise ConversionError("page is damaged")
        pages = self._load(path)
        return [Unit(n, str(n), pages[n - 1]) for n in range(first, last + 1)]

    def epub_sections(self, path: Path) -> list[Unit]:
        self.calls.append((path.name,))
        return [Unit(n, title, text) for n, (title, text) in enumerate(self._load(path), 1)]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "books"
    folder.mkdir()
    return folder


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "library.db"


@pytest.fixture
def converter() -> FakeConverter:
    return FakeConverter()


@pytest.fixture
def run_ingest(source, db, converter):
    return lambda **options: ingest(source, db, converter, **options)


@pytest.fixture
def query(db):
    def run(sql: str, *args) -> list[tuple]:
        conn = sqlite3.connect(db)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    return run
