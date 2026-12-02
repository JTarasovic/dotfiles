#!/usr/bin/env bash
# lint-shell.sh — single source of truth for shell guardrails in this repo.
#
# Called by:
#   - pre-commit framework:    pre-commit run shell-guardrails
#   - Claude Code Stop hook:   meta/scripts/claude-stop-lint.sh
#
# Usage: meta/scripts/lint-shell.sh [--list]
#   --list   Print which files are in each linting bucket, then exit (no checks run).
#
# Policy (enforced):
#   - shellcheck --severity=warning on plain bash/sh scripts and rendered templates.
#   - shfmt -d (check-only, never modifies files) on plain bash/sh scripts.
#   - Zsh files: render-only validation via `chezmoi cat` (shellcheck has no zsh support).
#   - jq modules/programs under private_dot_config/jq: compile check (rendered first).
#   - shfmt is NOT run on rendered templates (diffs can't be applied back to source).
#   - Vendored/third-party files are skipped.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# ── Config ────────────────────────────────────────────────────────────────────

# Files excluded from linting (vendored or otherwise intentionally skipped).
# Paths are relative to REPO_ROOT.
VENDORED=(
    "private_dot_local/bin/executable_rofi-power-menu"
)

# shfmt flags — match the user's existing cmetf function
SHFMT_FLAGS=(-d -s -bn -i 4 -ci -sr)

# Render from THIS checkout, not chezmoi's configured sourceDir — otherwise a
# git worktree lints the main checkout's templates instead of its own.
CHEZMOI=(chezmoi -S "$REPO_ROOT")

# ── Helpers ───────────────────────────────────────────────────────────────────

LIST_ONLY=false
[[ ${1:-} == "--list" ]] && LIST_ONLY=true

fail=0

# Required tools: fail fast with one clear message instead of a
# "command not found" per file.
if [[ $LIST_ONLY == false ]]; then
    missing=()
    for tool in shellcheck shfmt chezmoi jq; do
        command -v "$tool" > /dev/null 2>&1 || missing+=("$tool")
    done
    if ((${#missing[@]} > 0)); then
        echo "✗ Shell guardrails FAILED — required tools not found: ${missing[*]}"
        echo "  Install with: mise use -g ${missing[*]}"
        exit 1
    fi
fi

is_vendored() {
    local rel="$1"
    for v in "${VENDORED[@]}"; do
        [[ $rel == "$v" ]] && return 0
    done
    return 1
}

get_shebang_dialect() {
    local file="$1"
    local line
    line=$(head -1 "$file")
    case "$line" in
        *zsh*) echo "zsh" ;;
        *bash*) echo "bash" ;;
        *"env sh"* | *"/bin/sh"*) echo "sh" ;;
        *) echo "unknown" ;;
    esac
}

run_shellcheck_stdin() {
    local dialect="$1"
    shift 1
    # Pass "$@" directly — safe in bash 3.2 even when empty (unlike "${arr[@]}" on empty local arrays)
    if ! shellcheck --severity=warning -s "$dialect" "$@" - 2>&1; then
        echo "  ↳ Fix the issue in the source template (above is output of rendered file)"
        return 1
    fi
}

lint_plain_file() {
    local f="$1"
    local rel="${f#"$REPO_ROOT/"}"

    if is_vendored "$rel"; then
        echo "  SKIP (vendored): $rel"
        return 0
    fi

    local dialect
    dialect=$(get_shebang_dialect "$f")

    if [[ $LIST_ONLY == true ]]; then
        echo "  [$dialect] $rel"
        return 0
    fi

    case "$dialect" in
        zsh)
            echo "  SKIP (zsh — not lintable by shellcheck/shfmt): $rel"
            ;;
        bash | sh)
            echo "  Checking: $rel"
            if ! shellcheck --severity=warning "$f" 2>&1; then
                fail=1
            fi
            if ! shfmt "${SHFMT_FLAGS[@]}" "$f" 2>&1; then
                fail=1
            fi
            ;;
        *)
            echo "  SKIP (unknown shebang): $rel"
            ;;
    esac
}

# ── Bucket 1: Dev scripts (meta/scripts/*.sh) ────────────────────────────────

echo "── Dev scripts (meta/scripts/) ──"
while IFS= read -r f; do
    lint_plain_file "$f"
done < <(find "$REPO_ROOT/meta/scripts" -name "*.sh" | sort)
echo

# ── Bucket 2: Plain scripts (lint directly, no rendering) ─────────────────────

echo "── Plain scripts ──"

# helpers/*.sh
while IFS= read -r f; do
    lint_plain_file "$f"
done < <(find "$REPO_ROOT/helpers" -name "*.sh" | sort)

# private_dot_local/bin/executable_* (skip .tmpl variants)
while IFS= read -r f; do
    [[ $f == *.tmpl ]] && continue
    lint_plain_file "$f"
done < <(find "$REPO_ROOT/private_dot_local/bin" -name "executable_*" | sort)
echo

# ── Bucket 3: Rendered templates (shellcheck only) ───────────────────────────

echo "── Rendered templates (shellcheck, no shfmt) ──"

# Templates are rendered from their source files with `execute-template` rather
# than `chezmoi cat <target>`: a target ignored on this OS (e.g. zsh on Windows)
# isn't managed, so `cat` would fail, but its template should still render.
render_template() {
    "${CHEZMOI[@]}" execute-template < "$REPO_ROOT/$1"
}

# Format: "source_template|dialect[|--extra-flag ...]" (source path relative to REPO_ROOT)
TEMPLATES=(
    "dot_bashrc.tmpl|bash|--exclude=SC2154"
    "dot_bash_profile.tmpl|bash"
    "dot_env.sh.tmpl|sh"
    "private_dot_local/bin/executable___chezmoi_post_apply.tmpl|bash"
)

for entry in "${TEMPLATES[@]}"; do
    IFS='|' read -r target dialect extra_flags <<< "${entry}|"

    if [[ $LIST_ONLY == true ]]; then
        echo "  [render:$dialect] $target"
        continue
    fi

    echo "  Checking: $target (rendered as $dialect)"

    # Render first: capture stdout only; stderr goes to terminal so render errors are visible
    # and distinguishable from shellcheck findings (V2 fix).
    local_rendered=$(render_template "$target") || {
        echo "  ✗ FAIL: template rendering error (see above)"
        fail=1
        continue
    }

    # Split extra_flags into an array so multi-flag entries work (e.g. "--exclude=A --exclude=B").
    # read -ra is safe here: we only reach this branch when extra_flags is non-empty (V3 fix).
    if [[ -n ${extra_flags:-} ]]; then
        read -ra extra_arr <<< "$extra_flags"
        if ! printf '%s\n' "$local_rendered" | run_shellcheck_stdin "$dialect" "${extra_arr[@]}"; then
            fail=1
        fi
    else
        if ! printf '%s\n' "$local_rendered" | run_shellcheck_stdin "$dialect"; then
            fail=1
        fi
    fi
done
echo

# ── Bucket 4: Zsh — render/parse validation only ────────────────────────────

echo "── Zsh render validation (no shellcheck/shfmt) ──"

ZSH_TEMPLATES=(
    "dot_zshrc.tmpl"
)

for target in "${ZSH_TEMPLATES[@]}"; do
    if [[ $LIST_ONLY == true ]]; then
        echo "  [render:zsh] $target"
        continue
    fi

    echo "  Render-check: $target"
    if ! render_template "$target" > /dev/null 2>&1; then
        echo "  ✗ FAIL: 'chezmoi execute-template < $target' failed — template rendering error"
        fail=1
    fi
done
echo

# ── Bucket 5: jq modules and programs — compile check ───────────────────────

echo "── jq (compile check) ──"

# ~/.config/jq holds shared modules at its top level and programs in
# subdirectories. Render the tree into a temp lib so templated modules resolve,
# then compile each with no input: jq compiles the whole program (imports
# included) before reading stdin, so errors surface without the program
# running. A program fed --arg/--argjson values declares them in a header line,
# `# args: $name ...`; only those are bound, so a misspelled variable still
# fails.
JQ_SRC="$REPO_ROOT/private_dot_config/jq"
jq_lib=$(mktemp -d)
trap 'rm -rf "$jq_lib"' EXIT

while IFS= read -r f; do
    rel=${f#"$JQ_SRC/"}
    if [[ $LIST_ONLY == true ]]; then
        echo "  [jq] private_dot_config/jq/$rel"
        continue
    fi
    out="$jq_lib/${rel%.tmpl}"
    mkdir -p "$(dirname "$out")"
    if [[ $f == *.tmpl ]]; then
        render_template "private_dot_config/jq/$rel" > "$out" || {
            echo "  ✗ FAIL: template rendering error: $rel"
            fail=1
        }
    else
        cp "$f" "$out"
    fi
done < <(find "$JQ_SRC" -type f | sort)

if [[ $LIST_ONLY == false ]]; then
    while IFS= read -r f; do
        rel=${f#"$jq_lib/"}
        echo "  Checking: private_dot_config/jq/$rel"
        if [[ $rel == */* ]]; then
            jq_args=()
            for v in $(sed -n 's/^# args://p' "$f"); do
                jq_args+=(--arg "${v#\$}" "")
            done
            jq_args+=(-f "$f")
        else
            jq_args=("import \"${rel%.jq}\" as _; .")
        fi
        if ! jq -L "$jq_lib" "${jq_args[@]}" < /dev/null 2>&1; then
            fail=1
        fi
    done < <(find "$jq_lib" -name '*.jq' | sort)
fi
echo

# ── Result ────────────────────────────────────────────────────────────────────

[[ $LIST_ONLY == true ]] && exit 0

if [[ $fail -ne 0 ]]; then
    echo "✗ Shell guardrails FAILED — fix the issues above before committing."
    exit 1
else
    echo "✓ Shell guardrails passed."
fi
