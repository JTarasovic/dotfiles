import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

import helpers  # noqa: F401  (puts src/ on sys.path)

from mailtool import backup, db


class BackupTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.db = tmp / "mailtool.db"
        self.dest = tmp / "backups"
        self.dest.mkdir()
        conn = db.connect(self.db)
        conn.execute("INSERT INTO kept (group_key, label, kept_at) VALUES ('list:x', 'X', 1)")
        conn.commit()
        conn.close()

    def test_snapshot_and_prune(self):
        (self.dest / "unrelated.txt").write_text("leave me")
        for day in (1, 2, 3):
            backup.snapshot(self.db, self.dest, keep=2, today=date(2026, 12, day))
        path, pruned = backup.snapshot(self.db, self.dest, keep=2, today=date(2026, 12, 3))  # same day: replaced
        self.assertEqual(pruned, [])
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()),
                         ["mailtool-2026-12-02.db", "mailtool-2026-12-03.db", "unrelated.txt"])
        copy = sqlite3.connect(path)
        self.assertEqual(copy.execute("SELECT group_key FROM kept").fetchall(), [("list:x",)])
        copy.close()

    def test_creates_dest_refuses_missing_db(self):
        path, _ = backup.snapshot(self.db, self.dest / "new" / "dir", keep=2)
        self.assertTrue(path.is_file())
        with self.assertRaises(FileNotFoundError):
            backup.snapshot(self.db.with_name("nope.db"), self.dest, keep=2)


if __name__ == "__main__":
    unittest.main()
