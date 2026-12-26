# Library

Turns the PDF and EPUB files in a folder into a searchable SQLite database, and serves it read-only to AI clients on your network over MCP.

- The **import** runs on your machine with [Docling](https://docling-project.github.io/docling/) and never writes to the book folder.
- The **server** runs in a small container and cannot change the database.

## Import books

You need [uv](https://docs.astral.sh/uv/). The first import downloads the conversion models.

```sh
uv sync
uv run library ingest --dry-run     # list what would be imported
uv run library ingest --limit 3     # try three files
uv run library ingest               # import everything
uv run library status               # counts, and why anything failed
```

Books are read from `/mnt/backups/library` and stored in `./data/library.db`. Change this with `--source` and `--db`, or `LIBRARY_SOURCE` and `LIBRARY_DB`. `--match 'aws/*'` selects files by path.

- **Stopping:** press Ctrl-C and run the same command later. Finished pages are kept.
- **New or changed books:** run `ingest` again. Unchanged files are skipped, and a changed book stays readable in its old version until the new one is done.
- **Failures:** a bad page or file is recorded and the import goes on. `ingest --retry-failed` tries those again. The command exits with 1 when something failed.
- **Removed books:** they stay in the database. `library prune` lists them and `library prune --yes` removes them.
- **Memory:** conversion needs about 2 GB or more. Closing browsers helps on a small machine.

Pages with almost no text are read with OCR. Tables become Markdown tables. Images are not stored.

## Maintain the database

`library maintenance` protects the database between imports. It runs on your
machine (the server container cannot write), under the same lock as `ingest`,
so it never competes with an import — when one runs, it says so and exits.

```sh
uv run library maintenance                  # check, snapshot, rotate
uv run library maintenance --keep 3         # keep at most 3 snapshots
```

Each run:

1. Checks the database (`PRAGMA quick_check`, `PRAGMA foreign_key_check`) and
   stops with a clear error when anything is wrong — no snapshot of a bad
   database.
2. Writes one consistent snapshot, `library-<timestamp>.db`, into the
   destination folder: `--dest`, then `LIBRARY_BACKUPS`, then
   `/mnt/backups/library-db-backups`. The folder must already exist — the
   command never creates it, so an unmounted backup mount fails loudly
   instead of writing to local disk — and must be outside the book source
   folder.
3. Deletes the oldest snapshots beyond `--keep` (default 7). Only files named
   like its own snapshots are ever deleted.

A snapshot needs about as much free space as the database itself. To
restore, copy a snapshot back over the database —
`cp <destination>/library-<timestamp>.db data/library.db` — then restart the
container.

To run it daily, install one of the examples in `deploy/` (edit the two
placeholder paths first): the systemd user timer, `deploy/library-maintenance.service`
with `deploy/library-maintenance.timer`, or the crontab line
`deploy/library-maintenance.crontab`. Failures surface as a non-zero exit and
the job's output: the systemd journal
(`journalctl --user -u library-maintenance.service`) or cron mail.

## Start the server

```sh
cp .env.example .env && chmod 600 .env
openssl rand -hex 32                # put this in .env as LIBRARY_MCP_TOKEN
```

In `.env`, also set `LIBRARY_ALLOWED_HOSTS` to this machine's LAN address. Then start it with one of these:

```sh
podman-compose up -d --build        # Podman
docker compose up -d --build        # Docker
```

With Podman, `docker compose` works only when the Podman API socket is enabled. This setup is tested with rootless Podman and `podman-compose`, not with Docker itself.

Check it with `curl http://localhost:8000/health`, which answers `ok`. If your firewall is on, allow TCP port 8000 from your LAN only.

## Connect a client

The endpoint is `http://<this machine>:8000/mcp`, with the token as a bearer token. For Claude Code:

```sh
claude mcp add --transport http library http://<this machine>:8000/mcp --header "Authorization: Bearer <token>"
```

To check the connection from another device on your network:

```sh
curl http://<this machine>:8000/health                                   # ok
curl -o /dev/null -w '%{http_code}\n' -X POST http://<this machine>:8000/mcp   # 401 without the token
```

Then ask a connected client to search for a phrase you know, and compare the page with the book.

| Tool | Use |
|---|---|
| `search_library` | find passages by keyword: all words, any word or an exact phrase |
| `list_documents` | list books |
| `get_document` | files, page count and headings of one book |
| `read_units` | read pages of a PDF or sections of an EPUB |

## Limits

- Traffic is plain HTTP, so the token can be seen by someone who can capture your LAN traffic. Do not expose the port to the internet.
- Search matches words exactly: `deploy` does not find `deployment`.
- A phrase that runs across a page break is not found.
- If an import is killed during a write, the server can answer `unavailable` until you run `ingest` again.

## Development

```sh
uv run pytest -m "not docling and not container"   # fast tests
uv run pytest -m docling                           # real conversion models
uv run pytest -m container                         # builds and starts the container
```

## License

[MIT](LICENSE)
