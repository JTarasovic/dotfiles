"""Maildir access shared by every command: folders, header-only reads, moves.

Works with both mbsync layouts: `SubFolders Verbatim` (Archive/2026) and
Maildir++ (.Archive.2026, root = INBOX). Nothing here ever deletes a file;
"deleting" is a move into Trash, which mbsync propagates on its next run.
"""

import email.parser
import email.policy
import itertools
import os
import re
import socket
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import Message
from email.utils import parseaddr
from pathlib import Path

from .config import SKIP_FOLDERS
from .util import decode, parse_date

# Separator before the "2,<flags>" info part. Windows can't have ':' in a name.
INFO_SEP = ";" if os.name == "nt" else ":"
_INFO = re.compile(r"[:;!]2,([A-Za-z]*)$")
_SUBDIRS = ("cur", "new", "tmp")
_MAX_HEADER = 256 * 1024
_counter = itertools.count()


class FolderError(Exception):
    pass


@dataclass(frozen=True)
class Folder:
    name: str  # "INBOX", "Archive/2026", ".Archive.2026"
    path: Path

    @property
    def leaf(self) -> str:
        """Last component, lowercased, Maildir++ dots treated as separators."""
        return self.name.replace(".", "/").strip("/").split("/")[-1].lower()


@dataclass
class Msg:
    path: Path
    folder: Folder
    headers: Message
    size: int
    mtime: float

    @property
    def flags(self) -> str:
        m = _INFO.search(self.path.name)
        return m.group(1) if m else ""

    @property
    def date(self) -> datetime:
        """Date header, falling back to the file's mtime."""
        return parse_date(self.headers.get("Date")) or datetime.fromtimestamp(self.mtime, timezone.utc)

    @property
    def sender(self) -> tuple[str, str]:
        """(display name, lowercased address) from the From header."""
        name, addr = parseaddr(self.headers.get("From", ""))
        return decode(name), addr.lower()

    @property
    def subject(self) -> str:
        return " ".join(decode(self.headers.get("Subject")).split())


def _is_maildir(path: Path) -> bool:
    return all((path / d).is_dir() for d in _SUBDIRS)


def discover(root: Path) -> list[Folder]:
    root = Path(root)
    if not root.is_dir():
        raise FolderError(f"maildir root {root} does not exist (set --maildir or MAILTOOL_MAILDIR)")
    folders = []
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SUBDIRS)
        path = Path(dirpath)
        if _is_maildir(path):
            rel = path.relative_to(root).as_posix()
            folders.append(Folder("INBOX" if rel == "." else rel, path))
    return folders


def _matches(folder: Folder, name: str) -> bool:
    want = name.strip("/").lower()
    have = folder.name.lower()
    return have == want or have == "." + want.replace("/", ".")


def _maildirpp(folders: Iterable[Folder]) -> bool:
    return any(f.name.startswith(".") for f in folders)


def resolve(root: Path, name: str, create: bool = False) -> Folder:
    """Find a folder by name; optionally create it in the layout already in use."""
    folders = discover(root)
    for f in folders:
        if _matches(f, name):
            return f
    if not create:
        raise FolderError(f"no folder {name!r} under {root}")
    rel = "." + name.strip("/").replace("/", ".") if _maildirpp(folders) else name.strip("/")
    path = Path(root) / rel
    for d in _SUBDIRS:
        (path / d).mkdir(parents=True, exist_ok=True)
    return Folder(rel, path)


def select(root: Path, names: list[str] | None = None, exclude: Iterable[str] = ()) -> list[Folder]:
    """Folders named explicitly, else every folder outside SKIP_FOLDERS/exclude."""
    if names:
        return [resolve(root, n) for n in names]
    excluded = [e for e in exclude if e]
    return [
        f
        for f in discover(root)
        if f.leaf not in SKIP_FOLDERS and not any(_matches(f, e) for e in excluded)
    ]


def read_header_bytes(path: Path) -> bytes:
    out = bytearray()
    with open(path, "rb") as fh:
        for line in fh:
            if line in (b"\n", b"\r\n"):
                break
            out += line
            if len(out) > _MAX_HEADER:
                break
    return bytes(out)


_parser = email.parser.BytesHeaderParser(policy=email.policy.compat32)


def iter_messages(folders: Iterable[Folder]) -> Iterator[Msg]:
    for folder in folders:
        for sub in ("new", "cur"):
            try:
                entries = list(os.scandir(folder.path / sub))
            except FileNotFoundError:
                continue
            for entry in entries:
                if entry.name.startswith(".") or not entry.is_file():
                    continue
                path = Path(entry.path)
                try:
                    st = entry.stat()
                    headers = _parser.parsebytes(read_header_bytes(path))
                except OSError:  # moved away by mbsync/aerc mid-scan
                    continue
                yield Msg(path, folder, headers, st.st_size, st.st_mtime)


def _hostname() -> str:
    return socket.gethostname().replace("/", r"\057").replace(":", r"\072")


def move(path: Path, dest: Folder) -> Path:
    """Move a message into dest/cur under a fresh name, keeping its flags.

    mbsync encodes the server UID as ",U=<n>" in the name; carrying that into
    another folder makes mbsync see a UID clash, so the new name drops it.
    """
    path = Path(path)
    m = _INFO.search(path.name)
    flags = m.group(1) if m else ""
    size = path.stat().st_size
    while True:
        name = f"{int(time.time())}.{os.getpid()}_{next(_counter)}.{_hostname()},S={size}{INFO_SEP}2,{flags}"
        target = dest.path / "cur" / name
        if not target.exists():
            break
    os.rename(path, target)
    return target
