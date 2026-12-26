# Proposal: db-maintenance

## Intent

**Outcome:** A `library maintenance` command on the host keeps the library
database safe unattended: it checks integrity, takes a consistent snapshot of
the database to the NFS backup mount, and rotates old snapshots by retention.
Example systemd timer and crontab files in the repo install the daily schedule,
so a lost or corrupted `data/library.db` can be restored without the ~6-hour
rebuild.

**In scope:**
- A `maintenance` CLI command: `PRAGMA quick_check` and
  `PRAGMA foreign_key_check`, then `VACUUM INTO` a timestamped snapshot on the
  backup mount, then delete snapshots beyond retention (`--keep`, default 7),
  under the same `exclusive()` lock as `ingest` and `prune --yes`.
- Example scheduling files in the repo (systemd user timer and service as
  primary, a crontab line as fallback), documented in the README.
- Destination configurable via `--dest` and `LIBRARY_BACKUPS`, defaulting to a
  sibling folder of the book mount.
- Tests for the command with a scratch database.

**Out of scope:**
- In-place `VACUUM` (space reclaim) — stays a manual concern, not part of the
  daily job.
- Any change to the server container, the schema, or the read-only design.
- Schema migration tooling (the `SchemaError` "import again" path stays).
- MCP tools for maintenance — the container cannot write.
- External notifications or alerting.

**Success:**
- `library maintenance` run by hand on the real database passes the checks,
  writes one snapshot to the backup mount, and rotates correctly on repeated
  runs against a scratch database.
- The example timer and crontab files install cleanly, and the command skips
  cleanly when an import holds the lock.
- The fast test suite passes and the README documents the command and the
  schedule setup.

**Decisions:**
1. Scheduled automation, not just commands.
2. Host cron/systemd with example unit files in the repo; no sidecar container
   — the server image is deliberately minimal and read-only.
3. Snapshots go to the NFS backup mount, not local disk, so they survive a
   local disk loss.
4. Daily job = integrity checks + `VACUUM INTO` snapshot + retention cleanup;
   heavy in-place `VACUUM` is excluded.

**Assumptions:**
- Retention keeps the newest 7 snapshots; `--keep` overrides the count.
- The default backup path is `/mnt/backups/library-db-backups`, a sibling of
  the book folder; the book folder itself is never written to.
- If an integrity check fails, the command reports it, exits non-zero, and
  skips the snapshot. If an import holds the lock, the job exits 0 with a
  message and the next day's run retries. No notification beyond exit code and
  job output (journal or cron mail).
- One `maintenance` command does check + backup + retention, rather than
  separate subcommands.

## Why

The database costs about 6 hours to rebuild (~14,800 pages plus a 498-section
EPUB at ~1.4 s per text page) and nothing in the tool backs it up or checks
it; corruption or an accidental loss means the full import again. Bloat grows
slowly because orphan cleanup already runs automatically, but the loss
protection is missing entirely.

## What Changes

- New `maintenance` CLI command and `src/library/maintenance.py` module:
  integrity checks, `VACUUM INTO` snapshot, snapshot retention, all under the
  existing writer lock.
- New defaults in `src/library/config.py`: backup destination constant and
  `LIBRARY_BACKUPS` environment override.
- New `deploy/` folder with example systemd service, timer and crontab files.
- README section on maintenance and scheduling; fast tests in
  `tests/test_maintenance.py`.

## Capabilities

### New Capabilities

- `db-maintenance`: unattended integrity checking, snapshot backup to the
  backup mount, snapshot retention, and safe yielding to running imports.
  A spec delta is required.

### Modified Capabilities

- None. No living spec under `changes/specs/` is touched; the previous change
  `build-library-pipeline` is not yet archived, and maintenance adds behavior
  without altering ingestion or serving.

## Impact

- Affected code: `src/library/cli.py`, `src/library/config.py`, new
  `src/library/maintenance.py`, new `tests/test_maintenance.py`, new
  `deploy/`, `README.md`.
- Affected living specs: none.