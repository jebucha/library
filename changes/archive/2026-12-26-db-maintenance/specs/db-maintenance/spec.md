# Spec Delta: db-maintenance

## Purpose

Keeps the library database safe between imports: detects corruption, keeps
restorable snapshots on the backup mount, and runs unattended without ever
competing with an import or writing to the source folder.

## ADDED Requirements

### Requirement: Check integrity before snapshotting
The system SHALL refuse a missing database, run `PRAGMA quick_check` and
`PRAGMA foreign_key_check` before writing any snapshot, and SHALL exit
non-zero writing no snapshot: with a message naming the database when it is
missing or damaged or fails `quick_check`, and with a message naming the
violated key when `foreign_key_check` fails.

#### Scenario: Healthy database
- **WHEN** `maintenance` runs on a database imported without errors
- **THEN** both checks pass, the command exits 0, and it proceeds to the snapshot

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-001
- **File:** tests/test_maintenance.py::test_healthy_database_proceeds
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_healthy_database_proceeds`
- **Pass:** exit code 0

#### Scenario: Damaged database
- **WHEN** the header of the database file is overwritten so SQLite cannot open it, and `maintenance` runs
- **THEN** the command exits non-zero, the message names the database, and no snapshot is written

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-002
- **File:** tests/test_maintenance.py::test_corrupt_database_blocks_snapshot
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_corrupt_database_blocks_snapshot`
- **Pass:** exit code 0

#### Scenario: Foreign-key violation
- **WHEN** a row violates a foreign key and `maintenance` runs
- **THEN** the command exits non-zero, the message names the violated key, and no snapshot is written

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-009
- **File:** tests/test_maintenance.py::test_foreign_key_violation_blocks_snapshot
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_foreign_key_violation_blocks_snapshot`
- **Pass:** exit code 0

#### Scenario: Missing database
- **WHEN** `maintenance` runs and the database file does not exist
- **THEN** the command exits non-zero with a message that names the database and contains `database not found`, and it creates nothing

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-006
- **File:** tests/test_maintenance.py::test_missing_database
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_missing_database`
- **Pass:** exit code 0

### Requirement: Write a consistent snapshot
The system SHALL write one snapshot per run with `VACUUM INTO` to a
timestamped file `library-<YYYYMMDDTHHMMSSZ>.db` in the destination folder,
which SHALL already exist, is chosen by `--dest` first, then
`LIBRARY_BACKUPS`, then the default `/mnt/backups/library-db-backups`, and
SHALL reject a destination inside the source folder.

#### Scenario: Snapshot of an imported library
- **WHEN** `maintenance` runs on a database holding imported books
- **THEN** the destination holds one new file that opens as a valid database
  with the same documents, units and chunks as the source, and a full-text
  search on the snapshot finds the imported text

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-003
- **File:** tests/test_maintenance.py::test_snapshot_matches_database
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_snapshot_matches_database`
- **Pass:** exit code 0

#### Scenario: Destination from the environment
- **WHEN** `LIBRARY_BACKUPS` names an existing folder and `--dest` is not given
- **THEN** the snapshot is written there, and `--dest` overrides it when both are given

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-010
- **File:** tests/test_maintenance.py::test_destination_from_environment
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_destination_from_environment`
- **Pass:** exit code 0

#### Scenario: Destination unusable
- **WHEN** the destination folder does not exist or cannot be written
- **THEN** the command exits non-zero with a message naming the destination,
  creates nothing, and the database is unchanged

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-007
- **File:** tests/test_maintenance.py::test_unwritable_destination
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_unwritable_destination`
- **Pass:** exit code 0

#### Scenario: Destination inside the source folder
- **WHEN** `--dest` or `LIBRARY_BACKUPS` resolves to a path inside the source folder
- **THEN** the command exits non-zero, says the destination must be outside the source folder, and writes nothing

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-011
- **File:** tests/test_maintenance.py::test_destination_inside_source_rejected
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_destination_inside_source_rejected`
- **Pass:** exit code 0

### Requirement: Keep the newest snapshots
The system SHALL, after writing the new snapshot, keep the newest `--keep`
snapshots (default 7) in the destination and SHALL delete only older files
whose names match the exact snapshot pattern `library-\d{8}T\d{6}Z\.db`,
never any other file.

#### Scenario: More snapshots than the limit
- **WHEN** the destination holds 9 old snapshots and `maintenance` runs with
  the default retention
- **THEN** the run's snapshot plus 6 older ones remain (7 total) and the 3
  oldest old snapshots are deleted, and files that do not match the pattern,
  such as `library-notes.db`, are untouched

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-004
- **File:** tests/test_maintenance.py::test_retention_keeps_newest
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_retention_keeps_newest`
- **Pass:** exit code 0

### Requirement: Yield to a running import
The system SHALL take the same exclusive lock as `ingest` and `prune --yes`,
and SHALL exit 0 with a message that an import is already running, changing
nothing, when the lock is held.

#### Scenario: Import holds the lock
- **WHEN** `maintenance` runs while another process holds the lock
- **THEN** it exits 0, says that an import is already running, and writes no snapshot

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-005
- **File:** tests/test_maintenance.py::test_lock_busy_skips
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_lock_busy_skips`
- **Pass:** exit code 0

### Requirement: Run unattended on the host
The system SHALL ship example scheduling files — a systemd service and daily
timer, and a crontab line — that run `library maintenance` on the host, and
the README SHALL document how to install them, how failures surface, the free
space a snapshot needs, and how to restore from a snapshot.

#### Scenario: Example files are usable
- **WHEN** the repository is checked out
- **THEN** `deploy/` holds a systemd service, a timer scheduled daily, and a
  crontab line, each naming the `maintenance` command, and the README's
  maintenance section explains installing one of them, how failures surface,
  the free-space need, and how to restore

**Test Requirement**
- **ID:** T-DB-MAINTENANCE-008
- **File:** tests/test_maintenance.py::test_schedule_files
- **Command:** `uv run --frozen pytest tests/test_maintenance.py::test_schedule_files`
- **Pass:** exit code 0