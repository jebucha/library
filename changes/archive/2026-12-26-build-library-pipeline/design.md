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
`requires-python = ">=3.13,<3.14"`, because Docling does not resolve on 3.15. `fastmcp` is a base dependency. `docling` and `pypdfium2` go in an `ingest` dependency group that is on by default. The container installs with `--no-default-groups`, so it carries no PyTorch. `torch` and `torchvision` are listed directly in the `ingest` group, because `tool.uv.sources` only redirects direct dependencies to the explicit CPU index. RapidOCR arrives through `docling`; `onnxruntime` is added as its engine, because RapidOCR's PyTorch model files load only with `weights_only=False`, which would let a model file run code. A `dev` group holds pytest and the PDF generator `fpdf2`; both groups are on by default. `uv.lock` is committed.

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

`cli.py` imports each command's module only when that command runs, so `serve` works without Docling. In this plan "import" is the activity and `ingest` its command; a "passage" is a row in `chunks`; a "unit" is a page or section.

### 3. Schema
- `documents`: `id`, `sha256` (unique), `title` (file stem), `format`, `unit_count`, `status` (`in_progress`, `complete`, `partial`, `failed`), `error`, timestamps
- `document_paths`: `path` (unique, relative to the source), `document_id` (the served version), `pending_document_id` (a new version still being imported), `size`, `mtime_ns`. Duplicate files are extra paths on one document.
- `units`: `document_id`, `position`, `label`, `markdown`, `error`. A unit is a page in a PDF and a section in an EPUB.
- `unreadable_files`: `path`, `error`; files whose content could not be read, shown by `status`
- `chunks`: integer `id`, `uid` (unique), `document_id`, `position`, `seq`, `heading`, `text`
- `chunks_fts`: FTS5 external-content table over `heading` and `text`, kept in step by triggers
- `PRAGMA user_version` holds the schema version; a mismatch is a clear error
- `foreign_keys=ON` with `ON DELETE CASCADE` from `documents` to its units and chunks. Cascaded deletes fire the FTS triggers.

`uid` is `<first 16 of sha256>:<position>:<seq>`, so the same file always gives the same IDs.

### 4. Conversion in 20-page batches in a child process
One spawned worker converts one batch at a time through Docling's `page_range`, and restarts every 10 batches to return memory. Each finished batch stores its units in one transaction, so stored units show which pages are done and a rerun converts only the missing ones. If a batch fails, times out (30 minutes) or its worker is killed, its pages are retried one at a time with a 5-minute limit each. A page that still fails gets a unit with an `error`, and the document ends as `partial`. A document with no usable page is `failed`.

An EPUB is converted in one piece and split into sections at level 1 and 2 headings.

### 5. OCR per page
`pypdfium2` reads each page's text layer first. Batches run with OCR off. Pages with fewer than 50 non-space characters are then converted alone with full-page OCR (RapidOCR), and the longer result is kept. This avoids OCR on whole batches because of one blank page. Tables use TableFormer's accurate mode.

### 6. Passages never cross a page
Page Markdown is split at headings and paragraphs into passages of up to 1,500 characters. Longer blocks split at line breaks, then at spaces, then at exactly 1,500 characters. Each passage has one exact position and carries the nearest preceding heading, including across batches.

### 7. Replacement is safe
A document is finished when it is `complete`, `partial` or `failed`. Files are skipped when path, size and `mtime_ns` match a finished document; `--retry-failed` retries `partial` and `failed` ones. Otherwise files are hashed. New content at a known path becomes a pending document. When it ends `complete` or `partial`, the path moves to it and the old document is removed if no other path uses it. When it ends `failed`, the old version stays and keeps being served, and `status` reports the failure. A failed retry of a `partial` document keeps its good pages. File size and time are checked before each batch is stored, so pages of two versions never mix. The server shows only `complete` and `partial` documents.

### 8. Rollback journal instead of WAL
WAL needs a writable shared-memory file, which a read-only mount cannot provide. The importer uses `journal_mode=DELETE` with short transactions. `ingest` and `prune --yes` take the same file lock, so only one of them runs at a time. The server opens `file:...?mode=ro`, sets `query_only=ON` and uses a 5-second busy timeout. After an importer crash mid-write, the server may report the database as unavailable until the importer runs again and recovers the journal.

### 9. Four server tools

| Tool | Behavior |
|---|---|
| `search_library(query, match, document_id, limit, offset)` | `match` is `all`, `any` or `phrase`; ranked by BM25 with snippets; limit up to 50 |
| `list_documents(title_contains, limit, offset)` | ID, title, format, unit count, status |
| `get_document(document_id)` | metadata, paths, failed positions, headings (up to 500) |
| `read_units(document_id, start, end, offset)` | page or section Markdown, up to 10 units and 60,000 characters; `offset` is a character position in the first unit, so a longer unit is read in parts |

Every result says whether more is available and how to continue. Query words are quoted before they reach FTS5, so punctuation is never read as query syntax. No tool accepts SQL or a file path. All SQL uses bound parameters, `LIKE` wildcards in `title_contains` are escaped, and IDs, limits, offsets and ranges are range-checked integers. Text inputs are limited to 500 characters.

### 10. Token, Host check and health
A small `TokenVerifier` subclass compares the bearer token with `hmac.compare_digest`; FastMCP's `StaticTokenVerifier` is documented as not for production. `serve` refuses to start when `LIBRARY_MCP_TOKEN` is missing or under 32 characters. Host and Origin protection is on, with loopback names always allowed and other hosts taken from `LIBRARY_ALLOWED_HOSTS`. `/health` needs no token and returns only `ok` or `unavailable`.

### 11. Container
Multi-stage build on a fully qualified Python 3.13 slim image and the official uv image, both pinned by digest. The entrypoint runs the installed `library` script directly, not `uv run`. It runs as a non-root user with a read-only root filesystem, all capabilities dropped and `no-new-privileges`. `/tmp` is a small tmpfs and SQLite uses `temp_store=MEMORY`. `./data` is mounted read-only; the database is created world-readable (0644) so the container user can read it under rootless Podman. Compose requires the token and publishes `${LIBRARY_BIND:-0.0.0.0}:${LIBRARY_PORT:-8000}`.

### 12. Import options and scan rules
`--match` (glob on the relative path) and `--limit` select files, which makes sample runs possible. `--dry-run` lists the work and writes nothing. A folder named `*.epub` that holds `META-INF/container.xml` is one book, because Apple Books stores EPUBs unpacked and the library's only EPUB is stored that way; it is packed into a temporary file outside the source for conversion. Symlinked folders are not followed, and a symlinked file is skipped when it resolves outside the source.

## Risks / Trade-offs

- Low free memory on the import machine → one worker, small batches, worker restarts; README advises closing browsers
- Import speed is unknown → time a sample and report an estimate before the full run
- Token travels unencrypted on the LAN → documented; the server is read-only and not for internet exposure
- Book text can contain instructions aimed at AI clients → tool descriptions label it as quoted source material
- Only Podman is available on this machine → the compose file uses standard options only; Docker is not tested here and the README says so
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
