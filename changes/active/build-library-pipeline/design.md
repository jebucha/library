# Design: build-library-pipeline

## Context

New project: only `AGENTS.md` and an empty `pyproject.toml` exist. Import is slow and memory-heavy; serving is small. They share only the SQLite file. Findings are in `changes/explorations/library-pipeline.md`.

## Goals / Non-Goals

**Goals:**
- Survive interruption, bad files and low memory without losing finished work
- Give exact page references
- Keep the server unable to write, by construction

**Non-Goals:**
- Semantic search. Passages have stable IDs so embeddings can be added without converting again.
- Reproducing page layout or images

## Decisions

### 1. Python 3.13, with import and server dependencies separated
`requires-python = ">=3.13,<3.14"`, because Docling does not resolve on 3.15. `fastmcp` is a base dependency. `docling` and `pypdfium2` go in an `ingest` dependency group that is on by default. The container installs with `--no-default-groups`, so it carries no PyTorch. PyTorch comes from the explicit CPU index. `uv.lock` is committed.

### 2. Modules under `src/library/`

| Module | Role |
|---|---|
| `config.py` | paths, limits, environment variables |
| `db.py` | schema, read-write and read-only connections |
| `discover.py` | file scan, hashing, duplicates |
| `convert.py` | Docling worker process |
| `chunk.py` | splits page Markdown into passages |
| `ingest.py` | import loop, resume, prune |
| `server.py` | FastMCP tools, token check, health route |
| `cli.py` | `library ingest / status / prune / serve` |

### 3. Schema
- `documents`: `id`, `sha256` (unique), `title` (file stem), `format`, `unit_count`, `status` (`in_progress`, `complete`, `partial`, `failed`), `error`, timestamps
- `document_paths`: `path` (unique, relative to the source), `document_id`, `size`, `mtime_ns`. Duplicate files are extra paths on one document.
- `units`: `document_id`, `position`, `label`, `markdown`, `error`. A unit is a page in a PDF and a section in an EPUB.
- `batches`: `document_id`, `first`, `last`; marks finished page ranges
- `chunks`: integer `id`, `uid` (unique), `document_id`, `position`, `seq`, `heading`, `text`
- `chunks_fts`: FTS5 external-content table over `heading` and `text`, kept in step by triggers
- `PRAGMA user_version` holds the schema version; a mismatch is a clear error

`uid` is `<first 16 of sha256>:<position>:<seq>`, so the same file always gives the same IDs.

### 4. Conversion in 20-page batches in a child process
One spawned worker converts one batch at a time through Docling's `page_range`, and restarts every 10 batches to return memory. Each finished batch is one transaction, so a rerun continues after the last one. If a batch fails, times out (30 minutes) or its worker is killed, its pages are retried one at a time. A page that still fails gets a unit with an `error`, and the document ends as `partial`. A document with no usable page is `failed`.

An EPUB is converted in one piece and split into sections at level 1 and 2 headings.

### 5. OCR per page
`pypdfium2` reads each page's text layer first. Batches run with OCR off. Pages with fewer than 50 non-space characters are then converted alone with full-page OCR (RapidOCR), and the longer result is kept. This avoids OCR on whole batches because of one blank page. Tables use TableFormer's accurate mode.

### 6. Passages never cross a page
Page Markdown is split at headings and paragraphs into passages of up to 1,500 characters. Longer blocks split at line breaks. Each passage has one exact position and carries the nearest preceding heading, including across batches.

### 7. Replacement is safe
Files are skipped when path, size and `mtime_ns` match a finished document. Otherwise they are hashed. New content at a known path becomes a new document; the old one is removed only when the new one finishes and no other path uses it. The server shows only `complete` and `partial` documents.

### 8. Rollback journal instead of WAL
WAL needs a writable shared-memory file, which a read-only mount cannot provide. The importer uses `journal_mode=DELETE` with short transactions and a file lock that allows one importer. The server opens `file:...?mode=ro`, sets `query_only=ON` and uses a 5-second busy timeout. After an importer crash mid-write, the server may report the database as unavailable until the importer runs again and recovers the journal.

### 9. Four server tools

| Tool | Behavior |
|---|---|
| `search_library(query, match, document_id, limit, offset)` | `match` is `all`, `any` or `phrase`; ranked by BM25 with snippets; limit up to 50 |
| `list_documents(title_contains, limit, offset)` | ID, title, format, unit count, status |
| `get_document(document_id)` | metadata, paths, failed positions, headings (up to 500) |
| `read_units(document_id, start, end)` | page or section Markdown, up to 10 units and 60,000 characters |

Every result says whether more is available and how to continue. Query words are quoted before they reach FTS5, so punctuation is never read as query syntax. No tool accepts SQL or a file path.

### 10. Token, Host check and health
A small `TokenVerifier` subclass compares the bearer token with `hmac.compare_digest`; FastMCP's `StaticTokenVerifier` is documented as not for production. `serve` refuses to start when `LIBRARY_MCP_TOKEN` is missing or under 32 characters. Host and Origin protection is on, with allowed hosts from `LIBRARY_ALLOWED_HOSTS`. `/health` needs no token and returns only `ok` or `unavailable`.

### 11. Container
Multi-stage build on a fully qualified Python 3.13 slim image. It runs as a non-root user with a read-only root filesystem, all capabilities dropped and `no-new-privileges`. `./data` is mounted read-only. Compose requires the token and publishes `${LIBRARY_BIND:-0.0.0.0}:${LIBRARY_PORT:-8000}`.

## Risks / Trade-offs

- Low free memory on the import machine → one worker, small batches, worker restarts; README advises closing browsers
- Import speed is unknown → time a sample and report an estimate before the full run
- Token travels unencrypted on the LAN → documented; the server is read-only and not for internet exposure
- Book text can contain instructions aimed at AI clients → tool descriptions label it as quoted source material
- NFS mount missing → `ingest` and `prune` stop when the source is missing or has no supported files, so a lost mount cannot empty the database
- Passages do not cross pages → a phrase split by a page break is missed; accepted for exact references

## Migration Plan

None needed. Rollback is removing the new files and `./data`.

## Test Strategy

**Runner:** pytest
**Full-suite command:** `uv run --frozen pytest -m "not docling and not container"`
**Prerequisites:**
- `cmd: uv --version`
- `cmd: uv run --frozen python -c "import library, docling, fastmcp, pytest"`

Fast tests replace only the Docling worker and use real SQLite files, real scanning and FastMCP's HTTP app. Tests marked `docling` convert small generated PDF and EPUB files with the real models, which download on first use. Tests marked `container` build and start the image.
