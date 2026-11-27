#!/usr/bin/env bash
# Links skills/pm into the Claude Code and Codex skills folders, this repo into
# ~/.gemini/config/plugins/servicepm (Antigravity), and bin/pm into
# ~/.local/bin, so edits in this repo take effect directly. Safe to run again.
# Pass --claude, --codex or --antigravity to install for only one host.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

install_codex=1
install_claude=1
install_antigravity=1
if [ $# -gt 0 ]; then
  install_codex=0
  install_claude=0
  install_antigravity=0
  for arg in "$@"; do
    case "$arg" in
      --codex) install_codex=1 ;;
      --claude) install_claude=1 ;;
      --antigravity) install_antigravity=1 ;;
      -h|--help)
        echo "Usage: ./install.sh [--claude] [--codex] [--antigravity]"
        echo "With no flags, installs for Claude Code, Codex and Antigravity."
        exit 0
        ;;
      *)
        echo "Unknown option: $arg (use --claude, --codex or --antigravity)" >&2
        exit 2
        ;;
    esac
  done
fi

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

if [ "$install_codex" -eq 1 ]; then
  link "$here/skills/pm" "$HOME/.agents/skills/pm"
fi
if [ "$install_claude" -eq 1 ]; then
  link "$here/skills/pm" "$HOME/.claude/skills/pm"
fi
if [ "$install_antigravity" -eq 1 ]; then
  link "$here" "$HOME/.gemini/config/plugins/servicepm"
fi
link "$here/bin/pm" "$HOME/.local/bin/pm"

case ":${PATH:-}:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: $HOME/.local/bin is not on your PATH; add it to use \`pm\`." ;;
esac
