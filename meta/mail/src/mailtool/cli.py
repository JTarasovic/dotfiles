"""mailtool: DMARC reports, sender stats and bulk unsubscribe for a local Maildir."""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import backup, db, dmarc, maildir, senders, unsub
from .config import Config, default_backup_dir, default_db, default_maildir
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
    if args.action in ("keep", "unkeep", "kept"):
        return _unsub_keep_list(conn, args)
    if args.keys:
        print(f"mailtool: unsub {args.action} takes no arguments: {' '.join(args.keys)}", file=sys.stderr)
        return 2
    if args.select and args.list:
        print("mailtool: --select and --list don't mix", file=sys.stderr)
        return 2
    if args.action == "check":
        folders = _folders(cfg, args.folder)
        offenders = unsub.check(conn, folders, args.grace)
        print(unsub.render_check(offenders))
        if args.notify and offenders:
            notify(
                f"{len(offenders)} sender(s) ignored an unsubscribe",
                ", ".join(o["sender"] or o["group_key"] for o in offenders[:3]),
            )
        return 0
    # Archived mail has already been dealt with, so `run` looks at INBOX unless told otherwise.
    names = args.folder or (None if args.all_folders else ["INBOX"])
    return unsub.run(
        conn, cfg.maildir, _folders(cfg, names), cfg.trash,
        dry_run=args.dry_run, no_trash=args.no_trash, include_all=args.all,
        show_kept=args.show_kept, list_format=args.format if args.list else None,
        select=args.select, yes=args.yes,
    )


def _unsub_keep_list(conn, args) -> int:
    if args.action == "kept":
        print(unsub.render_kept(conn))
        return 0
    if not args.keys:
        print(f"mailtool: unsub {args.action} needs at least one group key (list:<id>, from:<addr>)", file=sys.stderr)
        return 2
    keys = [unsub.normalize_key(k) for k in args.keys]
    if args.action == "keep":
        n = unsub.keep(conn, [(k, None) for k in keys])
        print(f"kept {n} new, {len(keys) - n} already kept")
    else:
        n = unsub.unkeep(conn, keys)
        print(f"removed {n} of {len(keys)} from the keep list")
    return 0


def cmd_backup(cfg: Config, args) -> int:
    dest = (args.dest or default_backup_dir()).expanduser()
    try:
        path, pruned = backup.snapshot(cfg.db, dest, args.keep)
    except FileNotFoundError as e:
        print(f"mailtool: {e}", file=sys.stderr)
        return 1
    print(f"wrote {path}" + (f"; pruned {len(pruned)} old snapshot(s)" if pruned else ""))
    return 0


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

    u = sub.add_parser(
        "unsub", help="bulk unsubscribe (run), find senders ignoring it (check), manage the keep list",
        description="run: pick list mail to unsubscribe from (INBOX by default). check: senders still mailing "
                    "after you unsubscribed. keep/unkeep KEY...: hide groups (list:<id> or from:<addr>) from "
                    "run and check. kept: show the keep list.",
    )
    u.add_argument("action", nargs="?", choices=["run", "check", "keep", "unkeep", "kept"], default="run")
    u.add_argument("keys", nargs="*", help="keep/unkeep: group keys, e.g. list:news.shop.com or from:a@b.com")
    u.add_argument("-f", "--folder", action="append",
                   help="folder to scan (repeatable; run: default INBOX; check: all but Trash/Junk/Sent/Drafts)")
    u.add_argument("-A", "--all-folders", action="store_true", help="run: scan every folder, not just INBOX")
    u.add_argument("--dry-run", action="store_true", help="show what would happen, do nothing")
    u.add_argument("--no-trash", action="store_true", help="unsubscribe but keep the messages")
    u.add_argument("--all", action="store_true", help="also list groups without an unsubscribe link (trash only)")
    u.add_argument("--show-kept", action="store_true", help="run: include groups on the keep list")
    u.add_argument("--list", action="store_true", help="run: print every candidate group and exit (no picker)")
    u.add_argument("--format", choices=["table", "json"], default="table", help="--list output format")
    u.add_argument("--select", action="append", metavar="KEY",
                   help="run: act on this group (key from --list) instead of picking; repeatable")
    u.add_argument("-y", "--yes", action="store_true", help="run: don't ask for confirmation")
    u.add_argument("--grace", type=int, default=7, help="check: days to allow after unsubscribing (default 7)")
    u.add_argument("--notify", action="store_true", help="check: notify-send when offenders are found")
    u.set_defaults(func=cmd_unsub)

    b = sub.add_parser("backup", help="snapshot the state DB to a dated file, pruning old ones")
    b.add_argument("--dest", type=Path, help="directory for snapshots, created if missing (env MAILTOOL_BACKUP_DIR, default $XDG_STATE_HOME/mailtool/backups)")
    b.add_argument("--keep", type=int, default=30, help="snapshots to keep (default 30; 0 keeps all)")
    b.set_defaults(func=cmd_backup)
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
