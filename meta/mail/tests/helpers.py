"""Test helpers: put src/ on sys.path and build throwaway Maildirs."""

import itertools
import sys
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
sys.path.insert(0, str(HERE.parent / "src"))

from mailtool import maildir  # noqa: E402

_n = itertools.count()


def make_folder(root: Path, rel: str) -> Path:
    path = root if rel in ("", ".") else root / rel
    for d in ("cur", "new", "tmp"):
        (path / d).mkdir(parents=True, exist_ok=True)
    return path


def write_msg(folder: Path, headers: dict, body: str = "hi", *, sub: str = "cur", flags: str = "S",
              uid: int | None = None, attachment: tuple[str, bytes, str] | None = None) -> Path:
    msg = EmailMessage()
    for k, v in headers.items():
        msg[k] = v
    msg.set_content(body)
    if attachment:
        name, data, ctype = attachment
        maintype, subtype = ctype.split("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    name = f"1700000000.{next(_n)}_1.testhost"
    if uid is not None:
        name += f",U={uid}"
    if sub == "cur":
        name += f"{maildir.INFO_SEP}2,{flags}"
    path = folder / sub / name
    path.write_bytes(msg.as_bytes())
    return path
