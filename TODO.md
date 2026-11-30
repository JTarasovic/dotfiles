# TODO

## Windows

- [ ] Copy `~/.config/mise/config.toml` into `machines/<hostname>/mise.toml` on the Linux/macOS machines (command in CLAUDE.md), then consolidate `machines/*/mise.toml` into a managed `~/.config/mise/config.toml` (per-machine extras in unmanaged `config.local.toml`)
  - Shared baseline (tools the managed config references): chezmoi, gh, neovim, starship, delta, bat, ripgrep, fd, fzf, jq, worktrunk, tree-sitter, shellcheck, shfmt, node; cmake with `os = ["windows"]` (telescope-fzf-native build)
  - Per-machine: language toolchains and their LSPs/linters (go/gopls/golangci-lint, rust, elixir-ls, terraform-ls/tflint, deno, lua-language-server, taplo, hadolint, actionlint, yamllint), lookPath-gated tools (kubectl, helm, istioctl, kind, aws, goreleaser, pipx), and unreferenced extras (sqlite, cloc, tokei, codex, …)

## Backburner

- [ ] Local mail copy for aerc: mbsync (isync) -> Maildir on a timer, aerc maildir/notmuch backend (Runbox IMAP is slow from here)
