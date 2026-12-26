"""Paths, limits and environment variables."""

import os
from pathlib import Path


class LibraryError(Exception):
    """A problem to show to the user as one line, without a traceback."""


DEFAULT_SOURCE = Path("/mnt/backups/library")
DEFAULT_DB = Path("data/library.db")
DEFAULT_BACKUPS = Path("/mnt/backups/library-db-backups")

FORMATS = {".pdf": "pdf", ".epub": "epub"}

BATCH_PAGES = 20
WORKER_MAX_CALLS = 10
BATCH_TIMEOUT = 30 * 60
PAGE_TIMEOUT = 5 * 60
MIN_TEXT_CHARS = 50
PASSAGE_CHARS = 1500

MIN_TOKEN_CHARS = 32
MAX_RESULTS = 50
MAX_READ_UNITS = 10
MAX_READ_CHARS = 60_000
MAX_HEADINGS = 500
MAX_TEXT_INPUT = 500
MAX_OFFSET = 1_000_000


def source_path() -> Path:
    return Path(os.environ.get("LIBRARY_SOURCE") or DEFAULT_SOURCE)


def db_path() -> Path:
    return Path(os.environ.get("LIBRARY_DB") or DEFAULT_DB)


def backups_path() -> Path:
    return Path(os.environ.get("LIBRARY_BACKUPS") or DEFAULT_BACKUPS)
