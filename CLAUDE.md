# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Repo Is

This is a [chezmoi](https://chezmoi.io) dotfiles repository managing shell configuration, editor setup, and system tooling across macOS, Linux, and Windows.

## Critical Rule: Edit Source, Never Target

**Never edit a file that chezmoi manages directly in `$HOME`.** Always edit the source file in this repo, then apply. Editing the target file directly will be overwritten on the next `chezmoi apply`.

To check whether a file is managed: `chezmoi managed | grep <path>`. If it's listed, find the corresponding source file in this repo (reverse the naming conventions below) and edit that instead.

## Key Commands

```bash
chezmoi diff                              # preview what would change before applying
chezmoi -w /path/to/worktree diff         # diff against a specific worktree
chezmoi apply                             # apply all managed files to $HOME
chezmoi apply ~/.zshrc                    # apply a single file
chezmoi execute-template < dot_zshrc.tmpl # render a template to stdout
chezmoi git -- <args>                     # run git in the source directory
```

After editing template files, run `chezmoi diff` to verify the rendered output before `chezmoi apply`.

The shell functions `cmet` and `cmetf` (defined in `.chezmoitemplates/functions.tmpl`) are short aliases for `chezmoi execute-template` and its formatted variant.

## File Naming Conventions

chezmoi maps source filenames to their destinations via prefixes:

| Prefix | Meaning |
|---|---|
| `dot_` | Prepend `.` (e.g. `dot_zshrc` → `~/.zshrc`) |
| `private_` | Set permissions to 600/700 |
| `executable_` | Set permissions to 755 |
| `create_` | Create the file only if it doesn't exist |
| `.tmpl` suffix | Render as Go template before writing |
| `symlink_` | Create as a symlink |

Prefixes compose: `private_dot_config/` → `~/.config/` with 700 permissions.

## Template Architecture

Templates use Go's `text/template` with chezmoi's extra functions (`lookPath`, `output`, `stat`, `dig`, `lastpass`, etc.).

**Template data variables** (from `.chezmoi.toml.tmpl`):
- `.email`, `.fullname` — prompted on first init
- `.chezmoi.os` — `"darwin"`, `"linux"`, or `"windows"`
- `.chezmoi.homeDir` — user home directory
- `.chezmoi.sourceDir` — path to this source repo

**Shared partials** in `.chezmoitemplates/`:
- `aliases.tmpl` — shell aliases, OS- and tool-conditional
- `functions.tmpl` — shell functions, tool-conditional

Both are included in `dot_zshrc.tmpl` via `{{ template "aliases.tmpl" . }}`.

**Conditional inclusion pattern** used throughout:
```
{{ if lookPath "kubectl" -}}
... kubectl-specific config ...
{{- else -}}
# kubectl aliases omitted
{{- end }}
```

This means the rendered shell files adapt to whatever tools are installed at apply time.

## Key Files

- `.chezmoi.toml.tmpl` — chezmoi config: prompts for user data, sets `data.*` variables, registers the post-apply hook
- `.chezmoiexternal.toml` — external files fetched from URLs (delta themes, rofi themes, zsh plugins)
- `.chezmoiignore` — files excluded from management; OS-conditional (Linux-only files are excluded on macOS and Windows)
- `helpers/` — shell scripts executed at template render time via `{{ output "helpers/..." }}`; not deployed to `$HOME`
- `private_dot_local/bin/executable___chezmoi_post_apply.tmpl` — post-apply hook that regenerates zsh completions for installed tools
- `meta/` — everything that is not a dotfile and that chezmoi never reads (see `meta/README.md`):
  - `meta/mail/`: `mailtool`, the Python tool for the aerc/mbsync Maildir
  - `meta/scripts/`: lint tooling, run by pre-commit and by the Claude Stop hook
  - `meta/TODO.md`

  chezmoi ignores `meta/` entirely. `helpers/`, `system/` and `machines/` are different: chezmoi reads them through `output`, `include` and symlinks. Put new repo-only files here, not at the top level, unless a tool requires them at the root (`.pre-commit-config.yaml`, `.shellcheckrc`, `.config/wt.toml`).

## OS Handling

Many template blocks are gated on `{{ if (eq .chezmoi.os "darwin") }}` / `{{ if (eq .chezmoi.os "linux") }}`.

`.chezmoiignore` has three OS blocks: Linux-only (excluded on non-Linux), not-on-Windows, and Windows-only (excluded on non-Windows). A directory pattern like `.config/rofi/` does not cover `.chezmoiexternal.toml` entries beneath it; add `dir/**` as well.

`run_` scripts live under `.chezmoiscripts/<os>/`, and each OS directory is ignored on the other OSes. The Linux scripts in `.chezmoiscripts/linux/` keep their in-template OS/`lookPath` guards as a second check.

### Windows

- Windows-only scripts live in `.chezmoiscripts/windows/` (PowerShell, run by `pwsh -NoProfile` via `[interpreters.ps1]` in `.chezmoi.toml.tmpl`):
  - `run_once_before_10-windows-env.ps1` sets User `XDG_CONFIG_HOME=%USERPROFILE%\.config` so nvim, gh, etc. read `~/.config` like on Linux (and migrates gh's `hosts.yml` from `%APPDATA%`), and appends `%LOCALAPPDATA%\mise\shims` to the User PATH so template `lookPath` checks and GUI apps find mise tools outside a mise-activated shell. It is idempotent; editing it re-runs it.
  - `run_after_20-pwsh-profile-shim.ps1.tmpl` makes pwsh's `$PROFILE.CurrentUserAllHosts` a one-line shim that dot-sources the managed `~/.config/powershell/profile.ps1` (Documents may be OneDrive-redirected, so the profile path can't be a chezmoi target). The profile dir is resolved at `chezmoi init` into `data.windows.pwsh_profile_dir`. The script renders empty, so chezmoi skips it, while the shim is correct, and it repairs the shim on any apply where it isn't. Machine-specific lines go in the unmanaged `profile.local.ps1`.
- App-rewritten JSON (Windows Terminal `settings.json`, `~/.claude/settings.json`) is managed with `modify_` templates that own only specific keys and pass the file through untouched when those already match. Keep work- or machine-specific Claude settings (`permissions`, `autoMode`, plugins) out of the template; this repo is public.
- The Windows Terminal Nord scheme (`Fragments/nord/nord.json.tmpl`) renders from `.chezmoidata/colors.toml`, except its custom `#05080A` background.
- Git Bash inherits the Windows PATH: `.env.sh` only prepends `~/.local/bin` there instead of rebuilding PATH via `helpers/path.sh`.
- `.gitattributes` forces LF so `core.autocrlf` can't check scripts out as CRLF.
- `~/.gitconfig` ends with `[include] path = ~/.gitconfig.local` (unmanaged) for per-machine overrides such as a work email.

## mise (`machines/` and the shared baseline)

Like the nvim lockfile, mise config is symlinked into the source dir so mise's own writes (`mise use -g`, `mise unuse -g`, `mise settings set`) land in the repo for review and commit; no `chezmoi add` or `apply` needed:

| Target | Symlink to (source) | Holds |
|---|---|---|
| `~/.config/mise/conf.d/baseline.toml` | `private_dot_config/mise/conf.d/.baseline.toml` | Tools the managed config depends on, on every machine. Tools Linux/macOS get from the system package manager are `os = ["windows"]`. |
| `~/.config/mise/config.toml` | `machines/<hostname>/mise.toml` | Everything per-machine (toolchains, LSPs, extras, machine-specific settings). |

- mise loads `conf.d/` first and `config.toml` overrides it. `mise use -g <tool>` edits whichever file already defines the tool, else `config.toml`; keep each tool in only one of the two.
- `<hostname>` is `.chezmoi.hostname`. A machine with no `machines/<hostname>/mise.toml` keeps its own unmanaged `config.toml` (`.chezmoiignore`). To opt a machine in (this repo is public, so read the diff for secrets first), then `chezmoi apply` to swap the file for the symlink:

```sh
h=$(chezmoi execute-template '{{ .chezmoi.hostname }}'); mkdir -p "machines/$h" && cp ~/.config/mise/config.toml "machines/$h/mise.toml"
```

- Linux keeps `jq` and `fd` from pacman even though the baseline also installs them: the sway/systemd session PATH has no mise shims, and waybar scripts call `jq`.

## Benchmarking

`hyperfine` (2.x) is in the mise baseline on every machine; prefer it over `time` loops for timing scripts and commands. 2.0 changed several defaults, so older docs and blog posts mislead:

- **No shell by default** (`-N`): commands are executed directly. That's the most accurate mode for short commands, but there is no `~`, `$VAR`, pipe or shebang dispatch, so on Windows run a script as `sh "$HOME/.local/bin/foo"` and let the calling shell expand the path.
- **Shell syntax** needs `--shell=bash`; its startup is calibrated and subtracted but adds noise. `-S` is the *platform* shell, which is `cmd.exe` on Windows.
- **Hooks always use a shell**: `--setup` (once per command), `--prepare`/`--conclude` (around every run) and `--cleanup` run in `--shell` if given, otherwise the platform shell, so `cmd.exe` syntax on Windows.
- **I/O**: stdin is `/dev/null` (`--input FILE` to feed a payload); stdout is discarded (`--output=pipe` if the tool behaves differently on `/dev/null`, `--show-output` to debug).
- **Comparisons**: with several commands the first is the baseline (`--reference` is gone); label each with `-n`. `-L var a,b` expands `{var}` into one benchmark per value.
- **Runs**: auto-sized to ~3 s (min 10); `--warmup N` first, `-r N` to fix the count.
- **Metrics**: Windows measures wall-clock only by default; `--metrics time` adds user/system/CPU. `--export-markdown` / `--export-json` (JSON schema changed in 2.0) save results.

```sh
# before/after for a statusline change, fed a captured payload
hyperfine --warmup 3 --input payload.json \
    -n before "sh $HOME/.local/bin/claude-statusline" \
    -n after "sh ./private_dot_local/bin/executable_claude-statusline"
```

## Secrets

Secrets live outside this public repo, in a private sops repo cloned to `~/.local/share/secrets` (`personal.yaml`), encrypted to YubiKeys (touch), the TPM (PIN) and an offline backup age key. The hardware setup isn't finished yet: see `meta/docs/plans/credentials.md`. Nothing secret is rendered into dotfiles or `chezmoi.toml`.

- **Unattended consumers** (mbsync, aerc, the waybar weather module) read the Secret Service with `secret-tool lookup`. `.chezmoiscripts/linux/run_onchange_after_secrets-seed.sh.tmpl` fills it from the `keyring` list in `personal.yaml`, re-running only when that file changes. It renders empty until the file exists, so the first apply on a new machine seeds nothing.
- **Interactive tools** get secrets through `with-secret VAR[,VAR] -- cmd`, which decrypts the `env` map of `personal.yaml` into that one process only.
- Don't export tokens from shell startup files; agents inherit the environment.

## Neovim Config

See `private_dot_config/nvim/CLAUDE.md` for full Neovim documentation (plugins, LSP, linters, keybindings, version management).
