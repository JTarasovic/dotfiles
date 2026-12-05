"""Paths and folder names. Flags override env vars, env vars override defaults."""

import os
from dataclasses import dataclass
from pathlib import Path

# Folders a scan skips unless named with --folder (compared on the last path
# component, case-insensitively). Junk is here so we never follow links in spam.
SKIP_FOLDERS = frozenset(
    {
        "trash",
        "deleted",
        "deleted items",
        "deleted messages",
        "junk",
        "spam",
        "bulk mail",
        "sent",
        "sent items",
        "sent messages",
        "drafts",
        "outbox",
    }
)


def default_maildir() -> Path:
    return Path(os.environ.get("MAILTOOL_MAILDIR", "~/Mail")).expanduser()


def default_db() -> Path:
    if "MAILTOOL_DB" in os.environ:
        return Path(os.environ["MAILTOOL_DB"]).expanduser()
    data = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(data).expanduser() / "mailtool" / "mailtool.db"



def default_backup_dir() -> Path:
    if "MAILTOOL_BACKUP_DIR" in os.environ:
        return Path(os.environ["MAILTOOL_BACKUP_DIR"]).expanduser()
    state = os.environ.get("XDG_STATE_HOME") or "~/.local/state"
    return Path(state).expanduser() / "mailtool" / "backups"


@dataclass
class Config:
    maildir: Path
    db: Path
    trash: str = "Trash"
    dmarc_folder: str = "DMARC"
