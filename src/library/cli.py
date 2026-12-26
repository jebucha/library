"""Command line entry point. Each command loads only what it needs, so
`serve` works in the container without Docling."""

import argparse
import sqlite3
import sys
from pathlib import Path

from .config import LibraryError, backups_path, db_path, source_path


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="library", description=__doc__.split(".")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str, source: bool = False) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text, description=text)
        sub.add_argument("--db", type=Path, default=db_path(), help="database file (default: %(default)s)")
        if source:
            sub.add_argument("--source", type=Path, default=source_path(), help="book folder (default: %(default)s)")
        return sub

    ingest = command("ingest", "Import new and changed books", source=True)
    ingest.add_argument("--match", metavar="GLOB", help="only files whose path in the source matches")
    ingest.add_argument("--limit", type=_positive, metavar="N", help="convert at most N files")
    ingest.add_argument("--retry-failed", action="store_true", help="retry failed files and pages")
    ingest.add_argument("--dry-run", action="store_true", help="list the files to import and stop")
    command("status", "Show document counts and failures")
    prune = command("prune", "List books whose files are gone", source=True)
    prune.add_argument("--yes", action="store_true", help="remove them from the database")
    maintenance = command("maintenance", "Check the database and snapshot it to the backup folder")
    maintenance.add_argument("--dest", type=Path, default=backups_path(), help="snapshot folder, which must exist (default: %(default)s)")
    maintenance.add_argument("--keep", type=_positive, default=7, metavar="N", help="keep at most N snapshots (default: %(default)s)")
    command("serve", "Serve the database read-only over MCP")
    return parser


def _ingest(args: argparse.Namespace) -> int:
    from .convert import DoclingConverter
    from .ingest import ingest

    def log(message: str) -> None:
        print(message, flush=True)

    with DoclingConverter() as converter:
        report = ingest(
            args.source, args.db, converter,
            match=args.match, limit=args.limit, retry_failed=args.retry_failed,
            dry_run=args.dry_run, log=log,
        )
    if args.dry_run:
        print("\n".join(report.planned))
        print(f"{len(report.planned)} to import, {report.unchanged} unchanged")
        return 0
    skipped = ", ".join(f"{kind} {count}" for kind, count in report.skipped.most_common())
    print(
        f"\ncomplete {report.results['complete']}, partial {report.results['partial']}, "
        f"failed {report.results['failed']}, unchanged {report.unchanged}, duplicates {report.duplicates}"
    )
    if skipped:
        print(f"other files skipped: {skipped}")
    for path, error in report.failures:
        print(f"{path}: {error}", file=sys.stderr)
    return 1 if report.failures else 0


def _status(args: argparse.Namespace) -> int:
    from .ingest import status_lines

    print("\n".join(status_lines(args.db)))
    return 0


def _prune(args: argparse.Namespace) -> int:
    from .ingest import prune

    paths = prune(args.source, args.db, yes=args.yes)
    print("\n".join([*paths, f"{len(paths)} {'removed' if args.yes else 'gone from the source'}"]))
    if paths and not args.yes:
        print("run again with --yes to remove them from the database")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(args.db)
    return 0


def _maintenance(args: argparse.Namespace) -> int:
    from .ingest import BusyError
    from .maintenance import maintenance

    try:
        report = maintenance(args.db, args.dest, args.keep)
    except BusyError as error:
        # Unattended jobs should not alarm on a busy database; the next run retries.
        print(error)
        return 0
    print(f"snapshot: {report.snapshot}")
    for old in report.removed:
        print(f"removed: {old.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run = {
        "ingest": _ingest,
        "status": _status,
        "prune": _prune,
        "maintenance": _maintenance,
        "serve": _serve,
    }[args.command]
    try:
        return run(args)
    except KeyboardInterrupt:
        print("stopped; run the same command again to continue", file=sys.stderr)
        return 130
    except (LibraryError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
    except sqlite3.DatabaseError as error:
        # DatabaseError also covers OperationalError; a damaged database
        # fails here, before any PRAGMA can run.
        print(f"error: cannot use {args.db}: {error}", file=sys.stderr)
    return 2
