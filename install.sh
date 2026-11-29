#!/usr/bin/env bash
# Installs SkillPM once, under its own home, and gives each host a thin
# link to that one install:
#   ~/.skillpm/app                    -> this checkout (the one install)
#   ~/.claude/skills/pm               -> ~/.skillpm/app/skills/pm (Claude Code)
#   ~/.agents/skills/pm               -> ~/.skillpm/app/skills/pm (Codex)
#   ~/.gemini/config/plugins/skillpm  -> ~/.skillpm/app (Antigravity)
#   ~/.local/bin/pm                   -> ~/.skillpm/app/bin/pm
# The install is a link, not a copy, so edits in this checkout take effect
# directly (run from the checkout, as before); running install.sh from
# another checkout moves the one install there. Safe to run again.
# An install from before the rename to SkillPM (~/.servicepm/app and the
# Antigravity folder plugins/servicepm): the host links are moved to
# ~/.skillpm/app, the old plugins/servicepm link is removed (Antigravity
# would load the plugin twice), and ~/.servicepm/app, when it is a link,
# is pointed at this checkout too, so a pm from before the rename still
# knows the installed app (pmtool/install_guard.py).
# Pass --claude, --codex or --antigravity to link only those hosts.
# --uninstall removes only these links, the old ones included (and only
# when they still point at the install or this checkout); pm's data
# (~/.skillpm, ~/.servicepm, ~/.claude/pm) is never touched. `pm home
# status` says where the data is.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

install_codex=1
install_claude=1
install_antigravity=1
uninstall=0
hosts_given=0
for arg in "$@"; do
  case "$arg" in
    --codex|--claude|--antigravity)
      if [ "$hosts_given" -eq 0 ]; then
        install_codex=0
        install_claude=0
        install_antigravity=0
        hosts_given=1
      fi
      case "$arg" in
        --codex) install_codex=1 ;;
        --claude) install_claude=1 ;;
        --antigravity) install_antigravity=1 ;;
      esac
      ;;
    --uninstall) uninstall=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--claude] [--codex] [--antigravity] [--uninstall]"
      echo "With no host flags, installs for Claude Code, Codex and Antigravity."
      echo "The one install is ~/.skillpm/app, a link to this checkout; each host"
      echo "gets a link to it, and ~/.local/bin/pm runs it."
      echo "--uninstall removes those links only (with host flags: those hosts' links);"
      echo "your data is left as it is."
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (use --claude, --codex, --antigravity or --uninstall)" >&2
      exit 2
      ;;
  esac
done

# Everything below links under $HOME: refuse an unset or empty HOME (cron,
# env -i, some sudo or launchd setups), "/", a relative path or a path that
# is not a directory, rather than writing into /.agents, /.claude, /.gemini,
# /.local, or making links whose relative text resolves from each link's
# own folder (so they all dangle).
if [ -z "${HOME:-}" ]; then
  echo "install.sh: HOME is not set; set it to your home directory and run again." >&2
  exit 2
fi
case "$HOME" in
  /*) ;;
  *)
    echo "install.sh: HOME ($HOME) is a relative path; set it to the full path of your home directory and run again." >&2
    exit 2
    ;;
esac
if [ ! -d "$HOME" ]; then
  echo "install.sh: HOME ($HOME) is not a directory; set it to your home directory and run again." >&2
  exit 2
fi
home_real="$(CDPATH= cd -- "$HOME" && pwd -P)"
if [ -z "${home_real//\//}" ]; then  # "/" or "//"
  echo "install.sh: HOME is /; set it to your home directory and run again." >&2
  exit 2
fi

app="$HOME/.skillpm/app"
old_app="$HOME/.servicepm/app"   # the install link before the rename
agy="$HOME/.gemini/config/plugins/skillpm"
old_agy="$HOME/.gemini/config/plugins/servicepm"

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

# unlink_ours REL TARGET: remove TARGET if it is a link to $app/REL, to
# $old_app/REL or to $here/REL (what this script made, before or after the
# rename to SkillPM, or the one before pm had a home of its own).
unlink_ours() {
  local rel="$1" target="$2" dest
  if [ ! -L "$target" ]; then
    return 0
  fi
  dest="$(readlink "$target")"
  case "$dest" in
    "$app${rel:+/$rel}"|"$old_app${rel:+/$rel}"|"$here${rel:+/$rel}")
      rm -f "$target"
      echo "Removed $target"
      ;;
    *)
      echo "Left $target (it points at $dest, not at this install)"
      ;;
  esac
}

if [ "$uninstall" -eq 1 ]; then
  if [ "$install_codex" -eq 1 ]; then
    unlink_ours "skills/pm" "$HOME/.agents/skills/pm"
  fi
  if [ "$install_claude" -eq 1 ]; then
    unlink_ours "skills/pm" "$HOME/.claude/skills/pm"
  fi
  if [ "$install_antigravity" -eq 1 ]; then
    unlink_ours "" "$agy"
    unlink_ours "" "$old_agy"
  fi
  if [ "$hosts_given" -eq 0 ]; then
    unlink_ours "bin/pm" "$HOME/.local/bin/pm"
    for a in "$app" "$old_app"; do
      if [ -L "$a" ]; then
        rm -f "$a"
        echo "Removed $a"
      fi
    done
  fi
  echo "Your data is left as it is (\`pm home status\` says where it is)."
  exit 0
fi

link "$here" "$app"
if [ -L "$old_app" ] && [ "$(readlink "$old_app")" != "$here" ]; then
  ln -sfn "$here" "$old_app"
  echo "Linked $old_app -> $here (the install link from before the rename, kept for older pm versions)"
fi
if [ "$install_codex" -eq 1 ]; then
  link "$app/skills/pm" "$HOME/.agents/skills/pm"
fi
if [ "$install_claude" -eq 1 ]; then
  link "$app/skills/pm" "$HOME/.claude/skills/pm"
fi
if [ "$install_antigravity" -eq 1 ]; then
  link "$app" "$agy"
  # The folder before the rename: Antigravity would load the plugin twice.
  unlink_ours "" "$old_agy"
  if [ -e "$old_agy" ] && [ ! -L "$old_agy" ]; then
    echo "Note: $old_agy is not a link this script made; left as it is (remove it if it is an old copy of this plugin)."
  fi
fi
link "$app/bin/pm" "$HOME/.local/bin/pm"

case ":${PATH:-}:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Note: $HOME/.local/bin is not on your PATH; add it to use \`pm\`." ;;
esac
# An older home (pmtool/home.py's older_homes) still holding unmoved data,
# while the SkillPM home holds none.
if [ ! -e "$HOME/.skillpm/pm.db" ] && [ ! -e "$HOME/.skillpm/migrated.json" ]; then
  for old in .servicepm .claude/pm; do
    if [ -e "$HOME/$old/pm.db" ] && [ ! -e "$HOME/$old/moved.json" ]; then
      echo "Note: your data is still in ~/$old; run \`pm home migrate --dry-run\`, then \`pm home migrate\`, to move it to ~/.skillpm."
      break
    fi
  done
fi
