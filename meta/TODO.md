# TODO

## mise

- [ ] Opt in the Mac: copy its `~/.config/mise/config.toml` to `machines/<hostname>/mise.toml` (command in CLAUDE.md), drop anything the baseline already covers, then `chezmoi apply`

## Mail credentials

`~/.config/isyncrc` and `~/.config/aerc/accounts.conf` are hand-written per machine and unmanaged, because they hold IMAP usernames and the repo is public. Passwords are stored by hand with `secret-tool store`.

- [ ] Choose where account data (usernames, From addresses, account names) comes from at `chezmoi init`. Options:
  - Interactive `promptStringOnce`: stored in `~/.config/chezmoi/chezmoi.toml` and never committed
  - The private sops store (`~/.local/share/secrets`), read at init through `output "sops" ...`
  - A git-ignored local `.chezmoidata` file
- [ ] Template both files from one `data.mail.accounts` list so they can't drift (both are currently duplicated by hand), and move `isyncrc` under `private_`.
- [ ] Passwords: add both accounts to the `keyring` list in `personal.yaml` (attributes `service: aerc`, `account: <account>`) so `run_onchange_after_secrets-seed` seeds them.

## Credentials

- [ ] Parked until a new YubiKey arrives: [docs/plans/credentials.md](docs/plans/credentials.md)

## Mail filters

Runbox filters can only be edited in the web Manager, which is painful. There's no standard way to manage them: ManageSieve is not offered (ports 4190 and 2000 on `mail.runbox.com` didn't answer, 2026-12-02), and there's no public API.
- runbox7 (the open-source webmail) has no filter CRUD. Its REST client (`src/app/rmmapi/rbwebmail.ts`) only has `/rest/v1/rules/block_sender` and `/rules/update_nospam_list`.
- Porting the filter screen (runbox/runbox7#1357) and sieve/complex rules (#52) have been open since 2023 and 2019.
- The `#JMAP` issues (#1733–#1735) are a client-side IndexedDB layer, not server JMAP, so there's no JMAP Sieve either.

- [ ] Choose how to filter as code:
  - **imapfilter**: Lua rules run over IMAP, so moves happen on the server and the phone and webmail see them. Run it as `ExecStartPre=` in `mbsync.service`. It only filters while this box is on, so keep a few critical rules (spam, forwarding) in Runbox.
  - **`mailtool filter`**: TOML rules applied to the local Maildir, with mbsync carrying the moves to the server. Nothing to install, but more code to own. Same box-must-be-on caveat.
  - **Scrape the legacy Manager filter form**: keeps server-side filtering, but it's undocumented and brittle.
- [ ] Decide whether the rules file is managed: sender addresses may be private, so maybe a local file like `isyncrc`.
- [ ] Export the current Runbox filters into the chosen format, then delete the migrated ones in Runbox so the two don't fight.

## DMARC policy

The aggregate reports (2022-02 to 2026-11) show legitimate mail passing through Runbox, plus a few failures: spoofs (a Gmail sender on 2023-08-29 and 2026-11-21, an M365 tenant on 2025-08-25), forwarding gateways, and Grafana/SendGrid. The volume is too low for a `pct` ramp to show anything.

- [ ] Ask anyone else with an address on the domain whether they sent from Gmail on 2023-08-29 or 2026-11-21.
- [ ] In the `_dmarc` TXT record, change `p=none` to `p=quarantine` (keep `rua`/`ruf`).
- [ ] After a month or two of clean `mailtool dmarc report --failures`, change to `p=reject`.

## mailtool unsub

- [ ] Scan only INBOX by default. Anything already archived has been dealt with. Add a flag to scan every folder (the current default). `--all` is already taken (groups without an unsubscribe link), so call it something like `-A/--all-folders`. `-f` still overrides both.
- [ ] Keep list: mark senders (newsletters) to keep, so `unsub` never shows them. Store the group key (`List-Id` or From address) in a new DB table. Mark from the fzf picker (a key binding) or with `mailtool unsub keep <key>`. Review with `mailtool unsub kept`, undo with `unkeep`, and add `--show-kept` to include them again for a run.
- [ ] Non-interactive mode for agents: `--dry-run --no-pick` (or `--list`) skips fzf and prints every candidate group with its method, message count and newest date, with `--format table|json`. Later: `--select <key>...` to act on given groups without the picker.

## mailtool DB backup

Once Runbox empties Trash, the DMARC timer's `--file-to Trash` leaves `~/.local/share/mailtool/mailtool.db` as the only copy of the reports.

- [ ] Add `mailtool-backup.{service,timer}` in `meta/mail/systemd/` (daily, `Persistent=true`): `sqlite3 mailtool.db ".backup '<dest>/mailtool-$(date +%F).db'"` (or `VACUUM INTO`), so the copy is consistent even while the timer is writing. Prune to the last N copies.
- [ ] Choose the destination: somewhere already backed up off-box, not just `~/.local/share`.
- [ ] Document link/enable in `meta/mail/README.md` next to the DMARC timer, or make it a `mailtool backup` subcommand that the unit calls.

## Sway: lost X11 global key grabs

Under i3, some tools grabbed keys themselves through X11. Wayland doesn't allow that, so those shortcuts silently stopped working after the sway migration. Dunst's `close = ctrl+space`, `close_all = ctrl+shift+space`, `history = ctrl+grave` and `context = ctrl+shift+period` in `private_dot_config/dunst/dunstrc.tmpl` now do nothing.

The fix is `bindsym ... exec dunstctl close|close-all|history-pop|context` in `private_dot_config/sway/config.tmpl`. But a sway bind is always active, while dunst only grabbed the key while a notification was showing. `Ctrl+Space` would steal the tmux prefix and nvim-cmp completion, and `$mod+Space` is rofi.

- [ ] Audit for other tools that relied on their own X11 key grabs (the removed i3 config is in `da34a2a^:private_dot_config/i3/config.tmpl`; also check app-level "global hotkey" settings)
- [ ] Pick a dunst key scheme that doesn't collide (e.g. `$mod+n` / `$mod+Shift+n`), add the sway binds, and drop the dead shortcut lines from `dunstrc.tmpl`

## Sway: screen never turns off

Under X11 something blanked the screen (probably xscreensaver, or X's own DPMS defaults). Under sway it stays on. `swayidle.service` (`private_dot_config/systemd/user/swayidle.service`) is enabled and running, but it only locks the screen after 10 minutes and never powers the outputs off.

- [ ] Add a DPMS timeout to the swayidle unit, e.g. `timeout 900 'swaymsg "output * power off"' resume 'swaymsg "output * power on"'`, and choose the delay
- [ ] Check whether the 10-minute lock actually fires. If it doesn't, something is holding an idle inhibitor (`swaymsg -t get_tree` shows `inhibit_idle`; a browser tab playing media is a common culprit)
