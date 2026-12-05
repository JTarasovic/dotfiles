# meta

Everything in this repo that isn't a dotfile and that chezmoi never reads:
projects, dev tooling and notes. `.chezmoiignore` excludes `meta/` and
`meta/**`, so nothing here is rendered, applied or deployed.

| Path | What |
|---|---|
| [`mail/`](mail/README.md) | `mailtool`: DMARC reports, sender stats and bulk unsubscribe for the mbsync Maildir |
| `docs/plans/` | Multi-step plans that have been parked or are in progress, each with a status line at the top |
| `scripts/` | Repo lint tooling: `lint-shell.sh`, run by pre-commit (`.pre-commit-config.yaml`), and `claude-stop-lint.sh`, run by the Claude Code Stop hook (`.claude/settings.json`) |
| `TODO.md` | Repo TODO list |

Some repo-only files have to stay where their tool looks for them:
- `README.md` and `CLAUDE.md`
- `.pre-commit-config.yaml`
- `.shellcheckrc`, which shellcheck finds by walking up from each file
- `.config/wt.toml` (worktrunk)
- `.claude/` and `.mcp.json`

`helpers/`, `system/` and `machines/` are never deployed as files either, but
chezmoi reads them: `helpers/` through `output`, `system/` through `include`,
and `machines/` as symlink targets.
