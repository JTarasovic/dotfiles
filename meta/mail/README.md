# mailtool

Tooling for the local Maildir that mbsync syncs and aerc reads: DMARC aggregate
reports, sender stats, and bulk unsubscribe. Python 3.11+, standard library only.
Nothing here is deployed by chezmoi (see `../README.md`).

## Maildir

mbsync (`isync`) syncs one Maildir per Runbox account into `~/Mail/<account>`,
and aerc reads those Maildirs instead of IMAP.

- `~/.config/isyncrc` is local and not managed, because it holds the IMAP usernames.
  Passwords come from the same Secret Service entries as aerc's `accounts.conf`.
- `mbsync.{service,timer}` are managed in `~/.config/systemd/user` and run 2 min after the previous sync finishes.
- aerc's `check-mail-cmd` starts `mbsync.service`, so `:check-mail` syncs on demand.

## Install

```sh
uv tool install -e ~/.local/share/chezmoi/meta/mail   # puts `mailtool` in ~/.local/bin; edits apply live
```

Or run without installing: `PYTHONPATH=meta/mail/src python3 -m mailtool ...`.

## Config

| Setting | Flag | Env | Default |
|---|---|---|---|
| Maildir root (one account) | `--maildir` | `MAILTOOL_MAILDIR` | `~/Mail` |
| State DB (sqlite) | `--db` | `MAILTOOL_DB` | `$XDG_DATA_HOME/mailtool/mailtool.db` |
| Trash folder | `--trash` | | `Trash` |
| DMARC folder | `--dmarc-folder` | | `DMARC` |

Point the root at a single account's Maildir (the mbsync `Path`), so folder
names like `Trash` resolve. Both mbsync layouts work: `SubFolders Verbatim`
(`Archive/2026`) and Maildir++ (`.Archive.2026`).

By default, scans cover every folder except Trash, Junk/Spam, Sent and Drafts.
Pass `-f/--folder` (repeatable) to choose folders yourself.

Nothing is ever hard-deleted. A "delete" moves the message into Trash under a
fresh file name without mbsync's `,U=<uid>`, so mbsync sees a new message and
not a UID clash. The next `mbsync` run then syncs the move to the server.

## Commands

```sh
mailtool dmarc ingest                 # import reports found in the Maildir
mailtool dmarc ingest --file-to       # ...and move the report emails into DMARC/
mailtool dmarc ingest *.xml.gz *.zip  # import report files directly
mailtool dmarc report [--days 30] [--failures] [--format table|json|csv] [--no-rdns]

mailtool senders [--by size] [--group domain] [--since 90d] [--top 30]

mailtool unsub [--dry-run] [--no-trash] [--all]   # pick senders in fzf
mailtool unsub check [--grace 7]                   # senders still mailing after you unsubscribed
```

### DMARC

- **Ingest:** finds report emails by subject (`Report Domain:` or `dmarc`) or by attachment type, and reads gzip, zip or plain XML.
  - Re-ingesting is a no-op; reports are keyed on (reporter, report id).
  - Documents with a DOCTYPE are refused, and decompression is capped at 50 MB.
- **Report:** prints the published policy with advice on tightening it, pass rates per reporter, then one row per sending source with its reverse DNS.
  - Failing sources come first.
  - Each source gets a hint, such as `FAIL: envelope gmail.com, no dkim signature`: Gmail sending as your domain without DKIM (forwarding, or "Send mail as").
- **Ad-hoc queries:** `--format json|csv` output pipes into DuckDB, or open the sqlite DB directly.

### Unsubscribe

Only mail that carries `List-Unsubscribe` or `List-Id` is considered, so
receipts and other transactional mail from the same address are never touched.
Mail is grouped by `List-Id`, or by the From address when there is no `List-Id`.
Each group uses the newest message's unsubscribe link:

| method | action |
|---|---|
| `one-click` | RFC 8058 POST (`List-Unsubscribe=One-Click`) to the https link; falls back to the browser if it fails |
| `web` | opens the link with `xdg-open`, 10 tabs at a time |
| `mailto` | `aerc mailto:...` opens a compose tab in the running aerc; you send it |
| `none` | only with `--all`: trash without unsubscribing |

After confirmation, each group's messages move to Trash and the unsubscribe is
recorded. `unsub check` then flags groups still sending after the grace period.

From aerc: `:term mailtool unsub` or `:term mailtool senders`. To unsubscribe
from a single message, use aerc's built-in `:unsubscribe`.

## Timer

`systemd/mailtool-dmarc.{service,timer}` runs hourly. It ingests new reports
and moves their emails to Trash (`--file-to Trash`; the sqlite DB keeps the
parsed data), then runs `unsub check`, and sends a dunst notification on DMARC
failures or ignored unsubscribes.

The timer doesn't see the shell's `MAILTOOL_MAILDIR` (set in `~/.env.sh`), so a
chezmoi-managed drop-in, `~/.config/systemd/user/mailtool-dmarc.service.d/override.conf`,
points it at `~/Mail/Personal`.

```sh
systemctl --user link ~/.local/share/chezmoi/meta/mail/systemd/mailtool-dmarc.{service,timer}
systemctl --user enable --now mailtool-dmarc.timer
systemctl --user start mailtool-dmarc.service && journalctl --user -u mailtool-dmarc -e
```

## Tests

```sh
python3 -m unittest discover -s meta/mail/tests
```

`tests/fixtures/` holds three real reports (Comcast gzip, Yahoo gzip, Google zip).
