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
# another full clone moves the one install there, and says so first. Safe
# to run again.
# It refuses, changing nothing (exit 2), to install from a linked git
# worktree (a worker's copy: its unmerged code would become the installed
# app) unless --force; and when an agent runs it (PM_AGENT, CLAUDECODE,
# ANTIGRAVITY_AGENT or CODEX_THREAD_ID set, the markers pm itself uses)
# from a worktree, to move an install that points at another checkout, or
# to --uninstall: --force does not change that for an agent, the user runs
# it. An agent may make a first install or run it again from the checkout
# the install already points at.
# An install from before the rename to SkillPM (~/.servicepm/app and the
# Antigravity folder plugins/servicepm): the host links are moved to
# ~/.skillpm/app, the old plugins/servicepm link is removed (Antigravity
# would load the plugin twice), and ~/.servicepm/app, when it is a link,
# is pointed at this checkout too, so a pm from before the rename still
# knows the installed app (pmtool/install_guard.py).
# Pass --claude, --codex or --antigravity to link only those hosts.
# --uninstall removes only these links, the old ones included, and only
# those that point at this checkout (directly, or through an app link that
# points at it); it says which it left and why. pm's data (~/.skillpm,
# ~/.servicepm, ~/.claude/pm) is never touched. `pm home status` says
# where the data is.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

install_codex=1
install_claude=1
install_antigravity=1
uninstall=0
force=0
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
    --force) force=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--claude] [--codex] [--antigravity] [--uninstall] [--force]"
      echo "With no host flags, installs for Claude Code, Codex and Antigravity."
      echo "The one install is ~/.skillpm/app, a link to this checkout; each host"
      echo "gets a link to it, and ~/.local/bin/pm runs it."
      echo "--uninstall removes those links only, and only the ones that point at this"
      echo "checkout (with host flags: those hosts' links); your data is left as it is."
      echo "--force installs from a linked git worktree (refused without it); it does"
      echo "nothing for an agent, which may not install from a worktree, move the"
      echo "install or uninstall."
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (use --claude, --codex, --antigravity, --uninstall or --force)" >&2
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

# The variables that say an agent runs this: the same list, in the same
# order, as pmtool/plugin_trust.py's AGENT_ENVS (tests/test_install.py
# checks they agree).
AGENT_ENVS="PM_AGENT CLAUDECODE ANTIGRAVITY_AGENT CODEX_THREAD_ID"
agent=""
for v in $AGENT_ENVS; do
  if [ -n "${!v:-}" ]; then
    agent="$v"
    break
  fi
done

# real_dir PATH: PATH's real path when it is (or links to) a directory,
# else nothing.
real_dir() {
  (CDPATH= cd -P -- "$1" 2>/dev/null && pwd -P) || true
}

# A linked git worktree (git worktree add): its git dir is not the common
# one. A main checkout has a .git folder and needs no git; a .git file is a
# worktree or a clone made with --separate-git-dir, so git decides (and if
# git can't tell, it counts as a worktree: refused unless --force).
worktree_of=""
if [ -f "$here/.git" ]; then
  gitdirs="$(unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE; cd "$here" && git rev-parse --git-dir --git-common-dir 2>/dev/null)" || gitdirs=""
  gd="$(printf '%s\n' "$gitdirs" | sed -n 1p)"
  gcd="$(printf '%s\n' "$gitdirs" | sed -n 2p)"
  gd_real=""
  gcd_real=""
  if [ -n "$gd" ] && [ -n "$gcd" ]; then
    gd_real="$(cd "$here" && real_dir "$gd")"
    gcd_real="$(cd "$here" && real_dir "$gcd")"
  fi
  if [ -z "$gd_real" ] || [ -z "$gcd_real" ]; then
    worktree_of="an unknown checkout (git could not say)"
  elif [ "$gd_real" != "$gcd_real" ]; then
    case "$gcd_real" in
      */.git) worktree_of="${gcd_real%/.git}" ;;
      *) worktree_of="$gcd_real" ;;
    esac
  fi
fi

# refuse WHY TO-DO: the one sentence, then exit 2 with nothing changed.
refuse() {
  echo "install.sh: refused: $1. $2 Nothing was changed." >&2
  exit 2
}

if [ -n "$agent" ]; then
  agent_why="an agent is running this ($agent is set)"
  forced=""
  if [ "$force" -eq 1 ]; then
    forced=" (--force does not change this for an agent)"
  fi
  if [ "$uninstall" -eq 1 ]; then
    refuse "$agent_why, and removing the install's links is yours to do$forced" \
      "Run ./install.sh --uninstall yourself, at a terminal, in the checkout the install points at."
  fi
  if [ -n "$worktree_of" ]; then
    refuse "$agent_why from $here, a linked git worktree of $worktree_of: installing from it would make its unmerged code the installed app$forced" \
      "Merge the work, then ask the user to run ./install.sh in $worktree_of."
  fi
  for a in "$app" "$old_app"; do
    if [ -L "$a" ]; then
      cur="$(real_dir "$a")"
      if [ "$cur" != "$here" ]; then
        refuse "$agent_why, and it would move the install $a from ${cur:-$(readlink "$a") (which does not exist)} to $here$forced" \
          "Only the user moves the install: ask them to run ./install.sh in $here themselves, at a terminal."
      fi
    fi
  done
elif [ "$uninstall" -eq 0 ] && [ -n "$worktree_of" ] && [ "$force" -eq 0 ]; then
  refuse "$here is a linked git worktree of $worktree_of, and installing from it would make its unmerged code the installed app ($app)" \
    "Run ./install.sh in $worktree_of instead, or ./install.sh --force here if you mean to install this worktree."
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

# ours_through APP_LINK: whether a link through APP_LINK (~/.skillpm/app
# or ~/.servicepm/app) is this checkout's: installing (the app links were
# just pointed here), or the app link points at this checkout, or is gone
# (a link through it points at nothing).
ours_through() {
  if [ "$uninstall" -eq 0 ] || { [ ! -L "$1" ] && [ ! -e "$1" ]; }; then
    return 0
  fi
  [ -L "$1" ] && [ "$(real_dir "$1")" = "$here" ]
}

# unlink_ours REL TARGET: remove TARGET if it is a link to $here/REL, or to
# $app/REL or $old_app/REL while that app link is this checkout's (what
# this script made, before or after the rename to SkillPM, or the one
# before pm had a home of its own); else say why it is left.
unlink_ours() {
  local rel="$1" target="$2" dest
  if [ ! -L "$target" ]; then
    return 0
  fi
  dest="$(readlink "$target")"
  case "$dest" in
    "$here${rel:+/$rel}")
      rm -f "$target"
      echo "Removed $target"
      ;;
    "$app${rel:+/$rel}"|"$old_app${rel:+/$rel}")
      local via="${dest%"${rel:+/$rel}"}"
      if ours_through "$via"; then
        rm -f "$target"
        echo "Removed $target"
      else
        echo "Left $target (it goes through $via, which points at $(readlink "$via"), not at this checkout)"
      fi
      ;;
    *)
      echo "Left $target (it points at $dest, not at this checkout)"
      ;;
  esac
}

# unlink_app APP_LINK: remove the app link only when it points at this
# checkout; else say where it points and how to remove it.
unlink_app() {
  local a="$1" dest cur
  if [ ! -L "$a" ]; then
    return 0
  fi
  dest="$(readlink "$a")"
  cur="$(real_dir "$a")"
  if [ "$cur" = "$here" ]; then
    rm -f "$a"
    echo "Removed $a"
  elif [ -z "$cur" ]; then
    echo "Left $a (it points at $dest, which does not exist; if that checkout is gone, remove the link yourself: rm $a)"
  else
    echo "Left $a (it points at $cur, not at this checkout; run ./install.sh --uninstall in $cur to remove it)"
  fi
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
    unlink_app "$app"
    unlink_app "$old_app"
  fi
  echo "Your data is left as it is (\`pm home status\` says where it is)."
  exit 0
fi

for a in "$app" "$old_app"; do
  if [ -L "$a" ]; then
    cur="$(real_dir "$a")"
    if [ "$cur" != "$here" ]; then
      echo "Moving the install $a from ${cur:-$(readlink "$a") (which does not exist)} to $here (to move it back, run ./install.sh in ${cur:-that checkout})."
    fi
  fi
done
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
