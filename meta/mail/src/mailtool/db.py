"""SQLite state: DMARC reports, rDNS cache, unsubscribe history, kept senders."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id          INTEGER PRIMARY KEY,
    org         TEXT NOT NULL,
    report_id   TEXT NOT NULL,
    email       TEXT,
    date_begin  INTEGER,
    date_end    INTEGER,
    domain      TEXT,
    p           TEXT,
    sp          TEXT,
    pct         INTEGER,
    adkim       TEXT,
    aspf        TEXT,
    source      TEXT,
    ingested_at INTEGER,
    UNIQUE (org, report_id)
);
CREATE TABLE IF NOT EXISTS records (
    id            INTEGER PRIMARY KEY,
    report_fk     INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    source_ip     TEXT,
    count         INTEGER,
    disposition   TEXT,
    dkim_eval     TEXT,
    spf_eval      TEXT,
    header_from   TEXT,
    envelope_from TEXT,
    dkim_json     TEXT,
    spf_json      TEXT
);
CREATE INDEX IF NOT EXISTS records_report ON records(report_fk);
CREATE TABLE IF NOT EXISTS rdns (
    ip           TEXT PRIMARY KEY,
    name         TEXT,
    looked_up_at INTEGER
);
CREATE TABLE IF NOT EXISTS unsubscribes (
    id              INTEGER PRIMARY KEY,
    group_key       TEXT NOT NULL,
    list_id         TEXT,
    from_addrs      TEXT,
    method          TEXT,
    uri             TEXT,
    status          TEXT,
    unsubscribed_at INTEGER,
    trashed         INTEGER
);
CREATE INDEX IF NOT EXISTS unsubscribes_key ON unsubscribes(group_key);
CREATE TABLE IF NOT EXISTS kept (
    group_key TEXT PRIMARY KEY,
    label     TEXT,
    kept_at   INTEGER
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
