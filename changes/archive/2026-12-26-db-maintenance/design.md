# Design: db-maintenance

## Context

The database (`data/library.db`) is written only on the host: `ingest` and
`prune --yes` open it with `open_writer` under an `fcntl` lock
(`src/library/ingest.py`), while the server container mounts it `:ro` and
refuses every write (`src/library/db.py`, `docker-compose.yml`). A rebuild
costs about 6 hours, so a snapshot is far cheaper than a re-import. The
existing CLI (`src/library/cli.py`) has `ingest`, `status`, `prune`, `serve`;
this change adds a fifth command and the scheduling files that run it daily.

## Goals / Non-Goals

**Goals:**
- Detect corruption and loss early, with a restorable snapshot on the backup
  mount.
- Run unattended daily without ever racing an import or writing to the source
  folder.
- Keep the tool's shape: one small module, one command, real SQLite, fast
  tests with a scratch database.

**Non-Goals:**
- In-place `VACUUM`, `ANALYZE`, FTS rebuilds.
- Container, schema, or serving changes; MCP tools; notifications.

## Decisions

### 1. One `maintenance` command under the existing lock
`library maintenance` refuses a missing database first — `db.exists()`, like
`prune --yes` does (`src/library/ingest.py`) — because both `exclusive()`
(creates the parent and lock file) and `open_writer` (creates the database
and schema) would otherwise create the very file the command must not
invent. It then acquires `exclusive(db)` from `ingest.py`, so it can never
run beside `ingest` or `prune --yes`, and opens the database with
`open_writer`. When the lock is held the command exits 0 with the existing
`BusyError` message ("an import is already running") — an unattended job
should not alarm on a busy database, and the next day's run retries. A new
`src/library/maintenance.py` holds the logic; `cli.py` only wires flags and
output, matching how `ingest` and `prune` split argument parsing from logic.

### 2. Checks first, snapshot only on success; failures exit through the existing error path
`PRAGMA quick_check` (must return `ok`) and `PRAGMA foreign_key_check` (no
rows) run before any write. A check failure reports and skips the snapshot —
copying a corrupt database as if it were good would defeat the point. The
`quick_check` and missing-database messages name the database; the
`foreign_key_check` message names the violated key as far as the pragma
reports it — child table, offending row id, parent table, and the
constraint — because "a check failed" alone does not tell the user
which book row to fix. A corrupt file can fail earlier than the PRAGMAs —
`open_writer` itself queries the schema and version — and raises
`sqlite3.DatabaseError`, which the CLI does not catch today; `cli.py` gains
`sqlite3.DatabaseError` beside its existing `sqlite3.OperationalError`
clause, so any SQLite failure prints one line instead of a traceback.
Failures exit non-zero through the CLI's existing error path (exit code 2);
no separate exit code is wired, and the spec only promises non-zero.

### 3. `VACUUM INTO` for the snapshot
One statement writes a consistent, compacted copy even while other readers
exist, with no separate backup tool. The file is named
`library-<YYYYMMDDTHHMMSSZ>.db` from UTC time, so names sort chronologically
and two runs in the same second fail loudly (the file exists) rather than
overwrite. Every `VACUUM INTO` failure — a same-second collision, an
unwritable destination folder, a full disk — is re-raised as a message
naming the snapshot path, never the source database, so the CLI's generic
"cannot use {db}" line is never reached for a destination problem. The
filename reaches SQLite as a bound parameter where the SQLite version
supports it and otherwise with single-quote doubling, never raw string
interpolation. The snapshot file gets the process umask, like any file the
command creates. The connection comes from `open_writer`; `VACUUM INTO`
needs a writable handle and cannot run inside a transaction.

### 4. Destination: existing folder required, flag and env override, source folder off-limits
`DEFAULT_BACKUPS = /mnt/backups/library-db-backups` in `config.py`, beside
`DEFAULT_SOURCE` and `DEFAULT_DB`, overridden by `--dest` first, then
`LIBRARY_BACKUPS`. The destination folder must already exist; the command
never creates it. Creating it would mask an unmounted NFS backup mount — the
`mkdir` would succeed on the local mount point and backups would silently
land on the local disk — while requiring existence fails loudly, which is
the behavior an unattended job needs. The resolved destination must not be
inside the source folder (`source_path()`); the command exits non-zero
rather than write into the book tree, enforcing the spec rule for explicit
destinations too.

### 5. Retention deletes only exact snapshot names
After a successful snapshot, files in the destination matching the exact
pattern `library-\d{8}T\d{6}Z\.db` are sorted by name and the oldest beyond
`--keep` (default 7, `_positive` validator) are deleted. A looser glob such
as `library-*.db` would delete unrelated files like `library-notes.db`,
contradicting the spec; the strict pattern does not. Nothing else in the
folder is touched, so the user can keep other files there safely.

### 6. Scheduling files in `deploy/`, container untouched
`deploy/library-maintenance.service` (Type=oneshot; a `WorkingDirectory`
placeholder pointing at the project folder and an absolute `--db` path, both
commented for adjustment, because the default database path is relative and
systemd starts services from `/`; `ExecStart` runs the project venv's
`library` binary directly — a placeholder absolute path — because `uv run`
would need `uv` on the service PATH and `uv run --no-default-groups` would
prune Docling from the shared venv), `deploy/library-maintenance.timer`
(`OnCalendar=daily`, `Persistent=true`, `RandomizedDelaySec=1h`), and
`deploy/library-maintenance.crontab` as the no-systemd fallback (a line with
the absolute venv binary and an absolute `--db`, so cron's working directory
does not matter). Failures surface as exit codes and job output (journal for
systemd, cron mail for cron). A writable sidecar container was rejected:
nothing but the host writes today, and rootless Podman makes in-container
scheduling awkward.

## Risks / Trade-offs

- NFS mount down at run time → the destination folder does not exist, so the
  command exits non-zero with a clear message instead of writing to local
  disk; visible in the journal or cron mail, no data lost, next run retries.
- `VACUUM INTO` needs free space of about the database size in the
  destination → documented in the README; retention caps how many snapshots
  accumulate.
- A lock collision skips that day's snapshot → acceptable; imports are
  manual and rare, and the next run covers it.
- Corruption is caught at most a day late → the alternative is no check at
  all; the check itself is seconds on this database size.
- The snapshot holds the whole library on the backup mount → it is the
  user's own backup storage; sensitivity matches the source books.

## Migration Plan

None needed — the change is additive. Existing databases and commands are
untouched; the user installs the timer or crontab when ready. Rollback is
removing the command, which writes nothing persistent beyond snapshots the
user can delete.

## Test Strategy

**Runner:** pytest
**Full-suite command:** `uv run --frozen pytest -m "not docling and not container"`
**Prerequisites:**
- `cmd: uv --version`

Tests use the real SQLite and the real `main()` command line with the
existing scratch fixtures (`tests/conftest.py`): a temporary database
populated through `run_ingest` with the fake converter, and a temporary
destination folder created by the test. Deterministic corruption means
overwriting the database header (the first 16 bytes, the `SQLite format 3`
magic) so SQLite refuses the file every time; an arbitrary byte flip could
be inert. A foreign-key violation is inserted with `PRAGMA foreign_keys`
off, so `quick_check` passes but `foreign_key_check` fails. No Docling
models and no container are needed.