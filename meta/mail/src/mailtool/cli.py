"""mailtool: DMARC reports, sender stats and bulk unsubscribe for a local Maildir."""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import db, dmarc, maildir, senders, unsub
from .config import Config, default_db, default_maildir
from .util import notify, parse_age


def _folders(cfg: Config, names: list[str] | None, exclude=()) -> list[maildir.Folder]:
    return maildir.select(cfg.maildir, names, exclude)


def cmd_dmarc_ingest(cfg: Config, args) -> int:
    conn = db.connect(cfg.db)
    if args.files:
        result = dmarc.ingest_files(conn, [Path(f) for f in args.files])
    else:
        target = (args.file_to or cfg.dmarc_folder) if args.file_to is not None else None
        file_to = maildir.resolve(cfg.maildir, target, create=True) if target else None
        folders = _folders(cfg, args.folder, exclude=[cfg.dmarc_folder, target or ""])
        result = dmarc.ingest_maildir(conn, folders, file_to)
    for err in result.errors:
        print(f"warning: {err}", file=sys.stderr)
    print(result.summary())
    if args.notify and result.failures:
        n = sum(c for _, c in result.failures)
        notify(f"DMARC: {n} failing message(s)", dmarc.failures_summary(result), urgency="critical")
    return 0


def cmd_dmarc_report(cfg: Config, args) -> int:
    conn = db.connect(cfg.db)
    dmarc.report(conn, args.days, args.domain, args.failures, args.format, resolve=not args.no_rdns)
    return 0


def cmd_senders(cfg: Config, args) -> int:
    since = datetime.now(timezone.utc) - parse_age(args.since) if args.since else None
    stats = senders.collect(maildir.iter_messages(_folders(cfg, args.folder)), args.group, since)
    print(senders.render(stats, args.by, args.top))
    return 0


def cmd_unsub(cfg: Config, args) -> int:
    conn = db.connect(cfg.db)
    folders = _folders(cfg, args.folder)
    if args.action == "check":
        offenders = unsub.check(conn, folders, args.grace)
        print(unsub.render_check(offenders))
        if args.notify and offenders:
            notify(
                f"{len(offenders)} sender(s) ignored an unsubscribe",
                ", ".join(o["sender"] or o["group_key"] for o in offenders[:3]),
            )
        return 0
    return unsub.run(
        conn, cfg.maildir, folders, cfg.trash,
        dry_run=args.dry_run, no_trash=args.no_trash, include_all=args.all,
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mailtool", description=__doc__)
    p.add_argument("--maildir", type=Path, help="Maildir root (env MAILTOOL_MAILDIR, default ~/Mail)")
    p.add_argument("--db", type=Path, help="state database (env MAILTOOL_DB, default $XDG_DATA_HOME/mailtool/mailtool.db)")
    p.add_argument("--trash", default="Trash", help="Trash folder name (default Trash)")
    p.add_argument("--dmarc-folder", default="DMARC", help="where filed DMARC reports live (default DMARC)")
    sub = p.add_subparsers(dest="command", required=True)

    def folder_opt(sp):
        sp.add_argument("-f", "--folder", action="append",
                        help="folder to scan (repeatable; default all but Trash/Junk/Sent/Drafts)")

    d = sub.add_parser("dmarc", help="DMARC aggregate reports")
    dsub = d.add_subparsers(dest="dmarc_command", required=True)
    di = dsub.add_parser("ingest", help="import reports from the Maildir or from files")
    folder_opt(di)
    di.add_argument("--file-to", nargs="?", const="", metavar="FOLDER",
                    help="move ingested report emails to FOLDER (default --dmarc-folder; created if missing)")
    di.add_argument("--notify", action="store_true", help="notify-send when new reports contain failures")
    di.add_argument("files", nargs="*", help="report files (.xml, .xml.gz, .zip) instead of the Maildir")
    di.set_defaults(func=cmd_dmarc_ingest)

    dr = dsub.add_parser("report", help="summarise ingested reports")
    dr.add_argument("--days", type=int, default=30)
    dr.add_argument("--domain")
    dr.add_argument("--failures", action="store_true", help="only sources failing DMARC")
    dr.add_argument("--format", choices=["table", "json", "csv"], default="table")
    dr.add_argument("--no-rdns", action="store_true", help="skip reverse DNS lookups")
    dr.set_defaults(func=cmd_dmarc_report)

    s = sub.add_parser("senders", help="top senders by message count or size")
    folder_opt(s)
    s.add_argument("--by", choices=["count", "size"], default="count")
    s.add_argument("--group", choices=["address", "domain"], default="address")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--since", help="only mail newer than this (90d, 12w, 6m, 1y)")
    s.set_defaults(func=cmd_senders)

    u = sub.add_parser("unsub", help="bulk unsubscribe (run) or find senders ignoring it (check)")
    u.add_argument("action", nargs="?", choices=["run", "check"], default="run")
    folder_opt(u)
    u.add_argument("--dry-run", action="store_true", help="show what would happen, do nothing")
    u.add_argument("--no-trash", action="store_true", help="unsubscribe but keep the messages")
    u.add_argument("--all", action="store_true", help="also list groups without an unsubscribe link (trash only)")
    u.add_argument("--grace", type=int, default=7, help="check: days to allow after unsubscribing (default 7)")
    u.add_argument("--notify", action="store_true", help="check: notify-send when offenders are found")
    u.set_defaults(func=cmd_unsub)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config(
        maildir=(args.maildir or default_maildir()).expanduser(),
        db=(args.db or default_db()).expanduser(),
        trash=args.trash,
        dmarc_folder=args.dmarc_folder,
    )
    try:
        return args.func(cfg, args)
    except maildir.FolderError as e:
        print(f"mailtool: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
