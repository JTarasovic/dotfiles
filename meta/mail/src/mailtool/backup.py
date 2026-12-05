"""Consistent, pruned snapshots of the state DB.

sqlite's online backup API copies a consistent snapshot even while the DMARC
timer is writing. It goes to a temp file first and is then copied in under its
final name, so the destination never holds a half-written snapshot. Getting the
snapshots off the machine is left to the caller (the systemd unit runs rclone).
"""

import re
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

_SNAPSHOT = re.compile(r"^mailtool-\d{4}-\d{2}-\d{2}\.db$")


def snapshot(db: Path, dest: Path, keep: int, today: date | None = None) -> tuple[Path, list[Path]]:
    """Write dest/mailtool-YYYY-MM-DD.db (replacing today's), keep the newest `keep`.

    Returns (snapshot path, pruned paths).
    """
    if not db.is_file():
        raise FileNotFoundError(f"no database at {db}")
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"mailtool-{(today or date.today()).isoformat()}.db"
    with tempfile.TemporaryDirectory(prefix="mailtool-backup-") as tmp:
        local = Path(tmp) / target.name
        src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            out = sqlite3.connect(local)
            with out:
                src.backup(out)
            out.close()
        finally:
            src.close()
        partial = dest / (target.name + ".partial")
        shutil.copyfile(local, partial)
        partial.replace(target)
    snapshots = sorted(p for p in dest.iterdir() if _SNAPSHOT.match(p.name))
    pruned = snapshots[:-keep] if keep > 0 else []
    for p in pruned:
        p.unlink()
    return target, pruned
