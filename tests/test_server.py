import asyncio
import os
import sqlite3
import subprocess
import sys

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from library.db import open_reader
from library.server import create_app, create_server

TOKEN = "x" * 40
PING = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


@pytest.fixture
def library(source, converter, run_ingest, query):
    """Three books; returns IDs by title."""
    converter.add_pdf(source / "Birds.pdf", ["# Herons\n\nThe heron stands alone at dawn."] + [f"page {n} filler" for n in range(2, 31)])
    converter.add_pdf(source / "100% Foxes_x.pdf", ["A red fox ran.", "The fox was red.", "Only red here."])
    converter.add_epub(source / "Long.epub", [("Big", "".join(f"{n:09d} " for n in range(15_000)).strip()), ("End", "# End\n\ndone")])
    run_ingest()
    return {title: number for number, title in query("SELECT id, title FROM documents")}


@pytest.fixture
def call(db):
    def run(tool, **arguments):
        async def go():
            async with Client(create_server(db, TOKEN)) as client:
                return (await client.call_tool(tool, arguments)).data

        return asyncio.run(go())

    return run


def request(app, method, path, **options):
    async def go():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client:
                return await client.request(method, path, **options)

    return asyncio.run(go())


def mcp_headers(token=None, **extra):
    headers = {"Accept": "application/json, text/event-stream", **extra}
    return headers | ({"Authorization": f"Bearer {token}"} if token else {})


def test_search_known_phrase(library, call):
    first = call("search_library", query="heron stands alone", match="phrase")["results"][0]
    assert (first["document_id"], first["title"], first["position"], first["heading"]) == (library["Birds"], "Birds", 1, "Herons")
    assert "**" in first["snippet"]


def test_search_special_characters(library, call):
    for text in ('"heron', "heron*", "-heron", "text:heron", "heron)", "^heron", "'heron'", "{heron}: +"):
        for match in ("all", "any", "phrase"):
            result = call("search_library", query=text, match=match)
            assert text == "text:heron" or result["results"][0]["title"] == "Birds"
    for text in ("NEAR(heron dawn)", "heron AND NOT", "OR"):
        call("search_library", query=text)
    assert call("search_library", query="heron NOT dawn")["results"] == []


def test_search_empty_cases(library, call):
    assert call("search_library", query="zeppelin") == {"results": [], "has_more": False, "next_offset": None}
    for text in ("", "  ", "?!", "_"):
        with pytest.raises(ToolError, match="at least one word"):
            call("search_library", query=text)


def test_match_modes(library, call):
    def positions(match):
        found = call("search_library", query="red fox", match=match, document_id=library["100% Foxes_x"])
        return sorted(row["position"] for row in found["results"])

    assert positions("phrase") == [1]
    assert positions("all") == [1, 2]
    assert positions("any") == [1, 2, 3]


def test_paging(library, call):
    first = call("search_library", query="filler", limit=20)
    rest = call("search_library", query="filler", limit=20, offset=first["next_offset"])
    assert (first["has_more"], rest["has_more"]) == (True, False)
    pages = {row["position"] for part in (first, rest) for row in part["results"]}
    assert pages == set(range(2, 31))


def test_input_validation(library, call):
    birds = library["Birds"]
    for tool, arguments, message in (
        ("search_library", {"query": "red", "limit": -1}, "greater than or equal to 1"),
        ("search_library", {"query": "red", "limit": 51}, "less than or equal to 50"),
        ("search_library", {"query": "x" * 501}, "500"),
        ("list_documents", {"offset": -1}, "greater than or equal to 0"),
        ("get_document", {"document_id": 2**70}, "less than or equal to"),
        ("read_units", {"document_id": birds, "start": 5, "end": 2}, "end must not be before start"),
    ):
        with pytest.raises(ToolError, match=message):
            call(tool, **arguments)
    for text in ("%", "_"):
        found = call("list_documents", title_contains=text)["results"]
        assert [row["title"] for row in found] == ["100% Foxes_x"]
    assert len(call("list_documents")["results"]) == 3


def test_read_is_bounded(library, call):
    result = call("read_units", document_id=library["Birds"], start=3, end=27)
    assert [unit["position"] for unit in result["units"]] == list(range(3, 13))
    assert result["next"] == {"start": 13, "end": 27, "offset": 0}
    single = call("read_units", document_id=library["Birds"], start=30)
    assert (single["units"][0]["text"], single["next"]) == ("page 30 filler", None)


def test_read_long_unit(library, call, query):
    text, position, parts = "", {"start": 1, "end": 2}, 0
    while position:
        result = call("read_units", document_id=library["Long"], **position)
        assert sum(len(unit["text"]) for unit in result["units"]) <= 60_000
        text += "".join(unit["text"] for unit in result["units"])
        position, parts = result["next"], parts + 1
        assert parts < 10
    stored = query("SELECT markdown FROM units WHERE document_id = ? ORDER BY position", library["Long"])
    assert len(stored[0][0]) > 149_000
    assert text == "".join(row[0] for row in stored)


def test_read_unknown(library, call):
    with pytest.raises(ToolError, match="no document 999"):
        call("read_units", document_id=999, start=1)
    with pytest.raises(ToolError, match="no document 999"):
        call("get_document", document_id=999)
    with pytest.raises(ToolError, match="positions 1 to 30"):
        call("read_units", document_id=library["Birds"], start=31)


def test_get_document(library, call):
    result = call("get_document", document_id=library["Birds"])
    assert (result["unit_count"], result["paths"]) == (30, ["Birds.pdf"])
    assert result["headings"] == [{"position": 1, "heading": "Herons"}]


def test_unfinished_hidden(library, call, db):
    conn = sqlite3.connect(db)
    conn.execute("UPDATE documents SET status = 'in_progress' WHERE title = 'Birds'")
    conn.execute("UPDATE documents SET status = 'failed' WHERE title = 'Long'")
    conn.commit()
    conn.close()
    assert [row["title"] for row in call("list_documents")["results"]] == ["100% Foxes_x"]
    for word in ("heron", "done"):
        assert call("search_library", query=word)["results"] == []
    for title in ("Birds", "Long"):
        for tool, extra in (("read_units", {"start": 1}), ("get_document", {})):
            with pytest.raises(ToolError, match="no document"):
                call(tool, document_id=library[title], **extra)


def test_read_only(library, db):
    conn = open_reader(db)
    for statement in ("DELETE FROM documents", "CREATE TABLE x (y)", "INSERT INTO chunks_fts(chunks_fts) VALUES ('optimize')"):
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute(statement)
    conn.execute("PRAGMA query_only = OFF")  # the file mode alone must also hold
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("DELETE FROM documents")
    conn.close()

    async def tools():
        async with Client(create_server(db, TOKEN)) as client:
            return await client.list_tools()

    found = asyncio.run(tools())
    assert {tool.name for tool in found} == {"search_library", "list_documents", "get_document", "read_units"}
    assert not {"sql", "path", "file"} & {name for tool in found for name in tool.input_schema["properties"]}


def test_token_required(library, db):
    app = create_app(db, TOKEN, [])
    codes = [request(app, "POST", "/mcp", json=PING, headers=mcp_headers(token)).status_code for token in (None, "wrong", TOKEN[:-1])]
    assert codes == [401, 401, 401]
    allowed = request(app, "POST", "/mcp", json=PING, headers=mcp_headers(TOKEN))
    assert allowed.status_code == 200
    assert "search_library" in allowed.text


def test_refuses_weak_token(db):
    for token in (None, "short-secret"):
        env = {k: v for k, v in os.environ.items() if k != "LIBRARY_MCP_TOKEN"} | ({"LIBRARY_MCP_TOKEN": token} if token else {})
        result = subprocess.run(
            [sys.executable, "-c", "import sys; from library.cli import main; sys.exit(main(['serve']))"],
            env=env, capture_output=True, text=True, timeout=60,
        )
        assert result.returncode != 0
        assert "LIBRARY_MCP_TOKEN" in result.stderr
        assert "short-secret" not in result.stdout + result.stderr


def test_host_check(library, db):
    app = create_app(db, TOKEN, ["192.168.1.161"])

    def code(host, **extra):
        return request(app, "POST", "/mcp", json=PING, headers=mcp_headers(TOKEN, Host=host, **extra)).status_code

    assert code("192.168.1.161:8000") == 200
    assert code("localhost:8000") == 200
    assert code("evil.example") == 421
    assert code("localhost:8000", Origin="http://evil.example") == 403


def test_health(source, converter, db, run_ingest):
    app = create_app(db, TOKEN, [])
    before = request(app, "GET", "/health")
    assert (before.status_code, before.text) == (503, "unavailable")
    converter.add_pdf(source / "a.pdf", ["one"])
    run_ingest()
    after = request(app, "GET", "/health")
    assert (after.status_code, after.text) == (200, "ok")


def test_serve_needs_no_docling():
    code = "import sys; sys.modules['docling'] = sys.modules['torch'] = None; import library.cli, library.server"
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
