import sqlite3

from library.chunk import passages, sections
from library.ingest import ingest


def test_stable_bounded_passages(tmp_path, source, converter):
    long_page = "# Title\n\n" + "\n\n".join(f"Paragraph {n} " + "word " * 60 for n in range(30))
    converter.add_pdf(source / "a.pdf", [long_page, "second page"])
    rows = []
    for name in ("one.db", "two.db"):
        ingest(source, tmp_path / name, converter)
        conn = sqlite3.connect(tmp_path / name)
        rows.append(conn.execute("SELECT uid, position, heading, text FROM chunks ORDER BY uid").fetchall())
    assert rows[0] == rows[1]
    assert len(rows[0]) > 3
    assert all(len(text) <= 1500 for *_, text in rows[0])
    assert {position for _, position, *_ in rows[0]} == {1, 2}


def test_long_line():
    line = "".join(chr(97 + n % 26) for n in range(5000))
    result = passages(line)
    assert all(len(p.text) <= 1500 for p in result)
    assert "".join(p.text for p in result) == line


def test_headings_are_carried_and_ignored_in_code():
    result = passages("intro\n\n# One\n\ntext\n\n```sh\n# comment\n\nls\n```", heading="Before")
    assert [p.heading for p in result] == ["Before", "One"]
    assert "# comment\n\nls" in result[1].text


def test_sections_split_at_top_headings():
    text = "front\n\n# A\n\none\n\n### deep\n\ntwo\n\n## B\n\nthree"
    assert [title for title, _ in sections(text)] == ["", "A", "B"]
