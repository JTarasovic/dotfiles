#!/usr/bin/env bash
# snapshot-machine.sh — copy this machine's unmanaged, per-machine configs into
# machines/<hostname>/ for staging. chezmoi never deploys machines/ (see
# .chezmoiignore); the snapshots exist so configs that differ per machine (mise
# first) can be compared and later consolidated into a managed template.
#
# Usage: scripts/snapshot-machine.sh
# Copies whatever exists (missing paths are skipped, so it runs on any OS),
# normalises line endings to LF, then scans the copies for likely secrets.
# Review the result with `git diff` before committing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
HOST="$(hostname | cut -d. -f1)"
DEST="$REPO_ROOT/machines/$HOST"

# "snapshot name|source path"
# Never add ~/.config/chezmoi/chezmoi.toml: it holds API keys. This repo is
# public — anything added here gets published, so keep work details out.
SOURCES=(
    "mise.toml|$HOME/.config/mise/config.toml"
)

copied=()
for entry in "${SOURCES[@]}"; do
    name="${entry%%|*}"
    src="${entry#*|}"
    [[ -f $src ]] || continue
    mkdir -p "$(dirname "$DEST/$name")"
    sed 's/\r$//' "$src" > "$DEST/$name"
    copied+=("$DEST/$name")
    echo "  $name <- $src"
done

if ((${#copied[@]} == 0)); then
    echo "Nothing to snapshot on $HOST."
    exit 0
fi

echo "Snapshot written to machines/$HOST/"

# Cheap secret tripwire. Not exhaustive — still read the diff.
SECRET_RE='(api[_-]?key|secret|password|passwd)["'\'' ]*[:=]|gh[opsu]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY'
if grep -n -I -i -E "$SECRET_RE" "${copied[@]}"; then
    echo "✗ Possible secrets above — redact before committing." >&2
    exit 1
fi
