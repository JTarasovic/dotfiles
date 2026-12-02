import tempfile
import unittest
from pathlib import Path

from helpers import make_folder, write_msg

from mailtool import maildir


class MaildirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_discover_verbatim(self):
        for f in ("INBOX", "Archive/2026", "Trash", "Junk"):
            make_folder(self.root, f)
        names = sorted(f.name for f in maildir.discover(self.root))
        self.assertEqual(names, ["Archive/2026", "INBOX", "Junk", "Trash"])
        selected = sorted(f.name for f in maildir.select(self.root))
        self.assertEqual(selected, ["Archive/2026", "INBOX"])

    def test_discover_maildirpp(self):
        for f in (".", ".Archive.2026", ".Trash", ".Sent"):
            make_folder(self.root, f)
        names = sorted(f.name for f in maildir.select(self.root))
        self.assertEqual(names, [".Archive.2026", "INBOX"])
        self.assertEqual(maildir.resolve(self.root, "Archive/2026").name, ".Archive.2026")
        created = maildir.resolve(self.root, "DMARC", create=True)
        self.assertEqual(created.name, ".DMARC")
        self.assertTrue((self.root / ".DMARC" / "cur").is_dir())

    def test_resolve_missing(self):
        make_folder(self.root, "INBOX")
        with self.assertRaises(maildir.FolderError):
            maildir.resolve(self.root, "Trash")

    def test_select_explicit_includes_skipped(self):
        make_folder(self.root, "INBOX")
        make_folder(self.root, "Junk")
        self.assertEqual([f.name for f in maildir.select(self.root, ["junk"])], ["Junk"])

    def test_header_only_read(self):
        inbox = make_folder(self.root, "INBOX")
        path = write_msg(inbox, {"From": "A <a@x.com>", "Subject": "=?utf-8?q?caf=C3=A9?="}, "Body: not a header\n")
        msg = next(maildir.iter_messages([maildir.Folder("INBOX", inbox)]))
        self.assertEqual(msg.sender, ("A", "a@x.com"))
        self.assertEqual(msg.subject, "café")
        self.assertIsNone(msg.headers.get("Body"))
        self.assertEqual(msg.size, path.stat().st_size)
        self.assertEqual(msg.flags, "S")

    def test_move_strips_uid_keeps_flags(self):
        inbox = make_folder(self.root, "INBOX")
        trash = maildir.Folder("Trash", make_folder(self.root, "Trash"))
        src = write_msg(inbox, {"From": "a@x.com"}, uid=42, flags="FRS")
        data = src.read_bytes()
        dest = maildir.move(src, trash)
        self.assertFalse(src.exists())
        self.assertEqual(dest.parent, trash.path / "cur")
        self.assertNotIn(",U=", dest.name)
        self.assertTrue(dest.name.endswith(f"{maildir.INFO_SEP}2,FRS"))
        self.assertIn(f",S={len(data)}", dest.name)
        self.assertEqual(dest.read_bytes(), data)

    def test_move_from_new_is_unread(self):
        inbox = make_folder(self.root, "INBOX")
        trash = maildir.Folder("Trash", make_folder(self.root, "Trash"))
        dest = maildir.move(write_msg(inbox, {"From": "a@x.com"}, sub="new"), trash)
        self.assertTrue(dest.name.endswith(f"{maildir.INFO_SEP}2,"))


if __name__ == "__main__":
    unittest.main()
