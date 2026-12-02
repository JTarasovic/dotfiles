"""Small shared helpers: header decoding, dates, tables, notifications."""

import email.header
import email.utils
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone


def decode(value) -> str:
    """Decode RFC 2047 encoded words; never raise on malformed headers."""
    if value is None:
        return ""
    value = str(value)
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except Exception:
        return value


def parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(str(value))
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


_AGE = re.compile(r"^\s*(\d+)\s*([dwmy]?)\s*$", re.I)
_AGE_DAYS = {"": 1, "d": 1, "w": 7, "m": 30, "y": 365}


def parse_age(value: str) -> timedelta:
    """'90d', '12w', '6m', '1y' or a bare number of days."""
    m = _AGE.match(value or "")
    if not m:
        raise ValueError(f"bad age {value!r}: use e.g. 90d, 12w, 6m, 1y")
    return timedelta(days=int(m.group(1)) * _AGE_DAYS[m.group(2).lower()])


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "K", "M", "G"):
        if size < 1024 or unit == "G":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{n}B"


def fmt_date(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d") if dt else "-"


def table(rows: list[list], headers: list[str], max_width: int = 48) -> str:
    def cell(v) -> str:
        s = "" if v is None else str(v)
        return s if len(s) <= max_width else s[: max_width - 1] + "…"

    body = [[cell(v) for v in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in body:
        widths = [max(w, len(c)) for w, c in zip(widths, r)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    lines += ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in body]
    return "\n".join(lines)


def notify(summary: str, body: str = "", urgency: str = "normal") -> None:
    """Desktop notification via notify-send (dunst); silently skipped if absent."""
    if not shutil.which("notify-send"):
        return
    subprocess.run(
        ["notify-send", "-a", "mailtool", "-u", urgency, summary, body],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
