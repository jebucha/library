# Tasks: build-library-pipeline

## 1. Project setup

- [x] 1.1 Update `pyproject.toml`: Python 3.13, base dependencies, `ingest` group (with direct `torch` and `torchvision`), `dev` group (pytest, fpdf2), CPU PyTorch index, `library` command, pytest markers `docling` and `container`; add `.python-version` and create `uv.lock`
- [x] 1.2 Add `.gitignore` and `.containerignore`/`.dockerignore` covering `data/`, `.env`, `.venv/` and caches
- [x] 1.3 Add `src/library/config.py` with paths, limits and environment variables

## 2. Database

- [x] 2.1 Add `src/library/db.py`: schema, FTS5 triggers, version check, read-write and read-only connections
- [x] 2.2 Add shared fixtures in `tests/conftest.py`: sample library folder and sample database

## 3. Import

Write each task's spec tests first.

- [x] 3.1 Add `discover.py`: scan, skipped-file counts, hashing, duplicate paths, missing-source check, symlink rules
- [x] 3.2 Add `chunk.py`: bounded passages, headings, stable IDs
- [x] 3.3 Add `convert.py`: PDF batches by `page_range`, per-page Markdown, text-layer check, single-page OCR, EPUB sections
- [x] 3.4 Add the worker process to `convert.py`: restart after 10 batches, 30-minute timeout, recovery when killed; add a fake worker with the same interface to `tests/conftest.py`
- [x] 3.5 Add `ingest.py`: importer lock, per-batch commits, skip and resume
- [x] 3.6 Add single-page retry and failure states to `ingest.py`
- [x] 3.7 Add safe replacement of changed files to `ingest.py`
- [x] 3.8 Add prune and status to `ingest.py`, then `cli.py` with `ingest` (`--source`, `--db`, `--match`, `--limit`, `--retry-failed`, `--dry-run`), `status` and `prune`
- [x] 3.9 Add `tests/test_docling.py` with small generated PDF, scanned PDF and EPUB files, and run it

## 4. Server

Write each task's spec tests first. Use the FastMCP 4 documentation.

- [x] 4.1 Add the four read-only tools to `server.py` with bounds, input validation, continuation details and clear errors
- [x] 4.2 Add the token check, startup refusal, Host and Origin protection, `/health`, and the `serve` command in `cli.py`

## 5. Container

- [x] 5.1 Add the multi-stage `Dockerfile` with server dependencies only and a non-root user
- [x] 5.2 Add `docker-compose.yml` and `.env.example` with token, bind address, port and allowed hosts
- [x] 5.3 Add `tests/test_container.py` and run it with the Podman setup on this machine

## 6. Documentation

- [x] 6.1 Update `AGENTS.md`: replace the `mcp/sqlite-mcp-server` line with the read-only FastMCP server
- [x] 6.2 Add `README.md`: setup, import, resume, prune, token creation, starting the server, connecting a LAN client, firewall note, limits

## 7. Verification

- [x] 7.1 Run the full suite: `uv run --frozen pytest -m "not docling and not container"`
- [x] 7.2 Run the `docling` and `container` tests
- [x] 7.3 Import a small real sample into `./data/library.db`: a text PDF, a table-heavy PDF, a scanned PDF and the EPUB; check a known phrase against its page, then rerun to confirm the skip
- [x] 7.4 Time the sample and report peak memory and an estimate for the full import
- [x] 7.5 Query the running container through the machine's LAN address with and without the token
- [x] 7.6 Give the user the full-import command and the steps to check from a second LAN device; both are run by the user

## Validation fixes (round 1)

- [x] 8.1 VD-1: skip and count paths that are not UTF-8, including parent folders
- [x] 8.2 VD-2: treat a partial Docling result as a failure, so its pages are retried and recorded
- [x] 8.3 VD-3: keep the good pages of a served document when a retry fails
- [x] 8.4 VD-4: record unreadable files and show them in `status`
- [x] 8.5 VD-5: test the retry of a `failed` document
- [x] 8.6 VD-6: add version ranges to the new dependencies
- [x] 8.7 VD-14, VD-15: shared error class; `--limit` must be positive

## Validation fixes (round 2)

- [x] 9.1 VD-1: record an unreadable EPUB folder and continue with the other files
