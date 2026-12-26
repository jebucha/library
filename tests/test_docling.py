"""Slow tests with the real Docling models and small generated books."""

import zipfile

import pytest
from fpdf import FPDF

from library.convert import DoclingConverter, DoclingHandler
from library.ingest import ingest

pytestmark = pytest.mark.docling

FILLER = "This paragraph gives the page enough ordinary text to have a usable text layer. "


def text_page(pdf: FPDF, title: str, text: str) -> None:
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 14, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, 6, f"{text} {FILLER * 3}", new_x="LMARGIN", new_y="NEXT")


def run(source, db):
    with DoclingConverter() as converter:
        return ingest(source, db, converter)


def test_pdf_pages_and_table(source, db, query):
    pdf = FPDF()
    text_page(pdf, "First chapter", "The heron stands alone.")
    text_page(pdf, "Second chapter", "The table lists the ports.")
    pdf.ln(6)
    with pdf.table() as table:
        for row in (("Service", "Port", "Protocol"), ("ssh", "22", "tcp"), ("dns", "53", "udp"), ("https", "443", "tcp")):
            table.row(row)
    text_page(pdf, "Third chapter", "The otter swims at dusk.")
    pdf.output(source / "book.pdf")
    assert run(source, db).results == {"complete": 1}
    pages = dict(query("SELECT position, markdown FROM units"))
    assert set(pages) == {1, 2, 3}
    for number, phrase in ((1, "heron stands alone"), (3, "otter swims at dusk")):
        assert [n for n, text in pages.items() if phrase in text] == [number]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in pages[2].splitlines() if line.startswith("|")]
    assert ["Service", "Port", "Protocol"] in rows
    assert ["dns", "53", "udp"] in rows


def test_epub_sections(source, db, query):
    container = '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
    package = """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier><dc:title>Birds</dc:title><dc:language>en</dc:language></metadata>
<manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/><item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="a"/><itemref idref="b"/></spine></package>"""
    page = '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{0}</title></head><body><h1>{0}</h1><p>{1}</p></body></html>'
    with zipfile.ZipFile(source / "birds.epub", "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", container)
        book.writestr("book.opf", package)
        book.writestr("a.xhtml", page.format("Herons", "The heron stands alone."))
        book.writestr("b.xhtml", page.format("Otters", "The otter swims at dusk."))
    # The same book as an unpacked folder, the way Apple Books stores it.
    with zipfile.ZipFile(source / "birds.epub") as book:
        book.extractall(source / "folder.epub")
    assert run(source, db).results == {"complete": 2}
    texts = query("SELECT d.title, u.markdown FROM units u JOIN documents d ON d.id = u.document_id ORDER BY d.title, u.position")
    assert [t for title, t in texts if title == "birds"] == [t for title, t in texts if title == "folder"]
    found = {
        label: position
        for position, label, text in query("SELECT position, label, markdown FROM units")
        if "heron stands" in text or "otter swims" in text
    }
    assert list(found) == ["Herons", "Otters"]
    assert found["Herons"] < found["Otters"]


def test_ocr_only_scanned_page(tmp_path, source, monkeypatch):
    import pypdfium2

    scan = FPDF()
    scan.add_page()
    scan.set_font("Helvetica", size=28)
    scan.multi_cell(0, 16, "The lighthouse keeper wrote every evening in a small green notebook")
    scan.output(tmp_path / "scan.pdf")
    with pypdfium2.PdfDocument(tmp_path / "scan.pdf") as rendered:
        rendered[0].render(scale=2).to_pil().save(tmp_path / "scan.png")
    pdf = FPDF()
    text_page(pdf, "Typed page", "The heron stands alone.")
    pdf.add_page()
    pdf.image(tmp_path / "scan.png", x=0, y=0, w=210)
    pdf.output(source / "mixed.pdf")

    handler = DoclingHandler()
    ocr_pages = []
    original = handler._converter

    def spy(ocr):
        converter = original(ocr)
        if not ocr:
            return converter

        class Recorder:
            def convert(self, path, page_range):
                ocr_pages.append(page_range)
                return converter.convert(path, page_range=page_range)

        return Recorder()

    monkeypatch.setattr(handler, "_converter", spy)
    first, second = handler.pdf_pages(source / "mixed.pdf", 1, 2)
    assert ocr_pages == [(2, 2)]
    assert "heron stands alone" in first.markdown
    assert second.position == 2
    assert "lighthouse keeper" in second.markdown


def test_text_inside_pictures_is_kept():
    from docling_core.types.doc.base import BoundingBox, Size
    from docling_core.types.doc.document import DoclingDocument, ProvenanceItem
    from docling_core.types.doc.labels import DocItemLabel

    document = DoclingDocument(name="art")
    document.add_page(page_no=1, size=Size(width=100, height=100))
    where = ProvenanceItem(page_no=1, bbox=BoundingBox(l=0, t=0, r=9, b=9), charspan=(0, 0))
    picture = document.add_picture(prov=where)
    document.add_text(DocItemLabel.TEXT, "Words printed over artwork", parent=picture, prov=where)
    assert "Words printed over artwork" in DoclingHandler._markdown(document, 1)


def test_partial_result_is_a_failure(monkeypatch):
    from types import SimpleNamespace

    handler = DoclingHandler()
    result = SimpleNamespace(
        status=SimpleNamespace(value="partial_success"),
        errors=[SimpleNamespace(error_message="page 7 failed")],
        document=None,
    )
    monkeypatch.setattr(handler, "_converter", lambda ocr: SimpleNamespace(convert=lambda *a, **k: result))
    with pytest.raises(RuntimeError, match="partial_success: page 7 failed"):
        handler._convert("a.pdf", False)
