# Exploration: db-maintenance

Investigated 2026-12-26. Led to the change `db-maintenance`.

## Question

Options for maintenance of the SQLite db: backup, space reclaim,
integrity checks, query-planner stats, FTS index upkeep, scheduling.

## What the project already does

- Orphaned documents are deleted automatically after every register,
  finish and prune (`_delete_orphans`, `src/library/ingest.py`), and
  `unreadable_files` rows for vanished paths are cleaned each ingest.
- `prune` removes books whose files are gone. `status` reports counts
  and failures.
- The server container mounts the db `:ro` and opens it `mode=ro` with
  `query_only=ON`; journal mode is `DELETE`, not WAL, because a
  read-only mount cannot host WAL shared memory (`src/library/db.py`,
  design §8 of `build-library-pipeline`).

## What does not exist

Any `VACUUM`, backup, `integrity_check`, `ANALYZE`, or scheduled job.
The CLI has exactly four commands: `ingest`, `status`, `prune`, `serve`.

## Constraints found

- Maintenance writes, so it must run on the host under the same
  `exclusive()` fcntl lock as `ingest`/`prune --yes` — never as an MCP
  tool in the read-only container.
- `VACUUM` needs roughly the db's size in free disk space and cannot
  run inside a transaction; `VACUUM INTO` produces a consistent
  snapshot in one statement.
- Scale: ~88 PDFs (~14,800 pages) plus one 498-section EPUB; a full
  rebuild costs about 6 hours, so a snapshot is worth far more than a
  re-import. The db changes only when books change (manual ingest or
  prune).
- The book source is an NFS mount (`/mnt/backups/library`); the import
  never writes to it, and maintenance must not either.

## Decisions

1. Scheduled automation, not just commands (user).
2. Host cron/systemd with example unit files in the repo; no sidecar
   container — the server image is deliberately minimal and read-only
   (`Dockerfile` comment, `docker-compose.yml` `:ro` mount), and
   rootless Podman makes in-container scheduling awkward.
3. Snapshots go to the NFS backup mount (sibling folder of the book
   folder), not local disk, so they survive a local disk loss.
4. Daily job = integrity checks + `VACUUM INTO` snapshot + retention
   cleanup. In-place `VACUUM` stays out of the job; heavy, needs free
   space, and bloat grows slowly because orphan cleanup already runs.

## Rejected options

- **ANALYZE**: the db is mostly static between imports; marginal
  planner benefit, not worth a scheduled step.
- **FTS rebuild/optimize**: triggers keep `chunks_fts` in sync; no
  observed drift, no evidence it is needed.
- **Maintenance sidecar container**: a writable-mount container
  contradicts the design principle that nothing but the host writes.
- **WAL**: still blocked by the read-only server mount.