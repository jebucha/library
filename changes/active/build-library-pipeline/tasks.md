# Tasks: build-library-pipeline

## 1. Project setup

- [ ] 1.1 Update `pyproject.toml`: Python 3.13, base and `ingest` dependencies, CPU PyTorch index, `library` command, pytest markers `docling` and `container`; add `.python-version` and create `uv.lock`
- [ ] 1.2 Add `.gitignore` and `.containerignore`/`.dockerignore` covering `data/`, `.env`, `.venv/` and caches
- [ ] 1.3 Add `src/library/config.py` with paths, limits and environment variables

## 2. Database

- [ ] 2.1 Add `src/library/db.py`: schema, FTS5 triggers, version check, read-write and read-only connections
- [ ] 2.2 Add shared fixtures in `tests/conftest.py`: sample library folder, fake conversion worker, sample database

## 3. Import

Write each task's spec tests first.

- [ ] 3.1 Add `discover.py`: scan, skipped-file counts, hashing, duplicate paths, missing-source check
- [ ] 3.2 Add `chunk.py`: bounded passages, headings, stable IDs
- [ ] 3.3 Add `convert.py`: PDF batches by `page_range`, per-page Markdown, text-layer check, single-page OCR, EPUB sections
- [ ] 3.4 Add the worker process to `convert.py`: restart after 10 batches, 30-minute timeout, recovery when killed
- [ ] 3.5 Add `ingest.py`: importer lock, per-batch commits, skip and resume, single-page retry, failure states, safe replacement
- [ ] 3.6 Add prune and status to `ingest.py`, then `cli.py` with `ingest` (`--source`, `--db`, `--match`, `--limit`, `--retry-failed`, `--dry-run`), `status`, `prune` and `serve`
- [ ] 3.7 Add `tests/test_docling.py` with small generated PDF, scanned PDF and EPUB files, and run it

## 4. Server

Write each task's spec tests first. Use the FastMCP 4 documentation.

- [ ] 4.1 Add the four read-only tools to `server.py` with bounds, continuation details and clear errors
- [ ] 4.2 Add the token check, startup refusal, Host and Origin protection, and `/health`

## 5. Container

- [ ] 5.1 Add the multi-stage `Dockerfile` with server dependencies only and a non-root user
- [ ] 5.2 Add `docker-compose.yml` and `.env.example` with token, bind address, port and allowed hosts
- [ ] 5.3 Add `tests/test_container.py` and run it with the Podman setup on this machine

## 6. Documentation

- [ ] 6.1 Update `AGENTS.md`: replace the `mcp/sqlite-mcp-server` line with the read-only FastMCP server
- [ ] 6.2 Add `README.md`: setup, import, resume, prune, token creation, starting the server, connecting a LAN client, firewall note, limits

## 7. Verification

- [ ] 7.1 Run the full suite: `uv run --frozen pytest -m "not docling and not container"`
- [ ] 7.2 Run the `docling` and `container` tests
- [ ] 7.3 Import a small real sample into `./data/library.db`: a text PDF, a table-heavy PDF, a scanned PDF and the EPUB; check a known phrase against its page, then rerun to confirm the skip
- [ ] 7.4 Time the sample and report peak memory and an estimate for the full import
- [ ] 7.5 Query the running container through the machine's LAN address with and without the token
- [ ] 7.6 Give the user the full-import command and the steps to check from a second LAN device; both are run by the user
