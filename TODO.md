# TODO

## Windows

- [ ] Copy `~/.config/mise/config.toml` into `machines/<hostname>/mise.toml` on the Linux/macOS machines (command in CLAUDE.md), then consolidate `machines/*/mise.toml` into a managed `~/.config/mise/config.toml` (per-machine extras in unmanaged `config.local.toml`)
- [ ] Add `%LOCALAPPDATA%\mise\shims` to the User PATH in `10-windows-env.ps1`. Template-time `lookPath` for starship/mise/wt/delta fails when `chezmoi apply` runs outside a mise-activated shell (cmd, VS Code, scheduled task), silently dropping those lines from `.bashrc`/`.gitconfig`; shims on PATH also let GUI apps and git hooks find mise tools
- [ ] Manage app-rewritten JSON with `modify_` templates (`.chezmoi.stdin | fromJson | setValueAtPath … | toPrettyJson`), owning only the keys we care about:
  - [ ] Windows Terminal `settings.json` (`AppData/Local/Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/`; Nord fragment already managed)
  - [ ] Claude Code `~/.claude/settings.json` (+ `cc-notification/toast-notification.ps1`); keep work-specific `autoMode` details out of this public repo
- [ ] Remove duplicate installs; keep the mise copies: uninstall `C:\Program Files\Neovim` and the winget worktrunk package, and drop their User PATH entries
- [ ] Delete `~/.config/git/ignore` (dead: `core.excludesfile = ~/.vcsignore` overrides it, and `.vcsignore` has the same line)
- [ ] Self-healing pwsh profile shim without a pwsh launch per apply (~270ms is .NET startup; `-NoProfile -NonInteractive` is already set): resolve the Documents path once at `chezmoi init` into data, make the shim a `run_after_*.ps1.tmpl` that renders empty (chezmoi skips it) when `stat`/`include` shows the shim is already correct
- [ ] Template the Windows Terminal Nord fragment (`nord.json` → `nord.json.tmpl`) from `.chezmoidata/colors.toml`; keep the custom `#05080A` background literal

## Backburner

- [ ] Local mail copy for aerc: mbsync (isync) -> Maildir on a timer, aerc maildir/notmuch backend (Runbox IMAP is slow from here)
