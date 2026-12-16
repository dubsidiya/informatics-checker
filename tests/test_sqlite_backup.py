# -*- coding: utf-8 -*-
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.sqlite_backup import backup_sqlite


class SqliteBackupTests(unittest.TestCase):
    def test_copy_passes_integrity_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "journal.sqlite3"
            conn = sqlite3.connect(source)
            conn.execute("CREATE TABLE attempts (id INTEGER PRIMARY KEY, status TEXT)")
            conn.execute("INSERT INTO attempts (status) VALUES ('ok')")
            conn.commit()
            conn.close()
            dest = backup_sqlite(source, root / "copies")
            self.assertTrue(dest.is_file())
            check = sqlite3.connect(dest)
            try:
                self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(check.execute("SELECT status FROM attempts").fetchone()[0], "ok")
            finally:
                check.close()

    def test_missing_database_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                backup_sqlite(Path(tmp) / "missing.sqlite3", Path(tmp) / "copies")


if __name__ == "__main__":
    unittest.main()
