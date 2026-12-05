"""Bulk unsubscribe: group list mail, unsubscribe, move it to Trash.

Only messages carrying List-Unsubscribe or List-Id are considered, so
transactional mail from the same address (receipts, password resets) is
never grouped in or trashed. Groups on the keep list (newsletters you want)
are hidden from the picker and from `check`.
"""

import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from email.message import Message
from pathlib import Path

from . import maildir
from .maildir import Msg
from .util import fmt_date, human_size, table

WEB_BATCH = 10
POST_TIMEOUT = 15
USER_AGENT = "mailtool (RFC 8058 one-click unsubscribe)"


@dataclass(frozen=True)
class Unsub:
    method: str  # one-click | web | mailto | none
    url: str | None = None
    mailto: str | None = None


def parse_list_unsubscribe(value: str | None, post: str | None = None) -> Unsub:
    uris = ["".join(u.split()) for u in re.findall(r"<([^>]*)>", str(value or ""))]

    def first(*schemes: str) -> str | None:
        return next((u for u in uris if u.lower().startswith(schemes)), None)

    https = first("https://")
    web = https or first("http://")
    mailto = first("mailto:")
    # RFC 8058: one-click needs an https URI and this exact POST body.
    one_click = bool(post and re.search(r"List-Unsubscribe\s*=\s*One-Click", str(post), re.I))
    if https and one_click:
        return Unsub("one-click", https, mailto)
    if web:
        return Unsub("web", web, mailto)
    if mailto:
        return Unsub("mailto", None, mailto)
    return Unsub("none")


def list_id(headers: Message) -> str | None:
    value = " ".join(str(headers.get("List-Id", "")).split())
    m = re.search(r"<([^>]+)>", value)
    lid = (m.group(1) if m else value).strip().lower()
    return lid or None


def is_bulk(headers: Message) -> bool:
    return bool(headers.get("List-Unsubscribe") or headers.get("List-Id"))


def group_key(msg: Msg) -> str:
    lid = list_id(msg.headers)
    return f"list:{lid}" if lid else f"from:{msg.sender[1]}"


def normalize_key(value: str) -> str:
    """`list:<id>` / `from:<addr>` as given; a bare address or List-Id gets its prefix."""
    v = value.strip().lower()
    if v.startswith(("list:", "from:")):
        return v
    return f"from:{v}" if "@" in v else f"list:{v.strip('<>')}"


@dataclass
class Group:
    key: str
    list_id: str | None
    senders: dict[str, str] = field(default_factory=dict)  # addr -> display name
    paths: list[Path] = field(default_factory=list)
    size: int = 0
    newest: datetime | None = None
    unsub: Unsub = Unsub("none")
    unsub_date: datetime | None = None
    subjects: list[tuple[datetime, str]] = field(default_factory=list)
    kept: bool = False

    @property
    def count(self) -> int:
        return len(self.paths)

    @property
    def label(self) -> str:
        addrs = sorted(self.senders)
        who = f"{self.senders[addrs[0]]} <{addrs[0]}>" if addrs and self.senders[addrs[0]] else (addrs[0] if addrs else "?")
        if len(addrs) > 1:
            who += f" +{len(addrs) - 1}"
        return f"{who} [{self.list_id}]" if self.list_id else who

    def preview(self) -> str:
        lines = [self.label, f"key:    {self.key}", f"method: {self.unsub.method}" + ("  (kept)" if self.kept else "")]
        if self.unsub.url:
            lines.append(f"url:    {self.unsub.url}")
        if self.unsub.mailto:
            lines.append(f"mailto: {self.unsub.mailto}")
        lines += ["", f"{self.count} messages, {human_size(self.size)}", ""]
        lines += [f"{fmt_date(d)}  {s}" for d, s in sorted(self.subjects, reverse=True)[:20]]
        return "\n".join(lines)


def collect_groups(msgs: Iterable[Msg], include_all: bool = False) -> list[Group]:
    groups: dict[str, Group] = {}
    for msg in msgs:
        h = msg.headers
        if not is_bulk(h):
            continue
        key = group_key(msg)
        g = groups.setdefault(key, Group(key, list_id(h)))
        name, addr = msg.sender
        if addr and (addr not in g.senders or not g.senders[addr]):
            g.senders[addr] = name
        g.paths.append(msg.path)
        g.size += msg.size
        date = msg.date
        g.subjects.append((date, msg.subject))
        if g.newest is None or date > g.newest:
            g.newest = date
        lu = h.get("List-Unsubscribe")
        if lu and (g.unsub_date is None or date >= g.unsub_date):
            parsed = parse_list_unsubscribe(lu, h.get("List-Unsubscribe-Post"))
            if parsed.method != "none":
                g.unsub, g.unsub_date = parsed, date
    out = [g for g in groups.values() if include_all or g.unsub.method != "none"]
    return sorted(out, key=lambda g: (-g.count, g.key))


# ── Keep list ────────────────────────────────────────────────────────────────


def kept_keys(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT group_key FROM kept")}


def keep(conn, items: Iterable[tuple[str, str | None]]) -> int:
    """Add (group key, label) pairs; returns how many were new."""
    now = int(time.time())
    before = conn.total_changes
    conn.executemany(
        "INSERT INTO kept (group_key, label, kept_at) VALUES (?,?,?) ON CONFLICT(group_key) DO NOTHING",
        [(k, label, now) for k, label in items],
    )
    conn.commit()
    return conn.total_changes - before


def unkeep(conn, keys: Iterable[str]) -> int:
    before = conn.total_changes
    conn.executemany("DELETE FROM kept WHERE group_key = ?", [(k,) for k in keys])
    conn.commit()
    return conn.total_changes - before


def render_kept(conn) -> str:
    rows = conn.execute("SELECT group_key, label, kept_at FROM kept ORDER BY kept_at DESC, group_key").fetchall()
    if not rows:
        return "Keep list is empty."
    return table(
        [[datetime.fromtimestamp(r["kept_at"]).strftime("%Y-%m-%d"), r["group_key"], r["label"] or ""] for r in rows],
        ["kept", "group", "label"],
        max_width=60,
    )


def render_list(groups: list[Group], fmt: str = "table") -> str:
    """Every candidate group, for scripts and agents (no picker, no side effects)."""
    if fmt == "json":
        return json.dumps(
            [
                {
                    "key": g.key, "label": g.label, "list_id": g.list_id, "senders": sorted(g.senders),
                    "method": g.unsub.method, "url": g.unsub.url, "mailto": g.unsub.mailto,
                    "count": g.count, "size": g.size, "newest": g.newest.isoformat() if g.newest else None,
                    "kept": g.kept,
                }
                for g in groups
            ],
            indent=2,
        )
    return table(
        [[g.unsub.method, g.count, human_size(g.size), fmt_date(g.newest), g.key + (" (kept)" if g.kept else ""), g.label]
         for g in groups],
        ["method", "msgs", "size", "newest", "key", "sender"],
        max_width=60,
    )


# ── Selection ────────────────────────────────────────────────────────────────


def _row(g: Group) -> str:
    kept = "  (kept)" if g.kept else ""
    return f"{g.unsub.method:<9} {g.count:>5} {human_size(g.size):>7}  {fmt_date(g.newest)}  {g.label}{kept}"


Picked = tuple[str, list[Group]]  # ("unsub" | "keep", groups)


def pick_fzf(groups: list[Group]) -> Picked:
    with tempfile.TemporaryDirectory(prefix="mailtool-") as tmp:
        for i, g in enumerate(groups):
            Path(tmp, str(i)).write_text(g.preview(), encoding="utf-8")
        lines = "\n".join(f"{i}\t{_row(g)}" for i, g in enumerate(groups))
        proc = subprocess.run(
            [
                "fzf", "--multi", "--delimiter", "\t", "--with-nth", "2..", "--expect", "ctrl-k",
                "--header", "TAB mark, ENTER unsubscribe, CTRL-K keep (never show again)\nmethod  msgs  size  newest  sender",
                "--preview", f"cat -- {shlex.quote(tmp)}/{{1}}",
                "--preview-window", "down,40%,wrap",
            ],
            input=lines, stdout=subprocess.PIPE, text=True, check=False,
        )
    if proc.returncode != 0:
        return "unsub", []
    key, *lines = proc.stdout.splitlines()
    chosen = [groups[int(line.split("\t", 1)[0])] for line in lines if line]
    return ("keep" if key == "ctrl-k" else "unsub"), chosen


def _parse_selection(text: str, n: int) -> list[int]:
    picked = []
    for part in text.replace(",", " ").split():
        lo, _, hi = part.partition("-")
        for i in range(int(lo), int(hi or lo) + 1):
            if 1 <= i <= n and i - 1 not in picked:
                picked.append(i - 1)
    return picked


def pick_prompt(groups: list[Group]) -> Picked:
    print(table([[i + 1, _row(g)] for i, g in enumerate(groups)], ["#", "method    msgs    size  newest      sender"], max_width=120))
    try:
        text = input("Unsubscribe (e.g. 1 3 5-7), k <same> to keep, empty to quit: ").strip()
    except EOFError:
        return "unsub", []
    action = "unsub"
    if text[:2].lower() == "k ":
        action, text = "keep", text[2:]
    try:
        idx = _parse_selection(text, len(groups))
    except ValueError:
        print("bad selection", file=sys.stderr)
        return action, []
    return action, [groups[i] for i in idx]


def pick(groups: list[Group]) -> Picked:
    return pick_fzf(groups) if shutil.which("fzf") else pick_prompt(groups)


# ── Actions ──────────────────────────────────────────────────────────────────


class Actions:
    """Side effects, injectable for tests."""

    def post(self, url: str) -> tuple[bool, str]:
        req = urllib.request.Request(
            url,
            data=b"List-Unsubscribe=One-Click",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=POST_TIMEOUT) as resp:
                return 200 <= resp.status < 300, f"HTTP {resp.status}"
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            return False, str(getattr(e, "reason", e))

    def open_url(self, url: str) -> None:
        if shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        else:
            webbrowser.open(url)

    def open_mailto(self, uri: str) -> None:
        # With aerc running, `aerc mailto:...` opens a compose tab in it.
        cmd = ["aerc", uri] if shutil.which("aerc") else None
        if cmd:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        else:
            self.open_url(uri)

    def pause(self, prompt: str) -> None:
        input(prompt)


def describe(g: Group, trash: maildir.Folder | None) -> str:
    action = {
        "one-click": f"POST {g.unsub.url}",
        "web": f"open {g.unsub.url}",
        "mailto": f"compose {g.unsub.mailto}",
        "none": "no unsubscribe link",
    }[g.unsub.method]
    dest = f"{g.count} msg(s) -> {trash.name}" if trash else f"{g.count} msg(s) kept"
    return f"{g.label}\n    {action}\n    {dest}"


def execute(conn, groups: list[Group], trash: maildir.Folder | None, actions: Actions, out=None) -> list[dict]:
    out = out or sys.stdout
    results = []
    web_opened = 0

    def open_web(url: str) -> None:
        nonlocal web_opened
        if web_opened and web_opened % WEB_BATCH == 0:
            actions.pause(f"Opened {web_opened} tabs; press Enter to open more...")
        actions.open_url(url)
        web_opened += 1

    for g in groups:
        m = g.unsub
        if m.method == "one-click":
            ok, status = actions.post(m.url)
            if not ok:
                open_web(m.url)
                status += ", opened in browser instead"
            status = f"one-click {status}"
        elif m.method == "web":
            open_web(m.url)
            status = "opened in browser"
        elif m.method == "mailto":
            actions.open_mailto(m.mailto)
            status = "compose opened in aerc (send it)"
        else:
            status = "no unsubscribe link"

        trashed = 0
        if trash is not None:
            for p in g.paths:
                if p.parent.parent == trash.path:
                    continue
                try:
                    maildir.move(p, trash)
                    trashed += 1
                except FileNotFoundError:  # already moved by aerc/mbsync
                    pass

        conn.execute(
            """INSERT INTO unsubscribes (group_key, list_id, from_addrs, method, uri, status, unsubscribed_at, trashed)
               VALUES (?,?,?,?,?,?,?,?)""",
            (g.key, g.list_id, json.dumps(sorted(g.senders)), m.method, m.url or m.mailto, status, int(time.time()), trashed),
        )
        conn.commit()
        result = {"group": g.label, "method": m.method, "status": status, "trashed": trashed}
        results.append(result)
        print(f"{g.label}: {status}; {trashed} trashed", file=out)
    return results


def _ask(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _select(everything: list[Group], keys: list[str], include_all: bool) -> tuple[list[Group], list[str]]:
    """Groups for explicit keys (`--select`). Any key that can't be acted on fails the whole run."""
    by_key = {g.key: g for g in everything}
    chosen, problems = [], []
    for key in dict.fromkeys(map(normalize_key, keys)):
        g = by_key.get(key)
        if g is None:
            problems.append(f"{key}: no list mail with this key in the scanned folders (try -A)")
        elif g.kept:
            problems.append(f"{key}: on the keep list (`mailtool unsub unkeep {key}` first)")
        elif g.unsub.method == "none" and not include_all:
            problems.append(f"{key}: no unsubscribe link (pass --all to trash it anyway)")
        else:
            chosen.append(g)
    return chosen, problems


def _pick_loop(conn, groups: list[Group], picker, dry_run: bool, out) -> list[Group]:
    """Run the picker until it returns groups to unsubscribe; CTRL-K keeps and reopens."""
    while True:
        action, chosen = picker(groups)
        if not chosen or action != "keep":
            return chosen
        if dry_run:
            print("\n".join(f"would keep {g.key}" for g in chosen), file=out)
        else:
            keep(conn, [(g.key, g.label) for g in chosen])
            print("\n".join(f"kept {g.key}" for g in chosen), file=out)
        done = {g.key for g in chosen}
        groups = [g for g in groups if g.key not in done]
        if not groups:
            return []


def run(
    conn,
    root: Path,
    folders: list[maildir.Folder],
    trash_name: str,
    dry_run: bool = False,
    no_trash: bool = False,
    include_all: bool = False,
    show_kept: bool = False,
    list_format: str | None = None,
    select: list[str] | None = None,
    yes: bool = False,
    picker: Callable[[list[Group]], Picked] = pick,
    confirm: Callable[[str], bool] = _ask,
    actions: Actions | None = None,
    out=None,
    err=None,
) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    kept = kept_keys(conn)
    everything = collect_groups(maildir.iter_messages(folders), include_all=True)
    for g in everything:
        g.kept = g.key in kept
    groups = [g for g in everything if (include_all or g.unsub.method != "none") and (show_kept or not g.kept)]
    if list_format:
        print(render_list(groups, list_format), file=out)
        return 0
    trash = None if no_trash else maildir.resolve(root, trash_name)
    if select is not None:
        chosen, problems = _select(everything, select, include_all)
        if problems:
            print("\n".join(problems), file=err)
            return 2
    else:
        if not groups:
            print("No list mail found.", file=out)
            return 0
        chosen = _pick_loop(conn, groups, picker, dry_run, out)
        if not chosen:
            return 0
    print("\n".join(describe(g, trash) for g in chosen), file=out)
    if dry_run:
        print("\n(dry run: nothing done)", file=out)
        return 0
    if not yes and not confirm(f"\nUnsubscribe from {len(chosen)} sender(s)? [y/N] "):
        return 1
    execute(conn, chosen, trash, actions or Actions(), out)
    return 0


# ── Ignored-unsubscribe check ────────────────────────────────────────────────


def check(conn, folders: list[maildir.Folder], grace_days: int = 7) -> list[dict]:
    since = {
        r["group_key"]: r["at"]
        for r in conn.execute(
            "SELECT group_key, MAX(unsubscribed_at) AS at FROM unsubscribes WHERE method != 'none' GROUP BY group_key"
        )
    }
    for key in kept_keys(conn):
        since.pop(key, None)
    if not since:
        return []
    offenders: dict[str, dict] = {}
    for msg in maildir.iter_messages(folders):
        if not is_bulk(msg.headers):
            continue
        lid = list_id(msg.headers)
        candidates = ([f"list:{lid}"] if lid else []) + [f"from:{msg.sender[1]}"]
        key = next((k for k in candidates if k in since), None)
        if key is None:
            continue
        date = msg.date
        if date.timestamp() <= since[key] + grace_days * 86400:
            continue
        o = offenders.setdefault(
            key,
            {"group_key": key, "unsubscribed_at": since[key], "count": 0, "newest": None, "subject": "", "sender": ""},
        )
        o["count"] += 1
        if o["newest"] is None or date > o["newest"]:
            o["newest"], o["subject"], o["sender"] = date, msg.subject, msg.sender[1]
    return sorted(offenders.values(), key=lambda o: -o["count"])


def render_check(offenders: list[dict]) -> str:
    if not offenders:
        return "No sender has mailed after unsubscribing."
    return table(
        [
            [o["count"], datetime.fromtimestamp(o["unsubscribed_at"]).strftime("%Y-%m-%d"), fmt_date(o["newest"]),
             o["group_key"], o["subject"]]
            for o in offenders
        ],
        ["msgs", "unsub'd", "latest", "group", "latest subject"],
    )
