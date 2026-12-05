import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

from helpers import make_folder, write_msg

from mailtool import cli, db, maildir, senders, unsub
from mailtool.unsub import parse_list_unsubscribe as plu


class ParseTest(unittest.TestCase):
    def test_one_click(self):
        u = plu("<mailto:u@x.com?subject=unsub>, <https://x.com/u?id=1>", "List-Unsubscribe=One-Click")
        self.assertEqual((u.method, u.url, u.mailto), ("one-click", "https://x.com/u?id=1", "mailto:u@x.com?subject=unsub"))

    def test_https_without_post(self):
        self.assertEqual(plu("<https://x.com/u>").method, "web")

    def test_http_never_one_click(self):
        u = plu("<http://x.com/u>", "List-Unsubscribe=One-Click")
        self.assertEqual((u.method, u.url), ("web", "http://x.com/u"))

    def test_mailto_only(self):
        self.assertEqual(plu("<mailto:leave@list.org>").method, "mailto")

    def test_folded_and_junk(self):
        self.assertEqual(plu("<https://x.com/\r\n  very/long>").url, "https://x.com/very/long")
        self.assertEqual(plu("garbage, no brackets").method, "none")
        self.assertEqual(plu(None).method, "none")
        self.assertEqual(plu("<javascript:alert(1)>").method, "none")


class GroupTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.inbox = make_folder(self.root, "INBOX")
        self.trash = make_folder(self.root, "Trash")
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        old = format_datetime(datetime(2026, 1, 1, tzinfo=timezone.utc))
        new = format_datetime(datetime(2026, 6, 1, tzinfo=timezone.utc))
        news = {"From": "Shop <news@shop.com>", "List-Id": "Shop News <news.shop.com>"}
        write_msg(self.inbox, {**news, "Date": old, "Subject": "sale 1", "List-Unsubscribe": "<https://shop.com/old>"})
        write_msg(self.inbox, {**news, "Date": new, "Subject": "sale 2", "List-Unsubscribe": "<https://shop.com/new>",
                               "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})
        # Same address, transactional: no list headers, must never be grouped in
        write_msg(self.inbox, {"From": "news@shop.com", "Date": new, "Subject": "your receipt"})
        write_msg(self.inbox, {"From": "digest@blog.io", "Date": new, "Subject": "digest",
                               "List-Unsubscribe": "<mailto:leave@blog.io>"})
        write_msg(self.inbox, {"From": "ann@club.org", "List-Id": "<club.org>", "Date": new, "Subject": "meeting"})

    def tearDown(self):
        self._tmp.cleanup()

    def groups(self, include_all=False):
        return unsub.collect_groups(maildir.iter_messages(maildir.select(self.root)), include_all)

    def test_grouping(self):
        groups = {g.key: g for g in self.groups()}
        self.assertEqual(set(groups), {"list:news.shop.com", "from:digest@blog.io"})
        shop = groups["list:news.shop.com"]
        self.assertEqual(shop.count, 2)
        self.assertEqual((shop.unsub.method, shop.unsub.url), ("one-click", "https://shop.com/new"))
        self.assertEqual(shop.label, "Shop <news@shop.com> [news.shop.com]")
        self.assertIn("list:club.org", {g.key for g in self.groups(include_all=True)})

    def test_execute_and_check(self):
        calls = []

        class Fake(unsub.Actions):
            def post(self, url):
                calls.append(("post", url))
                return False, "HTTP 500"

            def open_url(self, url):
                calls.append(("open", url))

            def open_mailto(self, uri):
                calls.append(("mailto", uri))

            def pause(self, prompt):
                calls.append(("pause",))

        trash = maildir.resolve(self.root, "Trash")
        out = io.StringIO()
        results = unsub.execute(self.conn, self.groups(), trash, Fake(), out)
        self.assertEqual(calls, [("post", "https://shop.com/new"), ("open", "https://shop.com/new"),
                                 ("mailto", "mailto:leave@blog.io")])
        self.assertEqual([r["trashed"] for r in results], [2, 1])
        self.assertIn("opened in browser instead", results[0]["status"])
        remaining = [m.subject for m in maildir.iter_messages([maildir.Folder("INBOX", self.inbox)])]
        self.assertEqual(sorted(remaining), ["meeting", "your receipt"])
        self.assertEqual(len(list((self.trash / "cur").iterdir())), 3)

        # Nothing new since unsubscribing
        self.assertEqual(unsub.check(self.conn, maildir.select(self.root)), [])
        # A list mail arriving past the grace period is flagged; the receipt-style mail is not
        later = format_datetime(datetime.now(timezone.utc) + timedelta(days=10))
        write_msg(self.inbox, {"From": "news@shop.com", "List-Id": "<news.shop.com>", "Date": later,
                               "Subject": "we miss you", "List-Unsubscribe": "<https://shop.com/x>"})
        write_msg(self.inbox, {"From": "news@shop.com", "Date": later, "Subject": "another receipt"})
        (o,) = unsub.check(self.conn, maildir.select(self.root), grace_days=7)
        self.assertEqual((o["group_key"], o["count"], o["subject"]), ("list:news.shop.com", 1, "we miss you"))
        self.assertIn("we miss you", unsub.render_check([o]))

    def test_run_dry_run_changes_nothing(self):
        out = io.StringIO()
        rc = unsub.run(self.conn, self.root, maildir.select(self.root), "Trash", dry_run=True,
                       picker=lambda gs: ("unsub", gs), confirm=lambda _: self.fail("asked to confirm"), out=out)
        self.assertEqual(rc, 0)
        self.assertIn("POST https://shop.com/new", out.getvalue())
        self.assertEqual(len(list((self.inbox / "cur").iterdir())), 5)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM unsubscribes").fetchone()[0], 0)

    def test_keep_list(self):
        self.assertEqual(unsub.normalize_key("News@Shop.com"), "from:news@shop.com")
        self.assertEqual(unsub.normalize_key("<news.shop.com>"), "list:news.shop.com")
        self.assertEqual(unsub.normalize_key("list:x.org"), "list:x.org")

        # CTRL-K in the picker keeps the group, then the picker reopens without it
        seen = []

        def picker(gs):
            seen.append([g.key for g in gs])
            if len(seen) == 1:
                return "keep", [g for g in gs if g.key == "list:news.shop.com"]
            return "unsub", []

        out = io.StringIO()
        rc = unsub.run(self.conn, self.root, maildir.select(self.root), "Trash", picker=picker, out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [["list:news.shop.com", "from:digest@blog.io"], ["from:digest@blog.io"]])
        self.assertEqual(unsub.kept_keys(self.conn), {"list:news.shop.com"})
        self.assertIn("Shop <news@shop.com>", unsub.render_kept(self.conn))
        self.assertEqual(len(list((self.inbox / "cur").iterdir())), 5)

        # Hidden on the next run unless --show-kept
        listed = io.StringIO()
        unsub.run(self.conn, self.root, maildir.select(self.root), "Trash", list_format="json", out=listed)
        self.assertEqual([g["key"] for g in json.loads(listed.getvalue())], ["from:digest@blog.io"])
        listed = io.StringIO()
        unsub.run(self.conn, self.root, maildir.select(self.root), "Trash", list_format="json", show_kept=True, out=listed)
        rows = {g["key"]: g for g in json.loads(listed.getvalue())}
        self.assertTrue(rows["list:news.shop.com"]["kept"])
        self.assertEqual((rows["list:news.shop.com"]["method"], rows["list:news.shop.com"]["count"]), ("one-click", 2))

        self.assertEqual(unsub.keep(self.conn, [("list:news.shop.com", None)]), 0)
        self.assertEqual(unsub.unkeep(self.conn, ["list:news.shop.com", "list:nope"]), 1)
        self.assertEqual(unsub.kept_keys(self.conn), set())

    def test_check_ignores_kept(self):
        self.conn.execute("INSERT INTO unsubscribes (group_key, method, unsubscribed_at) VALUES ('list:news.shop.com', 'web', 0)")
        self.assertEqual([o["group_key"] for o in unsub.check(self.conn, maildir.select(self.root))], ["list:news.shop.com"])
        unsub.keep(self.conn, [("list:news.shop.com", None)])
        self.assertEqual(unsub.check(self.conn, maildir.select(self.root)), [])

    def test_cli_scans_inbox_by_default(self):
        archive = make_folder(self.root, "Archive")
        write_msg(archive, {"From": "old@list.net", "List-Id": "<old.list.net>", "Subject": "x",
                            "List-Unsubscribe": "<https://list.net/u>"})
        db_path = self.root.parent / (self.root.name + ".db")
        self.addCleanup(lambda: db_path.unlink(missing_ok=True))

        def keys(*extra):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["--maildir", str(self.root), "--db", str(db_path), "unsub", "--list", "--format", "json", *extra])
            self.assertEqual(rc, 0)
            return {g["key"] for g in json.loads(buf.getvalue())}

        self.assertNotIn("list:old.list.net", keys())
        self.assertIn("list:old.list.net", keys("-A"))
        self.assertEqual(keys("-f", "Archive"), {"list:old.list.net"})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--db", str(db_path), "unsub", "keep", "old@list.net"]), 0)
        self.assertNotIn("from:old@list.net", keys("-A"))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--maildir", str(self.root), "--db", str(db_path), "unsub", "check", "x"]), 2)

    def test_select(self):
        calls = []

        class Fake(unsub.Actions):
            def post(self, url):
                calls.append(("post", url))
                return True, "HTTP 200"

        asked = []

        def run(*keys, **kw):
            out, err = io.StringIO(), io.StringIO()
            rc = unsub.run(self.conn, self.root, maildir.select(self.root), "Trash", select=list(keys),
                           picker=lambda gs: self.fail("picker opened"), actions=Fake(), out=out, err=err,
                           confirm=lambda prompt: asked.append(prompt) or False, **kw)
            return rc, out.getvalue(), err.getvalue()

        # Any bad key fails the whole run before anything happens
        unsub.keep(self.conn, [("from:digest@blog.io", None)])
        rc, _, err = run("news.shop.com", "digest@blog.io", "list:club.org", "list:nope", yes=True)
        self.assertEqual(rc, 2)
        self.assertIn("from:digest@blog.io: on the keep list", err)
        self.assertIn("list:club.org: no unsubscribe link", err)
        self.assertIn("list:nope: no list mail", err)
        self.assertEqual(calls, [])

        # Without --yes it still asks (declined here)
        rc, out, _ = run("news.shop.com")
        self.assertEqual((rc, calls, len(asked)), (1, [], 1))

        rc, out, _ = run("news.shop.com", "list:news.shop.com", dry_run=True)
        self.assertEqual((rc, out.count("POST https://shop.com/new")), (0, 1))

        rc, out, _ = run("news.shop.com", yes=True)
        self.assertEqual((rc, calls, len(asked)), (0, [("post", "https://shop.com/new")], 1))
        self.assertIn("one-click HTTP 200; 2 trashed", out)
        self.assertEqual(len(list((self.trash / "cur").iterdir())), 2)

        # --all lets a link-less group be trashed by key
        rc, out, _ = run("list:club.org", yes=True, include_all=True)
        self.assertEqual(rc, 0)
        self.assertIn("no unsubscribe link; 1 trashed", out)

    def test_selection_parse(self):
        self.assertEqual(unsub._parse_selection("1 3-4,2 9", 4), [0, 2, 3, 1])

    def test_senders(self):
        stats = senders.collect(maildir.iter_messages(maildir.select(self.root)))
        by_key = {s.key: s for s in stats}
        self.assertEqual((by_key["news@shop.com"].count, by_key["news@shop.com"].unsub,
                          by_key["news@shop.com"].one_click), (3, 2, 1))
        doms = {s.key: s.count for s in senders.collect(maildir.iter_messages(maildir.select(self.root)), "domain")}
        self.assertEqual(doms, {"shop.com": 3, "blog.io": 1, "club.org": 1})
        since = datetime(2026, 3, 1, tzinfo=timezone.utc)
        recent = senders.collect(maildir.iter_messages(maildir.select(self.root)), since=since)
        self.assertEqual(sum(s.count for s in recent), 4)
        text = senders.render(stats, top=2)
        self.assertIn("news@shop.com", text)
        self.assertIn("3 senders, 5 messages", text)


if __name__ == "__main__":
    unittest.main()
