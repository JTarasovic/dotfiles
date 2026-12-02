"""Who fills the mailbox: message count and size per sender or domain."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .maildir import Msg
from .unsub import parse_list_unsubscribe
from .util import fmt_date, human_size, table


@dataclass
class SenderStat:
    key: str
    name: str = ""
    count: int = 0
    size: int = 0
    newest: datetime | None = None
    unsub: int = 0  # messages carrying List-Unsubscribe
    one_click: int = 0  # ... of which RFC 8058 one-click


def collect(msgs: Iterable[Msg], group: str = "address", since: datetime | None = None) -> list[SenderStat]:
    stats: dict[str, SenderStat] = {}
    for msg in msgs:
        date = msg.date
        if since and date < since:
            continue
        name, addr = msg.sender
        key = addr or "(no from)"
        if group == "domain":
            key = addr.rpartition("@")[2] or key
        s = stats.setdefault(key, SenderStat(key))
        s.count += 1
        s.size += msg.size
        if s.newest is None or date > s.newest:
            s.newest = date
            s.name = name if group == "address" else ""
        lu = msg.headers.get("List-Unsubscribe")
        if lu:
            s.unsub += 1
            if parse_list_unsubscribe(lu, msg.headers.get("List-Unsubscribe-Post")).method == "one-click":
                s.one_click += 1
    return list(stats.values())


def render(stats: list[SenderStat], by: str = "count", top: int = 30) -> str:
    key = (lambda s: (s.size, s.count)) if by == "size" else (lambda s: (s.count, s.size))
    rows = sorted(stats, key=key, reverse=True)[:top]

    def unsub_col(s: SenderStat) -> str:
        if not s.unsub:
            return ""
        return "one-click" if s.one_click == s.unsub else ("yes" if not s.one_click else "partly 1-click")

    total = sum(s.count for s in stats)
    return (
        table(
            [[s.count, human_size(s.size), fmt_date(s.newest), unsub_col(s), s.key, s.name] for s in rows],
            ["msgs", "size", "newest", "unsub", "sender", "name"],
        )
        + f"\n\n{len(stats)} senders, {total} messages"
    )
