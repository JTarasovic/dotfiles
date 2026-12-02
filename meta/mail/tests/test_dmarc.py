import gzip
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import FIXTURES, make_folder, write_msg

from mailtool import db, dmarc, maildir

NOW = 1795996799 + 86400  # a day after the fixtures' report window


def load(name):
    return dmarc.reports_from_bytes((FIXTURES / name).read_bytes())


class ParseTest(unittest.TestCase):
    def test_comcast_gzip(self):
        (rep,) = load("comcast.xml.gz")
        self.assertEqual(rep.org, "comcast.net")
        self.assertEqual(rep.domain, "example.com")
        self.assertEqual((rep.p, rep.sp, rep.pct), ("none", "none", 100))
        self.assertEqual(len(rep.records), 5)
        self.assertEqual(sum(r.count for r in rep.records), 6)
        r = rep.records[0]
        self.assertEqual(r.envelope_from, "gmail.com")
        self.assertEqual((r.dkim_eval, r.spf_eval), ("fail", "fail"))
        self.assertTrue(r.failed)
        self.assertEqual(r.dkim, [])

    def test_yahoo_temperror(self):
        (rep,) = load("yahoo.xml.gz")
        self.assertIsNone(rep.sp)
        (r,) = rep.records
        self.assertIsNone(r.envelope_from)
        self.assertEqual(r.dkim[0]["result"], "temperror")
        self.assertEqual(r.dkim[0]["selector"], "selector2")

    def test_google_zip(self):
        (rep,) = load("google.zip")
        self.assertEqual(rep.org, "google.com")
        self.assertEqual([r.source_ip for r in rep.records], ["2a0c:5a00:149::25", "2a0c:5a00:149::26"])
        self.assertFalse(any(r.failed for r in rep.records))

    def test_rejects_doctype(self):
        xml = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><feedback/>'
        with self.assertRaises(dmarc.ReportError):
            dmarc.parse(xml)

    def test_namespaced(self):
        xml = b"""<feedback xmlns="urn:ietf:params:xml:ns:dmarc-2.0">
          <report_metadata><org_name>x.org</org_name><report_id>1</report_id></report_metadata>
          <policy_published><domain>d.com</domain><p>reject</p></policy_published>
          <record><row><source_ip>1.2.3.4</source_ip><count>3</count>
            <policy_evaluated><dkim>pass</dkim><spf>fail</spf></policy_evaluated></row>
            <identifiers><header_from>d.com</header_from></identifiers></record>
        </feedback>"""
        rep = dmarc.parse(xml)
        self.assertEqual((rep.org, rep.p, rep.records[0].count), ("x.org", "reject", 3))

    def test_plain_xml_and_bad_input(self):
        xml = gzip.decompress((FIXTURES / "yahoo.xml.gz").read_bytes())
        self.assertEqual(dmarc.reports_from_bytes(xml)[0].org, "Yahoo")
        with self.assertRaises(dmarc.ReportError):
            dmarc.decompress(b"hello")

    def test_size_cap(self):
        big = gzip.compress(b"<feedback>" + b" " * 1000 + b"</feedback>")
        with mock.patch.object(dmarc, "MAX_XML", 100):
            with self.assertRaises(dmarc.ReportError):
                dmarc.decompress(big)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("r.xml", b" " * 1000)
        with mock.patch.object(dmarc, "MAX_XML", 100):
            with self.assertRaises(dmarc.ReportError):
                dmarc.decompress(buf.getvalue())


class StoreReportTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)

    def test_idempotent(self):
        paths = sorted(FIXTURES.iterdir())
        first = dmarc.ingest_files(self.conn, paths)
        self.assertEqual((first.new, first.duplicate), (3, 0))
        self.assertEqual(sum(n for _, n in first.failures), 6)
        again = dmarc.ingest_files(self.conn, paths)
        self.assertEqual((again.new, again.duplicate, again.failures), (0, 3, []))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0], 8)

    def test_report_sorts_failures_first(self):
        dmarc.ingest_files(self.conn, sorted(FIXTURES.iterdir()))
        rows = dmarc.source_rows(self.conn, 30, now=NOW)
        self.assertEqual(rows[0]["status"], "fail")
        self.assertEqual(rows[0]["messages"], 2)  # 209.85.128.172 sent 2
        self.assertIn("envelope gmail.com", rows[0]["hint"])
        self.assertIn("no dkim signature", rows[0]["hint"])
        yahoo = next(r for r in rows if r["source_ip"] == "185.226.149.38")
        self.assertEqual(yahoo["hint"], "aligned")
        self.assertEqual([r["status"] for r in rows][-3:], ["pass"] * 3)

        reporters = {r["org"]: r for r in dmarc.reporter_rows(self.conn, 30, now=NOW)}
        self.assertEqual(reporters["comcast.net"]["dmarc_pass"], 0)
        self.assertEqual(reporters["google.com"]["dmarc_pass"], 2)

        (pol,) = dmarc.policy_rows(self.conn, 30, now=NOW)
        self.assertEqual(pol["failing_messages"], 6)
        self.assertIn("fix those sources", pol["advice"])

    def test_report_formats(self):
        dmarc.ingest_files(self.conn, sorted(FIXTURES.iterdir()))
        out = io.StringIO()
        dmarc.report(self.conn, 30, fmt="json", resolve=False, out=out, now=NOW)
        data = json.loads(out.getvalue())
        self.assertEqual(len(data["sources"]), 8)
        out = io.StringIO()
        dmarc.report(self.conn, 30, failures_only=True, resolve=False, out=out, now=NOW)
        self.assertIn("209.85.128.172", out.getvalue())
        self.assertNotIn("185.226.149.38", out.getvalue())

    def test_classify_spf_only_temperror(self):
        status, hint = dmarc.classify({"dkim_eval": "fail", "spf_eval": "pass", "dkim_temperror": 1})
        self.assertEqual((status, hint), ("partial", "spf-only (dkim temperror)"))


class IngestMaildirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.inbox = make_folder(self.root, "INBOX")
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)

    def tearDown(self):
        self._tmp.cleanup()

    def test_ingest_and_file(self):
        gz = (FIXTURES / "comcast.xml.gz").read_bytes()
        write_msg(self.inbox, {"From": "dmarc@comcast.net", "Subject": "Report Domain: example.com"},
                  attachment=("report.xml.gz", gz, "application/gzip"), uid=7)
        write_msg(self.inbox, {"From": "friend@x.com", "Subject": "lunch?"})
        write_msg(self.inbox, {"From": "x@y.com", "Subject": "DMARC question"},
                  attachment=("notes.zip", b"PK\x03\x04garbage", "application/zip"))
        dest = maildir.resolve(self.root, "DMARC", create=True)
        folders = maildir.select(self.root, exclude=["DMARC"])
        res = dmarc.ingest_maildir(self.conn, folders, dest)
        self.assertEqual((res.new, res.moved), (1, 1))
        self.assertEqual(len(res.errors), 1)  # the bogus zip, left in place
        self.assertEqual(len(list((dest.path / "cur").iterdir())), 1)
        self.assertEqual(len(list((self.inbox / "cur").iterdir())), 2)
        again = dmarc.ingest_maildir(self.conn, maildir.select(self.root, exclude=["DMARC"]), dest)
        self.assertEqual((again.new, again.moved), (0, 0))


if __name__ == "__main__":
    unittest.main()
