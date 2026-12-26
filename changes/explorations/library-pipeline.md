# Exploration: library-pipeline

Investigated 2026-12-26. Led to the change `build-library-pipeline`.

## MCP image: `mcp/sqlite-mcp-server` rejected

Inspected `latest`, digest `sha256:aae91c783ef95ba52ff0a5a73080b210110aa609ca665065bad5619cb91002d7`, last updated 2025-10-30.

- Does not start under rootless Podman 5.7.0: `/app/.venv/bin/python` links to `/root/.local/share/uv/python/...`. Permission denied as the default user, "no such file" as root.
- Stdio only: the sole option is `--db-path`; there is no HTTP listener.
- Has write, restore and vacuum tools; no read-only option or authentication found.
- Source repo `neverinfamous/sqlite-mcp-server` returns 404.

Alternatives: repairing and bridging the image (rejected: abandoned), `writenotenow/db-mcp` (not chosen: 170+ general tools, no read-only mode on its Docker Hub page; not tested), custom FastMCP server (chosen).

## Library

- 1.3 GB on an NFS mount: 88 PDFs, 14,822 pages, one exact duplicate pair (AWS SysOps exam guide), 1 EPUB.
- Four PDFs (70 pages) had almost no text in a sample of middle pages: Magnet ACQUIRE, Policy as Code, Basics of Burping, Obtaining kaggle.json.
- About 500 HTML files, 155 notebooks and 358 Python files, much of it from book code repos. Left out.

## Machine and packages

- Ryzen 5 5600G (12 threads), 11 GB RAM with about 1.2 GB available when checked, no NVIDIA GPU. Rootless Podman behind the `docker` command.
- docling 2.159.2 has no wheel-only resolution on Python 3.15; it resolves on 3.12, 3.13 and 3.14. It has a built-in EPUB backend.
- fastmcp 4.2.11 needs Python 3.11+. Its `StaticTokenVerifier` is documented as not for production.
- Docling's docs report about 1.5 pages/second on CPU without OCR on a stronger machine. Speed here is unmeasured.
