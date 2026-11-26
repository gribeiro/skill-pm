#!/usr/bin/env bash
# Links skills/pm into ~/.claude/skills so edits in this repo take effect directly.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target="$HOME/.claude/skills/pm"
mkdir -p "$HOME/.claude/skills"
if [ -e "$target" ] && [ ! -L "$target" ]; then
  backup="$target.bak.$(date +%Y%m%d%H%M%S)"
  mv "$target" "$backup"
  echo "Moved existing skill to $backup"
fi
ln -sfn "$here/skills/pm" "$target"
echo "Linked $target -> $here/skills/pm"
