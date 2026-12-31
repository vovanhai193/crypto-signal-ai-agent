"""A daily copy of the database, made while it is in use (SQLite's own backup),
checked, compressed, the newest KEEP kept. Run by cron inside the container:

    python -m service.backup

It lies on the same disk as the database: it saves from a bad migration or a
mistake, not from a lost server."""

from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

KEEP = 14
_NAME = "signals-*.db.gz"  # only these are ever removed


def backup(database: Path, folder: Path, now: datetime, keep: int = KEEP) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / "copying.db"
    target = folder / f"signals-{now:%Y%m%d}.db.gz"
    part = target.with_suffix(".part")
    raw.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as source, closing(sqlite3.connect(raw)) as copy:
            source.backup(copy)
            found = copy.execute("PRAGMA integrity_check").fetchone()[0]
        if found != "ok":
            raise RuntimeError(f"copy is damaged: {found}")
        with raw.open("rb") as src, gzip.open(part, "wb") as out:
            shutil.copyfileobj(src, out)
        part.replace(target)
    finally:
        raw.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    for old in sorted(folder.glob(_NAME))[:-keep]:
        old.unlink()
    return target


def main() -> int:
    now = datetime.now(timezone.utc)
    stamp = f"{now:%Y-%m-%dT%H:%M:%S}Z backup"
    try:
        database = Path(make_url(os.environ["DATABASE_URL"]).database)
        made = backup(database, database.parent / "backups", now)
    except Exception as exc:  # noqa: BLE001 — the monitor reads this line
        print(f"{stamp} failed: {type(exc).__name__}: {exc}", flush=True)
        return 1
    print(f"{stamp} ok: {made.name}, {made.stat().st_size / 1e6:.1f} MB", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
