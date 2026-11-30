# TODO

- [x] Replace Yubico Authenticator with rofi + `ykman oath` (pick an account, copy the code)
- [x] Bring the Firefox profiles under chezmoi (user.js, userChrome.css, profiles.ini)
- [x] Fix fonts and appearance in Firefox
- [x] Make Evolution look better (replaced: aerc for mail, GNOME Calendar)

## Windows

- [ ] Copy `~/.config/mise/config.toml` into `machines/<hostname>/mise.toml` on the Linux/macOS machines (command in CLAUDE.md), then consolidate `machines/*/mise.toml` into a managed `~/.config/mise/config.toml` (per-machine extras in unmanaged `config.local.toml`)
- [ ] Windows Terminal `settings.json`: decide how to manage it (WT rewrites the file itself; fragment already managed)
- [ ] Claude Code `~/.claude/settings.json` + `cc-notification/toast-notification.ps1`: Claude rewrites settings.json, and it holds work-specific `autoMode` details — keep those out of this public repo
- [x] Retire `~/Development/dotfiles` (stale July clone; removed scripts are in this repo's history)

## Backburner

- [ ] Local mail copy for aerc: mbsync (isync) -> Maildir on a timer, aerc maildir/notmuch backend (Runbox IMAP is slow from here)
