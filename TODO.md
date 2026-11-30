# TODO

- [x] Replace Yubico Authenticator with rofi + `ykman oath` (pick an account, copy the code)
- [x] Bring the Firefox profiles under chezmoi (user.js, userChrome.css, profiles.ini)
- [x] Fix fonts and appearance in Firefox
- [x] Make Evolution look better (replaced: aerc for mail, GNOME Calendar)

## Windows

- [ ] Run `scripts/snapshot-machine.sh` on the Linux/macOS machines, then consolidate `machines/*/mise.toml` into a managed `~/.config/mise/config.toml` (per-machine extras in unmanaged `config.local.toml`)
- [ ] Windows Terminal `settings.json`: decide how to manage it (WT rewrites the file itself; fragment already managed)
- [ ] Claude Code `~/.claude/settings.json` + `cc-notification/toast-notification.ps1`: Claude rewrites settings.json, and it holds work-specific `autoMode` details — keep those out of this public repo
- [ ] Retire `~/Development/dotfiles` (stale July clone; salvage any removed `.local/bin` scripts first)

## Backburner

- [ ] Local mail copy for aerc: mbsync (isync) -> Maildir on a timer, aerc maildir/notmuch backend (Runbox IMAP is slow from here)
