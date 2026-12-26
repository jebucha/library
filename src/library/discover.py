"""Finds supported files in the source folder. Never writes to it."""

import hashlib
import os
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .config import FORMATS, LibraryError


UNREADABLE = (-1, -1)  # size and time that never match a stored file


class SourceError(LibraryError):
    """The source folder cannot be used."""


@dataclass(frozen=True)
class SourceFile:
    path: str  # relative to the source folder
    full_path: Path
    format: str
    size: int
    mtime_ns: int

    @property
    def title(self) -> str:
        return self.full_path.stem

    def unchanged(self) -> bool:
        return _size_and_mtime(self.full_path) == (self.size, self.mtime_ns)


@dataclass
class Scan:
    files: list[SourceFile] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)


def is_epub_folder(path: Path) -> bool:
    """Apple Books stores an EPUB as an unpacked folder."""
    if path.suffix.lower() != ".epub":
        return False
    try:
        return (path / "META-INF" / "container.xml").is_file()
    except PermissionError:  # an unreadable book, which the import records
        return True


def _folder_files(folder: Path) -> list[Path]:
    """Files of an EPUB folder in a fixed order, without symlinks."""

    def stop(error: OSError) -> None:
        raise error

    return sorted(
        path
        for parent, _, names in os.walk(folder, onerror=stop)
        for path in (Path(parent, name) for name in names)
        if path.is_file() and not path.is_symlink()
    )


def _size_and_mtime(path: Path) -> tuple[int, int]:
    """For an EPUB folder: the total size and the newest time of its files."""
    stats = [file.stat() for file in _folder_files(path)] if path.is_dir() else [path.stat()]
    return sum(s.st_size for s in stats), max(s.st_mtime_ns for s in stats)


def pack_epub_folder(folder: Path, target: Path) -> None:
    """Write an EPUB folder to `target` as a normal EPUB file."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as book:
        files = _folder_files(folder)
        # The format wants the mimetype first and uncompressed.
        for file in sorted(files, key=lambda f: f != folder / "mimetype"):
            kind = zipfile.ZIP_STORED if file == folder / "mimetype" else None
            book.write(file, file.relative_to(folder), kind)


def scan(source: Path) -> Scan:
    """List supported files. Raises when the source is missing, unreadable or
    has none, so a lost mount is never mistaken for an emptied library."""
    if not source.is_dir():
        raise SourceError(f"source folder not found: {source}")
    root = source.resolve()
    result = Scan()

    def stop(error: OSError) -> None:
        raise SourceError(f"cannot read {error.filename}: {error.strerror}")

    for folder, folders, names in os.walk(root, onerror=stop):
        books = [name for name in folders if is_epub_folder(Path(folder, name)) and not Path(folder, name).is_symlink()]
        folders[:] = sorted(set(folders) - set(books))
        for name in sorted([*names, *books]):
            full = Path(folder, name)
            kind = FORMATS.get(full.suffix.lower())
            if kind is None:
                result.skipped[full.suffix.lower() or "(no extension)"] += 1
                continue
            path = str(full.relative_to(root))
            try:
                path.encode()
            except UnicodeEncodeError:  # SQLite text cannot hold it
                result.skipped["(path is not UTF-8)"] += 1
                continue
            if full.is_symlink() and not full.resolve().is_relative_to(root):
                result.skipped["(link out of source)"] += 1
                continue
            if name not in books and not full.is_file():
                result.skipped["(not a regular file)"] += 1
                continue
            try:
                size, mtime_ns = _size_and_mtime(full)
            except OSError:  # the import fails to read it too, and records why
                size, mtime_ns = UNREADABLE
            result.files.append(SourceFile(path, full, kind, size, mtime_ns))
    if not result.files:
        raise SourceError(f"no PDF or EPUB files in {source}; is it mounted?")
    return result


def sha256(path: Path) -> str:
    if path.is_dir():
        digest = hashlib.sha256()
        for file in _folder_files(path):
            digest.update(f"{file.relative_to(path)}\0{sha256(file)}\n".encode("utf-8", "surrogateescape"))
        return digest.hexdigest()
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
