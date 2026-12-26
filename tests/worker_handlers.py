"""Handlers for worker process tests; the child process imports this file."""

import os
import time
from pathlib import Path

from library.ingest import Unit


class CrashOnce:
    """Dies on the first multi-page batch, then works."""

    def page_count(self, path: Path) -> int:
        return 3

    def pdf_pages(self, path: Path, first: int, last: int) -> list[Unit]:
        marker = path.with_suffix(".crashed")
        if not marker.exists():
            marker.touch()
            os._exit(1)
        return [Unit(n, str(n), f"page {n}") for n in range(first, last + 1)]


class Slow:
    def nap(self) -> None:
        time.sleep(60)

    def pid(self) -> int:
        return os.getpid()
