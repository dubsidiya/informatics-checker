#!/usr/bin/env python3
"""Copy a SQLite database and check the copy.

The script uses only the standard library. It does not start a server and
does not open a network connection. Run it on the machine that already has
the database file. This repository does not install it into cron.

A scheduler can call it once a night, for example:

    python3 tools/sqlite_backup.py --db /path/to/checker.sqlite3 --dest /var/backups/checker

A failed integrity check deletes the new copy and exits with status 1.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


def backup_sqlite(source: Path, dest_dir: Path, now: datetime | None = None) -> Path:
    """Write a dated copy of ``source`` and require ``PRAGMA integrity_check``."""
    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"{source.stem}-{stamp}.sqlite3"
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            row = dst.execute("PRAGMA integrity_check").fetchone()
        finally:
            dst.close()
    finally:
        src.close()
    if not row or row[0] != "ok":
        dest.unlink(missing_ok=True)
        raise RuntimeError("integrity_check failed")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy a SQLite file and check it.")
    parser.add_argument("--db", required=True, type=Path, help="SQLite file to copy")
    parser.add_argument("--dest", required=True, type=Path, help="Directory for the copy")
    args = parser.parse_args(argv)
    try:
        path = backup_sqlite(args.db, args.dest)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
