"""DMARC aggregate reports (RFC 7489 appendix C, DMARCbis): ingest and analyse."""

import csv
import email.parser
import email.policy
import gzip
import io
import json
import re
import socket
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import maildir
from .util import decode, table

MAX_XML = 50 * 1024 * 1024  # decompressed cap per report (zip/gzip bombs)
SUBJECT_HINT = re.compile(r"report.?domain|dmarc", re.I)
REPORT_TYPES = frozenset(
    {
        "application/gzip",
        "application/x-gzip",
        "application/zip",
        "application/x-zip",
        "application/x-zip-compressed",
        "application/xml",
        "text/xml",
    }
)
REPORT_EXTS = (".xml", ".gz", ".zip")
RDNS_MAX_AGE = 30 * 86400


class ReportError(Exception):
    pass


@dataclass
class Record:
    source_ip: str | None
    count: int
    disposition: str | None
    dkim_eval: str | None
    spf_eval: str | None
    header_from: str | None
    envelope_from: str | None
    dkim: list[dict] = field(default_factory=list)
    spf: list[dict] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.dkim_eval != "pass" and self.spf_eval != "pass"


@dataclass
class Report:
    org: str
    email: str | None
    report_id: str
    date_begin: int
    date_end: int
    domain: str | None
    p: str | None
    sp: str | None
    pct: int | None
    adkim: str | None
    aspf: str | None
    records: list[Record]


# ── Parsing ──────────────────────────────────────────────────────────────────


def _read_capped(fh) -> bytes:
    data = fh.read(MAX_XML + 1)
    if len(data) > MAX_XML:
        raise ReportError(f"report larger than {MAX_XML} bytes decompressed")
    return data


def decompress(data: bytes) -> list[bytes]:
    """Return the XML document(s) inside a gzip, zip or plain XML payload."""
    if data[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
            return [_read_capped(gz)]
    if data[:4] == b"PK\x03\x04":
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir() or not info.filename.lower().endswith(".xml"):
                    continue
                with zf.open(info) as fh:
                    out.append(_read_capped(fh))
        if not out:
            raise ReportError("zip contains no .xml file")
        return out
    if data.lstrip()[:1] == b"<":
        if len(data) > MAX_XML:
            raise ReportError(f"report larger than {MAX_XML} bytes")
        return [data]
    raise ReportError("not gzip, zip or XML")


def _text(el, path: str, default=None):
    if el is None:
        return default
    found = el.find(path)
    if found is None or found.text is None:
        return default
    return found.text.strip() or default


def _int(value, default=0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def parse(xml: bytes) -> Report:
    # No DTDs in DMARC reports; refusing them rules out entity expansion.
    if re.search(rb"<!DOCTYPE|<!ENTITY", xml, re.I):
        raise ReportError("DOCTYPE/ENTITY not allowed in a DMARC report")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ReportError(f"XML parse error: {e}") from e
    for el in root.iter():  # DMARCbis adds a namespace; match on local names
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    if root.tag != "feedback":
        raise ReportError(f"root element is <{root.tag}>, not <feedback>")

    meta = root.find("report_metadata")
    pol = root.find("policy_published")
    org = _text(meta, "org_name")
    report_id = _text(meta, "report_id")
    if not org or not report_id:
        raise ReportError("missing org_name or report_id")

    records = []
    for rec in root.findall("record"):
        row = rec.find("row")
        pe = row.find("policy_evaluated") if row is not None else None
        records.append(
            Record(
                source_ip=_text(row, "source_ip"),
                count=_int(_text(row, "count")),
                disposition=_text(pe, "disposition"),
                dkim_eval=_text(pe, "dkim"),
                spf_eval=_text(pe, "spf"),
                header_from=_text(rec, "identifiers/header_from"),
                envelope_from=_text(rec, "identifiers/envelope_from"),
                dkim=[
                    {k: _text(d, k) for k in ("domain", "selector", "result")}
                    for d in rec.findall("auth_results/dkim")
                ],
                spf=[
                    {k: _text(s, k) for k in ("domain", "scope", "result")}
                    for s in rec.findall("auth_results/spf")
                ],
            )
        )

    pct = _text(pol, "pct")
    return Report(
        org=org,
        email=_text(meta, "email"),
        report_id=report_id,
        date_begin=_int(_text(meta, "date_range/begin")),
        date_end=_int(_text(meta, "date_range/end")),
        domain=_text(pol, "domain"),
        p=_text(pol, "p"),
        sp=_text(pol, "sp"),
        pct=_int(pct) if pct is not None else None,
        adkim=_text(pol, "adkim"),
        aspf=_text(pol, "aspf"),
        records=records,
    )


def reports_from_bytes(data: bytes) -> list[Report]:
    return [parse(x) for x in decompress(data)]


def attachments(raw: bytes) -> list[tuple[str, bytes]]:
    """Report-looking parts of a message (by filename or MIME type)."""
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw)
    out = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename() or ""
        if name.lower().endswith(REPORT_EXTS) or part.get_content_type() in REPORT_TYPES:
            payload = part.get_payload(decode=True)
            if payload:
                out.append((name, payload))
    return out


# ── Storage / ingest ─────────────────────────────────────────────────────────


def store(conn: sqlite3.Connection, rep: Report, source: str) -> bool:
    """Insert a report; False if (org, report_id) was already ingested."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO reports
           (org, report_id, email, date_begin, date_end, domain, p, sp, pct, adkim, aspf, source, ingested_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            rep.org,
            rep.report_id,
            rep.email,
            rep.date_begin,
            rep.date_end,
            rep.domain,
            rep.p,
            rep.sp,
            rep.pct,
            rep.adkim,
            rep.aspf,
            source,
            int(time.time()),
        ),
    )
    if cur.rowcount == 0:
        return False
    conn.executemany(
        """INSERT INTO records
           (report_fk, source_ip, count, disposition, dkim_eval, spf_eval,
            header_from, envelope_from, dkim_json, spf_json)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [
            (
                cur.lastrowid,
                r.source_ip,
                r.count,
                r.disposition,
                r.dkim_eval,
                r.spf_eval,
                r.header_from,
                r.envelope_from,
                json.dumps(r.dkim),
                json.dumps(r.spf),
            )
            for r in rep.records
        ],
    )
    return True


@dataclass
class IngestResult:
    new: int = 0
    duplicate: int = 0
    moved: int = 0
    errors: list[str] = field(default_factory=list)
    failures: list[tuple[str, int]] = field(default_factory=list)  # (source_ip, count)

    def summary(self) -> str:
        s = f"{self.new} new report(s), {self.duplicate} already ingested"
        if self.moved:
            s += f", {self.moved} message(s) filed"
        if self.failures:
            s += f", {sum(c for _, c in self.failures)} new failing message(s)"
        return s


def _ingest_bytes(conn, data: bytes, source: str, result: IngestResult) -> bool:
    try:
        reports = reports_from_bytes(data)
    except (ReportError, zipfile.BadZipFile, OSError, EOFError) as e:
        result.errors.append(f"{source}: {e}")
        return False
    for rep in reports:
        if store(conn, rep, source):
            result.new += 1
            result.failures += [(r.source_ip or "?", r.count) for r in rep.records if r.failed]
        else:
            result.duplicate += 1
    return bool(reports)


def ingest_files(conn, paths: list[Path]) -> IngestResult:
    result = IngestResult()
    for p in paths:
        _ingest_bytes(conn, Path(p).read_bytes(), Path(p).name, result)
    conn.commit()
    return result


def ingest_maildir(conn, folders: list[maildir.Folder], file_to: maildir.Folder | None) -> IngestResult:
    result = IngestResult()
    for msg in maildir.iter_messages(folders):
        subject = decode(msg.headers.get("Subject"))
        if not (SUBJECT_HINT.search(subject) or msg.headers.get_content_type() in REPORT_TYPES):
            continue
        try:
            raw = msg.path.read_bytes()
        except OSError:
            continue
        parsed = False
        for name, data in attachments(raw):
            parsed |= _ingest_bytes(conn, data, f"{msg.folder.name}/{name or msg.path.name}", result)
        conn.commit()
        if parsed and file_to is not None and msg.folder != file_to:
            maildir.move(msg.path, file_to)
            result.moved += 1
    return result


# ── Analysis ─────────────────────────────────────────────────────────────────

_STATUS_ORDER = {"fail": 0, "partial": 1, "pass": 2}


def classify(row: dict) -> tuple[str, str]:
    dkim = row["dkim_eval"] == "pass"
    spf = row["spf_eval"] == "pass"
    if dkim and spf:
        return "pass", "aligned"
    if dkim:
        return "partial", "dkim-only (spf not aligned)"
    notes = []
    if row.get("unsigned"):
        notes.append("no dkim signature")
    elif row.get("dkim_temperror"):
        notes.append("dkim temperror")
    if spf:
        return "partial", "spf-only" + (f" ({', '.join(notes)})" if notes else "")
    env = row.get("envelope_from") or ""
    if env and env.lower() != (row.get("header_from") or "").lower():
        notes.insert(0, f"envelope {env}")
    return "fail", "FAIL" + (f": {', '.join(notes)}" if notes else "")


def _window(days: int, now: float | None) -> int:
    return int((now or time.time()) - days * 86400)


def source_rows(conn, days: int, domain: str | None = None, now: float | None = None) -> list[dict]:
    rows = conn.execute(
        """SELECT rec.source_ip AS source_ip, rec.dkim_eval AS dkim_eval, rec.spf_eval AS spf_eval,
                  COALESCE(rec.envelope_from, '') AS envelope_from, rec.header_from AS header_from,
                  SUM(rec.count) AS messages, GROUP_CONCAT(DISTINCT rp.org) AS reporters,
                  MAX(rec.dkim_json LIKE '%temperror%') AS dkim_temperror,
                  MAX(rec.dkim_json = '[]') AS unsigned,
                  MAX(rp.date_end) AS last_seen
           FROM records rec JOIN reports rp ON rp.id = rec.report_fk
           WHERE rp.date_end >= ? AND (? IS NULL OR rp.domain = ?)
           GROUP BY 1, 2, 3, 4, 5""",
        (_window(days, now), domain, domain),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["status"], d["hint"] = classify(d)
        out.append(d)
    out.sort(key=lambda d: (_STATUS_ORDER[d["status"]], -d["messages"], d["source_ip"] or ""))
    return out


def reporter_rows(conn, days: int, domain: str | None = None, now: float | None = None) -> list[dict]:
    rows = conn.execute(
        """SELECT rp.org AS org, COUNT(DISTINCT rp.id) AS reports, SUM(rec.count) AS messages,
                  SUM(CASE WHEN rec.dkim_eval = 'pass' THEN rec.count ELSE 0 END) AS dkim_pass,
                  SUM(CASE WHEN rec.spf_eval = 'pass' THEN rec.count ELSE 0 END) AS spf_pass,
                  SUM(CASE WHEN rec.dkim_eval = 'pass' OR rec.spf_eval = 'pass'
                           THEN rec.count ELSE 0 END) AS dmarc_pass
           FROM reports rp JOIN records rec ON rp.id = rec.report_fk
           WHERE rp.date_end >= ? AND (? IS NULL OR rp.domain = ?)
           GROUP BY rp.org ORDER BY messages DESC""",
        (_window(days, now), domain, domain),
    ).fetchall()
    return [dict(r) for r in rows]


def policy_rows(conn, days: int, domain: str | None = None, now: float | None = None) -> list[dict]:
    """Latest published policy per domain, the data span, and advice."""
    since = _window(days, now)
    rows = [
        dict(r)
        for r in conn.execute(
            """SELECT domain, p, sp, pct, MAX(date_end) AS latest, MIN(date_begin) AS earliest
               FROM reports WHERE date_end >= ? AND (? IS NULL OR domain = ?)
               GROUP BY domain ORDER BY domain""",
            (since, domain, domain),
        )
    ]
    for r in rows:
        fails = sum(s["messages"] for s in source_rows(conn, days, r["domain"], now) if s["status"] == "fail")
        span = max(0, (r["latest"] - r["earliest"]) // 86400)
        r["failing_messages"] = fails
        r["span_days"] = span
        if fails:
            r["advice"] = f"{fails} message(s) fail DMARC; fix those sources before tightening p"
        elif r["p"] == "none" and span >= 14:
            r["advice"] = f"no failures across {span} days of reports: consider p=quarantine"
        elif r["p"] == "quarantine" and span >= 30:
            r["advice"] = f"no failures across {span} days of reports: consider p=reject"
        elif r["p"] in ("none", "quarantine"):
            r["advice"] = f"only {span} day(s) of reports so far; keep collecting"
        else:
            r["advice"] = "ok"
    return rows


def _lookup(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, UnicodeError):
        return ""


def rdns(conn, ips: list[str]) -> dict[str, str]:
    ips = sorted({ip for ip in ips if ip})
    fresh_after = int(time.time()) - RDNS_MAX_AGE
    names = {}
    for ip in ips:
        row = conn.execute("SELECT name, looked_up_at FROM rdns WHERE ip = ?", (ip,)).fetchone()
        if row and row["looked_up_at"] >= fresh_after:
            names[ip] = row["name"]
    stale = [ip for ip in ips if ip not in names]
    if stale:
        with ThreadPoolExecutor(max_workers=16) as ex:
            looked_up = dict(zip(stale, ex.map(_lookup, stale)))
        now = int(time.time())
        conn.executemany(
            "INSERT OR REPLACE INTO rdns (ip, name, looked_up_at) VALUES (?,?,?)",
            [(ip, name, now) for ip, name in looked_up.items()],
        )
        conn.commit()
        names.update(looked_up)
    return names


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def report(
    conn,
    days: int = 30,
    domain: str | None = None,
    failures_only: bool = False,
    fmt: str = "table",
    resolve: bool = True,
    out=sys.stdout,
    now: float | None = None,
) -> None:
    sources = source_rows(conn, days, domain, now)
    if failures_only:
        sources = [s for s in sources if s["status"] == "fail"]
    names = rdns(conn, [s["source_ip"] for s in sources]) if resolve else {}
    for s in sources:
        s["rdns"] = names.get(s["source_ip"], "")
    reporters = reporter_rows(conn, days, domain, now)
    policies = policy_rows(conn, days, domain, now)

    if fmt == "json":
        json.dump({"policy": policies, "reporters": reporters, "sources": sources}, out, indent=2)
        out.write("\n")
        return
    if fmt == "csv":
        cols = ["status", "source_ip", "rdns", "messages", "dkim_eval", "spf_eval",
                "header_from", "envelope_from", "reporters", "hint", "last_seen"]
        w = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(sources)
        return

    if not policies:
        out.write(f"No DMARC reports in the last {days} days.\n")
        return
    out.write(f"DMARC, last {days} days\n\n")
    out.write(
        table(
            [[p["domain"], f"p={p['p']} sp={p['sp'] or '-'} pct={p['pct'] if p['pct'] is not None else '-'}", p["advice"]]
             for p in policies],
            ["domain", "policy", "advice"],
            max_width=80,
        )
    )
    out.write("\n\n")
    out.write(
        table(
            [[r["org"], r["reports"], r["messages"], _pct(r["dmarc_pass"], r["messages"]),
              _pct(r["dkim_pass"], r["messages"]), _pct(r["spf_pass"], r["messages"])]
             for r in reporters],
            ["reporter", "reports", "msgs", "dmarc", "dkim", "spf"],
        )
    )
    out.write("\n\n")
    out.write(
        table(
            [[s["source_ip"], s["rdns"], s["messages"], s["dkim_eval"], s["spf_eval"],
              s["envelope_from"], s["reporters"], s["hint"]]
             for s in sources],
            ["source", "rdns", "msgs", "dkim", "spf", "envelope", "reporters", "hint"],
        )
    )
    out.write("\n")


def failures_summary(result: IngestResult) -> str:
    by_ip: dict[str, int] = {}
    for ip, n in result.failures:
        by_ip[ip] = by_ip.get(ip, 0) + n
    top = sorted(by_ip.items(), key=lambda kv: -kv[1])[:3]
    return ", ".join(f"{ip} ×{n}" for ip, n in top)

