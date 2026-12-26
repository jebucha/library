# Proposal: build-library-pipeline

## Intent

**Outcome:** One command turns the books in `/mnt/backups/library` into a searchable SQLite database, and AI clients on the LAN can search and read them with book and page references.

**In scope:**
- A uv-managed import command that reads the library without changing it and writes `./data/library.db`
- Documents, pages or sections, and searchable passages with stable IDs
- A read-only FastMCP server over HTTP with search, list and read tools
- `Dockerfile` and `docker-compose.yml` for the server, working with Podman and Docker
- Tests, README, the `AGENTS.md` update, and Python changed from 3.15 to 3.13

**Out of scope:** semantic search, HTML/Markdown/notebooks/code, opening archives, saving images, a web interface, access from outside the LAN.

**Success:**
- All 87 unique PDFs and the EPUB are imported, or listed with a failure reason
- Re-running skips unchanged files, and an interrupted run resumes
- A known phrase returns the right book and page
- Another LAN device can search with the token and is refused without it
- No server tool can change the database

**Decisions:**
- Custom FastMCP server instead of `mcp/sqlite-mcp-server`
- PDFs plus EPUB
- Keyword search with SQLite FTS5

**Assumptions:**
- Import runs on the host; only the server runs in a container
- One bad file is logged and does not stop the import
- Tables are kept as Markdown; OCR runs only on pages without text
- Files deleted from the library stay in the database until a separate prune command runs
- Port 8000, one shared token in a git-ignored `.env`, plain HTTP on the LAN
- The full import is long, possibly overnight; a small sample is timed before the user starts it

## Why

The library is 14,822 pages of PDFs that AI clients cannot search. The MCP image first named for the job does not start and has no network transport.

## What Changes

- New Python package `library` with `ingest`, `status`, `prune` and `serve` commands
- New SQLite schema with an FTS5 index
- New read-only MCP server and its container files
- `pyproject.toml` moves to Python 3.13; `AGENTS.md` names the FastMCP server

## Capabilities

### New Capabilities

- `document-ingestion`: finds, converts and stores library documents, with resume and failure reporting
- `library-server`: serves read-only search and reading tools to authenticated LAN clients

## Impact

- Affected code: all new under `src/library/` and `tests/`; `pyproject.toml` and `AGENTS.md` are edited
- Affected living specs: none (both capabilities are new)
