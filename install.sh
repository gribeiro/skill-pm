#!/usr/bin/env bash
# Links skills/pm into ~/.claude/skills and bin/pm into ~/.local/bin, so
# edits in this repo take effect directly. Safe to run again.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# link SOURCE TARGET: symlink TARGET -> SOURCE, backing up a real file/dir.
link() {
  local src="$1" target="$2"
  mkdir -p "$(dirname "$target")"
  if [ -e "$target" ] && [ ! -L "$target" ]; then
    local backup
    backup="$target.bak.$(date +%Y%m%d%H%M%S)"
    mv "$target" "$backup"
    echo "Moved existing $target to $backup"
  fi
  ln -sfn "$src" "$target"
  echo "Linked $target -> $src"
}

link "$here/skills/pm" "$HOME/.claude/skills/pm"
link "$here/bin/pm" "$HOME/.local/bin/pm"

case ":${PATH:-}:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: $HOME/.local/bin is not on your PATH; add it to use \`pm\`." ;;
esac
