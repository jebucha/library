"""Docling conversion in a child process that can be timed out and replaced."""

import multiprocessing
import os
import signal
import tempfile
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from .chunk import sections
from .config import BATCH_TIMEOUT, MIN_TEXT_CHARS, PAGE_TIMEOUT, WORKER_MAX_CALLS
from .discover import pack_epub_folder
from .ingest import ConversionError, Unit

START_TIMEOUT = 5 * 60


class DoclingHandler:
    """Runs inside the child process. Models load on first use."""

    def __init__(self) -> None:
        os.environ.setdefault("TQDM_DISABLE", "1")  # keep the import log readable
        self._converters: dict[bool, Any] = {}

    def _converter(self, ocr: bool) -> Any:
        if ocr not in self._converters:
            from docling.datamodel.accelerator_options import AcceleratorOptions
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                OcrMode,
                PdfPipelineOptions,
                RapidOcrOptions,
                TableFormerMode,
            )
            from docling.document_converter import DocumentConverter, PdfFormatOption

            options = PdfPipelineOptions(
                do_ocr=ocr,
                # RapidOCR's PyTorch models only load with unsafe unpickling.
                ocr_options=RapidOcrOptions(
                    backend="onnxruntime", lang=["en"], mode=OcrMode.FULL_PAGE
                ),
                accelerator_options=AcceleratorOptions(device="cpu"),
                layout_batch_size=1,
                table_batch_size=1,
                ocr_batch_size=1,
            )
            options.table_structure_options.mode = TableFormerMode.ACCURATE
            self._converters[ocr] = DocumentConverter(
                allowed_formats=[InputFormat.PDF, InputFormat.EPUB],
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
            )
        return self._converters[ocr]

    def _convert(self, path: Path, ocr: bool, **options: Any) -> Any:
        """Convert, treating a partial result as a failure: Docling reports
        pages that it could not process this way and leaves them empty."""
        result = self._converter(ocr).convert(path, **options)
        if result.status.value != "success":
            reasons = "; ".join(error.error_message for error in result.errors[:3])
            raise RuntimeError(f"Docling finished with {result.status.value}: {reasons}")
        return result.document

    @staticmethod
    def _markdown(document: Any, page: int | None = None) -> str:
        return document.export_to_markdown(
            page_no=page,
            image_placeholder="",
            escape_html=False,
            escape_underscores=False,
            compact_tables=True,
            traverse_pictures=True,  # or text on top of artwork is lost without an error
        ).strip()

    def page_count(self, path: Path) -> int:
        import pypdfium2

        with pypdfium2.PdfDocument(path) as pdf:
            return len(pdf)

    def pdf_pages(self, path: Path, first: int, last: int) -> list[Unit]:
        import pypdfium2

        labels, scanned = {}, []
        with pypdfium2.PdfDocument(path) as pdf:
            for number in range(first, last + 1):
                labels[number] = pdf.get_page_label(number - 1) or str(number)
                page = pdf[number - 1]
                text = page.get_textpage().get_text_bounded()
                if len("".join(text.split())) < MIN_TEXT_CHARS:
                    scanned.append(number)
        texts = {}
        if len(scanned) < len(labels):
            document = self._convert(path, False, page_range=(first, last))
            texts = {number: self._markdown(document, number) for number in labels}
        for number in scanned:
            document = self._convert(path, True, page_range=(number, number))
            texts[number] = max(self._markdown(document, number), texts.get(number, ""), key=len)
        return [Unit(number, labels[number], texts[number]) for number in labels]

    def epub_sections(self, path: Path) -> list[Unit]:
        if path.is_dir():
            with tempfile.TemporaryDirectory() as folder:
                packed = Path(folder, "book.epub")
                pack_epub_folder(path, packed)
                return self.epub_sections(packed)
        document = self._convert(path, False)
        parts = sections(self._markdown(document))
        return [Unit(n, title or f"Section {n}", text) for n, (title, text) in enumerate(parts, 1)]


def _serve_calls(connection: Connection, make_handler: Callable[[], Any]) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent handles Ctrl-C
    handler = make_handler()
    connection.send((True, None))
    while True:
        try:
            method, args = connection.recv()
        except EOFError:  # the parent is gone
            return
        try:
            reply = (True, getattr(handler, method)(*args))
        except Exception as error:
            text = " ".join(str(error).split())[:300]
            reply = (False, f"{type(error).__name__}: {text}" if text else type(error).__name__)
        connection.send(reply)


class Worker:
    """Calls a handler in a child process, restarting it after every
    `max_calls` calls to return memory, and after a crash or timeout."""

    def __init__(self, make_handler: Callable[[], Any], max_calls: int = WORKER_MAX_CALLS) -> None:
        self._make_handler = make_handler
        self._max_calls = max_calls
        self._process: Any = None
        self._connection: Connection | None = None
        self._calls = 0

    def _start(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._connection, child = context.Pipe()
        self._process = context.Process(
            target=_serve_calls, args=(child, self._make_handler), daemon=True
        )
        self._process.start()
        child.close()
        self._calls = 0
        self._receive(START_TIMEOUT)

    def _receive(self, timeout: float) -> Any:
        assert self._connection is not None
        try:
            if not self._connection.poll(timeout):
                raise ConversionError(f"no result after {timeout:.0f} seconds")
            ok, value = self._connection.recv()
        except (EOFError, ConnectionError):
            self._process.join(5)
            code = self._process.exitcode
            self.close()
            hint = "; it may have run out of memory" if code == -signal.SIGKILL else ""
            raise ConversionError(f"the conversion process died (exit code {code}{hint})") from None
        except BaseException:  # a timeout or Ctrl-C leaves the child busy
            self.close(busy=True)
            raise
        if not ok:
            raise ConversionError(value)
        return value

    def call(self, method: str, *args: Any, timeout: float) -> Any:
        if self._process is None or self._calls >= self._max_calls:
            self.close()
            self._start()
        self._calls += 1
        assert self._connection is not None
        try:
            self._connection.send((method, args))
        except (BrokenPipeError, ConnectionError):
            pass  # the child died while idle; _receive reports it
        return self._receive(timeout)

    def close(self, busy: bool = False) -> None:
        if self._process is not None:
            assert self._connection is not None
            self._connection.close()  # an idle child exits when it sees this
            if not busy:
                self._process.join(10)
            self._process.kill()
            self._process.join()
            self._process = self._connection = None


class DoclingConverter:
    """The Converter used for real imports."""

    def __init__(self) -> None:
        self._worker = Worker(DoclingHandler)

    def __enter__(self) -> "DoclingConverter":
        return self

    def __exit__(self, *_: object) -> None:
        self._worker.close()

    def page_count(self, path: Path) -> int:
        return self._worker.call("page_count", path, timeout=PAGE_TIMEOUT)

    def pdf_pages(self, path: Path, first: int, last: int) -> list[Unit]:
        timeout = PAGE_TIMEOUT if first == last else BATCH_TIMEOUT
        return self._worker.call("pdf_pages", path, first, last, timeout=timeout)

    def epub_sections(self, path: Path) -> list[Unit]:
        return self._worker.call("epub_sections", path, timeout=BATCH_TIMEOUT)
