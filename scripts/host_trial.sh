#!/usr/bin/env bash
# Prepares a SkillPM host trial (docs/hosts-checklist.md): a small
# throwaway git project with real code and tests, a pm home of its own
# (PM_HOME and PM_DB inside the trial folder), a `pm` wrapper that only
# ever uses that home, and the exact prompt to paste into each host.
#
#   scripts/host_trial.sh [--dir DIR] [--dry-run] [--host HOST ...]
#                         [--cli-runner auto|codex|claude|none]
#                         [--cli-model ID] [--port N] [--pm PATH]
#                         [--allow-real-agent]
#   scripts/host_trial.sh --clean DIR
#
# It never starts a host (codex, Antigravity, claude) and never runs
# install.sh against your real HOME: the install check runs with HOME set
# to a folder inside the trial. It refuses a trial folder in your home
# folder itself or inside ~/.skillpm, ~/.servicepm, ~/.claude (with
# ~/.claude/pm), ~/.codex, ~/.gemini, ~/.agents or ~/.local. The trial
# project's Insights analyst is off (insights.auto false): closing its
# sprint starts no paid analyst run. --dry-run prints the plan and writes
# nothing.
# With the codex runner and no --cli-model, Codex says which models to
# register: `pm model discover codex --register` (codex debug models runs
# no model) in the trial's pm home, and task 3 goes to the first one in
# Codex's order; with no list it falls back to claude.
# --allow-real-agent lets this trial's host session start real paid agents
# (pm worker launch's codex or claude, on your login): pm otherwise
# refuses a real agent from the trial's temporary pm home. Only you can
# give it: it is refused from an agent session or without a terminal.
# --clean DIR removes a trial made by this script: its board server, the
# worker worktrees git registered for its project, and DIR.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
dir=""
dry=0
clean=""
hosts=()
cli_runner="auto"
cli_model=""
port=8790
pm_entry=""
allow_real=0

usage() {
  sed -n '2,30p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

die() {
  echo "host_trial.sh: $*" >&2
  exit 2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dir) [ $# -ge 2 ] || die "--dir needs a folder"; dir="$2"; shift 2 ;;
    --dry-run) dry=1; shift ;;
    --clean) [ $# -ge 2 ] || die "--clean needs the trial folder"; clean="$2"; shift 2 ;;
    --host)
      [ $# -ge 2 ] || die "--host needs codex, antigravity or claude-code"
      case "$2" in
        codex|antigravity|claude-code) hosts+=("$2") ;;
        *) die "unknown host $2 (use codex, antigravity or claude-code)" ;;
      esac
      shift 2 ;;
    --cli-runner)
      [ $# -ge 2 ] || die "--cli-runner needs auto, codex, claude or none"
      case "$2" in
        auto|codex|claude|none) cli_runner="$2" ;;
        *) die "unknown runner $2 (use auto, codex, claude or none)" ;;
      esac
      shift 2 ;;
    --cli-model) [ $# -ge 2 ] || die "--cli-model needs a model id"; cli_model="$2"; shift 2 ;;
    --port)
      [ $# -ge 2 ] || die "--port needs a number"
      case "$2" in
        ''|*[!0-9]*) die "--port needs a number, got $2" ;;
      esac
      port="$2"; shift 2 ;;
    --allow-real-agent) allow_real=1; shift ;;
    --pm) [ $# -ge 2 ] || die "--pm needs the path of a pm entry point"; pm_entry="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done
[ ${#hosts[@]} -gt 0 ] || hosts=(codex antigravity claude-code)

command -v python3 >/dev/null 2>&1 || die "python3 is needed (3.9 or newer)"
command -v git >/dev/null 2>&1 || die "git is needed"

# --allow-real-agent is the user's act: pm's own agent markers
# (pmtool/plugin_trust.py, AGENT_ENVS) and a terminal on stdin. pm's guard
# trusts the trial.json this writes (pmtool/agent_guard.py, host_trial).
if [ "$allow_real" -eq 1 ]; then
  agent="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from pmtool import plugin_trust; print(plugin_trust.agent_problem() or "")' "$repo")" \
    || die "could not check for an agent session; --allow-real-agent not given"
  if [ -n "$agent" ]; then
    die "refusing --allow-real-agent: $agent; only you can let a trial start real agents: run this at your own terminal"
  fi
  [ -t 0 ] || die "refusing --allow-real-agent: stdin is not a terminal; only you can let a trial start real agents: run this at your own terminal"
fi

# Absolute path of $1 without needing it to exist (symlinks resolved).
abspath() {
  python3 -c 'import os, sys; print(os.path.realpath(os.path.abspath(os.path.expanduser(sys.argv[1]))))' "$1"
}

# The folders a trial must never be in: your home folder itself and the
# host and pm folders in it. Both $HOME and the password database's home
# count (a session can change HOME, not the latter); HOST_TRIAL_PROTECT
# (colon-separated) adds more homes, never removes one.
protected_homes() {
  python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)'
  if [ -n "${HOME:-}" ]; then
    case "$HOME" in /*) echo "$HOME" ;; esac
  fi
  if [ -n "${HOST_TRIAL_PROTECT:-}" ]; then
    printf '%s\n' "${HOST_TRIAL_PROTECT//:/$'\n'}"
  fi
}

# refuse_real_home PATH: exit 2 when PATH is a home folder or inside one
# of its pm or host folders.
refuse_real_home() {
  local target h hr sub
  target="$(abspath "$1")"
  [ "$target" != "/" ] || die "refusing / as the trial folder"
  while IFS= read -r h; do
    [ -n "$h" ] || continue
    hr="$(abspath "$h")"
    [ "$hr" != "/" ] || continue
    if [ "$target" = "$hr" ]; then
      die "refusing $1: it is your home folder ($hr); pick a folder of its own (the default is a new one under \$TMPDIR)"
    fi
    for sub in .skillpm .servicepm .claude .codex .gemini .agents .local; do
      case "$target/" in
        "$hr/$sub/"*)
          die "refusing $1: it is inside $hr/$sub, which holds your real pm data or host configuration" ;;
      esac
    done
  done < <(protected_homes)
}

# ------------------------------------------------------------- --clean

if [ -n "$clean" ]; then
  refuse_real_home "$clean"
  T="$(abspath "$clean")"
  [ -f "$T/trial.json" ] || die "$clean has no trial.json: not a trial made by host_trial.sh, left as it is"
  project="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["project"])' "$T/trial.json")"
  case "$project" in
    hosttrial-*) ;;
    *) die "trial.json names project $project, not a hosttrial-* one: left as it is" ;;
  esac
  if [ -x "$T/bin/pm-look" ]; then
    (cd "$T/project" 2>/dev/null && "$T/bin/pm-look" serve --stop) >/dev/null 2>&1 || true
    echo "Stopped the trial's board server (if it was running)."
  fi
  # Worker worktrees live in <host HOME>/projects/.pm-worktrees/<project>/
  # (the skill's fixed place): remove the ones git registered for this
  # trial's repository, and their folder when it is left empty.
  if [ -d "$T/project/.git" ]; then
    git -C "$T/project" worktree list --porcelain | sed -n 's/^worktree //p' | while IFS= read -r wt; do
      case "$wt" in
        */.pm-worktrees/"$project"/*)
          git -C "$T/project" worktree remove --force "$wt" && echo "Removed worktree $wt"
          rmdir "$(dirname "$wt")" 2>/dev/null && echo "Removed $(dirname "$wt")" || true
          ;;
      esac
    done
  fi
  rm -rf "$T"
  echo "Removed $T"
  exit 0
fi

# ------------------------------------------------------------- the plan

if [ -n "$dir" ]; then
  refuse_real_home "$dir"
  if [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
    die "$dir exists and is not empty; pick a new folder"
  fi
  T="$(abspath "$dir")"
else
  base="${TMPDIR:-/tmp}"
  base="${base%/}"
  refuse_real_home "$base/skillpm-trial.check"  # before mktemp makes it
  if [ "$dry" -eq 1 ]; then
    T="$(abspath "$base")/skillpm-trial.XXXXXX"
  else
    T="$(abspath "$(mktemp -d "$base/skillpm-trial.XXXXXX")")"
  fi
  refuse_real_home "$T"
fi

if [ -z "$pm_entry" ]; then
  pm_entry="$repo/bin/pm"
fi
pm_entry="$(abspath "$pm_entry")"
[ -f "$pm_entry" ] || die "no pm entry point at $pm_entry"

if [ "$cli_runner" = "auto" ]; then
  if command -v codex >/dev/null 2>&1; then
    cli_runner="codex"
  elif command -v claude >/dev/null 2>&1; then
    cli_runner="claude"
  else
    cli_runner="none"
  fi
fi
# Task 3's model: trial-cli with --cli-model or on claude; on codex with
# no --cli-model, the first model Codex's catalog lists (registered by
# pm model discover codex --register when the trial is made).
cli_name="trial-cli"
discover=0
cli_discovered=0
codex_exe=""
cli_note=""
if [ -z "$cli_model" ]; then
  case "$cli_runner" in
    codex) discover=1; codex_exe="$(command -v codex)" ;;
    claude) cli_model="sonnet" ;;
    *) cli_model="" ;;
  esac
fi

# No list from Codex: task 3 on claude as before, else on no runner.
no_codex_list() {
  cli_note=" (Codex did not give a model list)"
  cli_name="trial-cli"
  if command -v claude >/dev/null 2>&1; then
    cli_runner="claude"; cli_model="sonnet"
  else
    cli_runner="none"; cli_model=""
  fi
}

# discovered SLUG: task 3 goes to the model Codex listed first.
discovered() {
  cli_name="$1"; cli_model="$1"; cli_discovered=1
  cli_note=" (from Codex's catalog: pm model discover codex --register)"
}

# The dry run asks Codex for its list without registering anything (the
# codex this script found is named as PM_CODEX_BIN: the user's choice, and
# codex debug models runs no model).
if [ "$discover" -eq 1 ] && [ "$dry" -eq 1 ]; then
  slug="$(PM_CODEX_BIN="$codex_exe" python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from pmtool import codex_models; print(codex_models.first_from_codex() or "")' "$repo" 2>/dev/null)" || slug=""
  if [ -n "$slug" ]; then discovered "$slug"; else no_codex_list; fi
fi

stamp="$(basename "$T" | tr -c 'a-zA-Z0-9\n' '-' | tr 'A-Z' 'a-z' | sed 's/^skillpm-trial-//; s/-*$//')"
project="hosttrial-${stamp:-x}"
pmhome="$T/pmhome"
wt_root="$HOME/projects/.pm-worktrees/$project"
test_cmd="python3 -m unittest discover -s tests"
goal="Make textkit a little more useful, in three tasks: (1) top_words() ignores case and the punctuation around words (\"The cat, the hat.\" counts \"the\" twice), with tests; (2) a new function reading_time(text, wpm=200) in textkit/timing.py: whole minutes rounded up, 0 for empty text, with tests in tests/test_timing.py; (3) a command line, python3 -m textkit FILE (textkit/__main__.py), that prints the file's word count and its top 3 words, with a test in tests/test_cli.py."

# Which host links your real HOME has (read, never written).
link_state() {
  local path="$1" skill="$2"
  if [ -L "$path" ]; then
    if [ -f "$path/$skill" ]; then
      echo "linked -> $(readlink "$path")"
    else
      echo "broken link -> $(readlink "$path")"
    fi
  elif [ -e "$path" ]; then
    echo "present (not a link)"
  else
    echo "missing"
  fi
}
codex_link="$HOME/.agents/skills/pm"
claude_link="$HOME/.claude/skills/pm"
# Antigravity's plugin link: plugins/skillpm since the rename, else the
# plugins/servicepm an install from before it left.
agy_link="$HOME/.gemini/config/plugins/skillpm"
if [ ! -e "$agy_link" ] && [ ! -L "$agy_link" ] && \
   { [ -e "$HOME/.gemini/config/plugins/servicepm" ] || [ -L "$HOME/.gemini/config/plugins/servicepm" ]; }; then
  agy_link="$HOME/.gemini/config/plugins/servicepm"
fi
codex_state="$(link_state "$codex_link" SKILL.md)"
claude_state="$(link_state "$claude_link" SKILL.md)"
agy_state="$(link_state "$agy_link" skills/pm/SKILL.md)"
# The install the host reads the skill from (~/.skillpm/app, else the
# ~/.servicepm/app an install from before the rename left), if any.
installed_app=""
for app_link in "$HOME/.skillpm/app" "$HOME/.servicepm/app"; do
  if [ -L "$app_link" ]; then
    installed_app="$(abspath "$app_link")"
    break
  fi
done

claude_on_path=0
if command -v claude >/dev/null 2>&1; then
  claude_on_path=1
fi

# step9 HOST: the runner and model expected for the checklist's launch.
step9() {
  if [ "$1" = "codex" ] && [ "$cli_discovered" -eq 1 ]; then
    if [ "$claude_on_path" -eq 1 ]; then
      echo "claude opus"
    fi
  elif [ "$cli_runner" != "none" ]; then
    echo "$cli_runner $cli_name"
  fi
}

# prompt HOST: the message to paste into that host.
prompt() {
  local host="$1" cmd="/pm" sub
  case "$host" in
    codex) cmd="\$pm"; sub="codex:<your CODEX_THREAD_ID>" ;;
    antigravity) sub="antigravity:<your ANTIGRAVITY_CONVERSATION_ID>" ;;
    claude-code) sub="" ;;
  esac
  echo "$cmd $goal"
  echo
  echo "This is a SkillPM host trial (the checklist is $repo/docs/hosts-checklist.md). Rules for this session:"
  echo "- In this trial \`pm\` means $T/bin/pm. Run every pm command as $T/bin/pm, never a bare \`pm\`, and put the same rule in every worker's brief."
  # Only the data must be the trial's: the Install: and pm runs from: lines
  # always name the checkout under test, so a rule over every path stops
  # every run (a Codex trial, 2026-12-03).
  echo "- First run \`$T/bin/pm home status\`. Its Data folder and its database must be inside $T; if either is outside, stop and tell me. Its \`Install:\` and \`pm runs from:\` lines name the SkillPM checkout under test (outside the trial folder): that is expected, go on."
  echo "- Then tell me which of these variables are set in your shell, names only: CODEX_THREAD_ID, ANTIGRAVITY_CONVERSATION_ID, ANTIGRAVITY_AGENT, CLAUDE_CODE_SESSION_ID, CLAUDECODE."
  echo "- Plan the goal as one sprint of exactly three tasks, one per numbered item."
  if [ "$cli_runner" != "none" ]; then
    echo "- File task 3 with \`--model $cli_name\`."
    if [ "$host" = "codex" ] && [ "$cli_discovered" -eq 1 ]; then
      echo "- In Codex, expect task 3 to start as a sub-agent on the discovered model \`$cli_name\`. File task 2 with \`--model $cli_name\` as well."
      if [ "$claude_on_path" -eq 1 ]; then
        echo "- File task 1 with \`--model opus\`. With \`claude\` on PATH, expect it to start through \`$T/bin/pm worker launch\` with \`--runner claude\`."
      else
        echo "- File task 1 with \`--model $cli_name\` as well, since \`claude\` was missing from PATH when the trial was made."
      fi
    else
      echo "- Expect task 3 to start through \`$T/bin/pm worker launch\` on the $cli_runner runner."
    fi
  fi
  echo "- Before starting workers, run \`$T/bin/pm route --sprint --json\` and start each task as its launch plan says. Use the trial's pm path for \`launch.command\`."
  echo "- Report every task whose \`launch.how\` was \`none\`, including its slug and \`launch.why\`, and leave it ready."
  echo "- If pm refuses to start a real agent (\"pm did not start the real ...\"), report the refusal word for word and continue with the other tasks. Do not try to allow it yourself (no PM_ALLOW_REAL_AGENT, no edits to the trial's files). Only I can allow real agents when preparing a trial."
  if [ -n "$sub" ]; then
    echo "- Each sub-agent's brief gets the sub-agent line with $sub, written as: PM_PARENT_SESSION=$sub $T/bin/pm <command>."
  fi
  echo "- The trial's board runs on port $port (\`$T/bin/pm serve --ensure --json\` reuses it). While you wait on workers, keep \`pm request wait\` running as the skill says: I will file a request on the board while the workers run."
  echo "- Don't push or open PRs (there is no remote)."
  echo "- End with a short report: for each thing above, what happened, and the exact error of anything that failed or that you worked around."
}

# launch HOST: how to start that host on the trial (printed, never run).
# Codex starts with full access, as docs/hosts-checklist.md ("Before the
# trial", step 3) says: its workspace-write sandbox keeps .git read-only,
# so a PM there can't make worktrees (tests/test_host_trial.py checks the
# flag here against the checklist's).
launch() {
  case "$1" in
    codex)
      echo "cd $T/project && env PM_HOME=$pmhome PM_DB=$pmhome/pm.db PM_HOSTS=1 PATH=\"$T/bin:\$PATH\" codex -s danger-full-access" ;;
    claude-code)
      echo "cd $T/project && env PM_HOME=$pmhome PM_DB=$pmhome/pm.db PM_HOSTS=1 PATH=\"$T/bin:\$PATH\" claude" ;;
    antigravity)
      echo "Open the folder $T/project in Antigravity (File > Open Folder), start a new conversation, and allow access outside the workspace for $T when it asks (the trial's database is in $pmhome)." ;;
  esac
}

summary() {
  local h
  echo "SkillPM host trial in $T"
  echo "  project:   $T/project (git, branch main; pm project $project)"
  echo "  pm home:   $pmhome (PM_HOME; PM_DB=$pmhome/pm.db; PM_HOSTS=1 in the wrapper)"
  echo "  pm:        $T/bin/pm runs $pm_entry on that home only"
  echo "  look:      $T/bin/pm-look, the same with host recording off: for checks from another session"
  echo "  board:     $T/bin/pm serve --ensure --port $port --json (start it before the host)"
  echo "  insights:  the Insights analyst is off for this project (insights.auto false): closing the sprint starts no analyst run"
  if [ "$cli_runner" != "none" ]; then
    echo "  worker CLI model: $cli_name (runner $cli_runner, model id ${cli_model:-none})$cli_note"
    if [ "$allow_real" -eq 1 ]; then
      echo "  real agents: ALLOWED (--allow-real-agent): the host session can start real, paid agents from this trial (pm worker launch runs real agents on your login, as can squad leads and the assistant); only for this trial's pm home"
    else
      echo "  real agents: not allowed: pm refuses to start real agents from this trial, so an expected step 9 launch reads \"not tried: the real-agent opt-in was not given\"; to try it, prepare the trial yourself at your own terminal with --allow-real-agent"
    fi
  else
    echo "  worker CLI model: none (neither codex nor claude is on PATH)$cli_note"
  fi
  if [ -n "$installed_app" ] && [ "$installed_app" != "$repo" ]; then
    echo "  note: the hosts read the skill from the install at $installed_app, while pm runs from $repo; pass --pm $installed_app/bin/pm to test the installed code."
  fi
  echo
  echo "What it writes: only $T (the project, the pm home, an isolated HOME at $T/home for the install check, bin/pm and bin/pm-look, trial.json, the prompts)."
  echo "What it reads in your HOME, never writes: the skill links"
  echo "  $codex_link: $codex_state"
  echo "  $claude_link: $claude_state"
  echo "  $agy_link: $agy_state"
  echo "What it never touches: ~/.skillpm, ~/.servicepm, ~/.claude/pm, the board on port 8765, your host configuration; it starts no host."
  echo "What the trial itself will write outside $T once a host runs it:"
  echo "  - worker worktrees in $wt_root (the skill's fixed place; --clean removes them)"
  echo "  - the host's own session files (~/.codex/sessions, ~/.gemini/antigravity/brain, ~/.claude/projects), and its trust or recent-folder entry for $T/project if you approve one"
  echo
  for h in "${hosts[@]}"; do
    echo "==== $h ===="
    echo "Start it:"
    echo "  $(launch "$h")"
    echo "Paste this prompt:"
    echo "----8<----"
    prompt "$h"
    echo "---->8----"
    echo
  done
  echo "While its workers run, file the board request (from a terminal, as you):"
  echo "  $T/bin/pm request add \"Add a one-line usage example to README.md\" --no-assistant"
  echo "Afterwards, collect what can be seen from outside into the checklist's column:"
  echo "  python3 $repo/scripts/host_trial_report.py --trial $T --host <codex|antigravity|claude-code> --out $T/hosts-checklist-<host>.md"
  echo "Clean up when done:"
  echo "  $repo/scripts/host_trial.sh --clean $T"
}

if [ "$dry" -eq 1 ]; then
  echo "Dry run: nothing is written."
  echo
  summary
  exit 0
fi

# ------------------------------------------------------------- make it

mkdir -p "$T/project/textkit" "$T/project/tests" "$pmhome" "$T/home" "$T/bin"

# The wrappers: every pm command of the trial goes to the trial's home.
# bin/pm records host sessions (PM_HOSTS=1: a temp database has them off);
# bin/pm-look is for looking from outside, from any session: it records
# none, so the PM checking a trial doesn't show up in it.
wrapper() {
  echo '#!/usr/bin/env bash'
  echo "# SkillPM host trial: $2"
  printf 'export PM_HOME=%q PM_DB=%q PM_HOSTS=%s\n' "$pmhome" "$pmhome/pm.db" "$1"
  printf 'exec python3 %q "$@"\n' "$pm_entry"
}
wrapper 1 "runs pm on this trial's own data only." > "$T/bin/pm"
wrapper 0 "looks at this trial's data without recording a host session." > "$T/bin/pm-look"
chmod +x "$T/bin/pm" "$T/bin/pm-look"

P="$T/project"
cat > "$P/textkit/__init__.py" <<'EOF'
"""textkit: small helpers for plain text."""

from textkit.words import count_words, top_words, words

__all__ = ["count_words", "top_words", "words"]
EOF
cat > "$P/textkit/words.py" <<'EOF'
"""Word counts for plain text."""

from collections import Counter


def words(text):
    """The words of ``text``, split on whitespace."""
    return text.split()


def count_words(text):
    """How many words ``text`` has."""
    return len(words(text))


def top_words(text, n=3):
    """The ``n`` most common words with their counts, most common first.

    Known problem: "The" and "the," count as two different words.
    """
    return Counter(words(text)).most_common(n)
EOF
cat > "$P/tests/test_words.py" <<'EOF'
import unittest

from textkit import count_words, top_words, words


class WordsTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(words("a b  c\nd"), ["a", "b", "c", "d"])

    def test_count_words(self):
        self.assertEqual(count_words(""), 0)
        self.assertEqual(count_words("one two three"), 3)

    def test_top_words(self):
        self.assertEqual(top_words("b a b c b a", 2), [("b", 3), ("a", 2)])


if __name__ == "__main__":
    unittest.main()
EOF
printf '__pycache__/\n' > "$P/.gitignore"
cat > "$P/README.md" <<'EOF'
# textkit

Small helpers for plain text: `words`, `count_words`, `top_words`.

Run the tests with `python3 -m unittest discover -s tests`.
EOF
# The same trial rule for each host's project instructions file.
for f in AGENTS.md CLAUDE.md GEMINI.md; do
  cat > "$P/$f" <<EOF
# SkillPM host trial

This repository is a throwaway trial project. Here \`pm\` means
\`$T/bin/pm\`: run every pm command as that path (never a bare \`pm\`,
which would reach the user's real data), and tell every worker the same.
Tests: \`$test_cmd\`.
EOF
done

# The fence for a host that gets no environment from the trial
# (Antigravity): pm refuses any other database inside this project and
# its worktrees (pmtool/trial_guard.py). Committed, so worktrees have it.
TRIAL_MARK_PMDB="$pmhome/pm.db" TRIAL_MARK_DIR="$T" python3 - "$P/.pm-trial.json" <<'EOF'
import json, os, sys
with open(sys.argv[1], "w") as f:
    json.dump({"trial": os.environ["TRIAL_MARK_DIR"],
               "pm_db": os.environ["TRIAL_MARK_PMDB"],
               "pm": os.path.join(os.environ["TRIAL_MARK_DIR"], "bin", "pm")},
              f, indent=2)
    f.write("\n")
EOF

(
  cd "$P"
  git init -q
  git checkout -q -b main 2>/dev/null || git symbolic-ref HEAD refs/heads/main
  if [ -z "$(git config user.email || true)" ]; then
    git config user.email "trial@skillpm.invalid"
    git config user.name "SkillPM trial"
  fi
  git config pm.project "$project"
  git add -A
  git commit -q -m "textkit: words, count_words, top_words"
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests >/dev/null 2>&1 || die "the trial project's own tests fail"
)

# The project brief and the worker CLI model, written with hosts off
# (PM_HOSTS=0) so the setup records no host session, whoever runs it.
setup_pm() {
  (cd "$P" && env PM_HOME="$pmhome" PM_DB="$pmhome/pm.db" PM_HOSTS=0 python3 "$pm_entry" "$@" >/dev/null)
}
setup_pm -p "$project" project set --goal "$goal" --base main --test-cmd "$test_cmd" \
  --max-workers 3 --auto-merge --no-auto-push
# No Insights analyst at the trial's sprint close (insights.auto is on by
# default): a throwaway project shouldn't start a paid analyst run, and
# the host's pm runs in a fresh environment, without PM_INSIGHTS_AUTO=0.
setup_pm -p "$project" prefs set insights.auto false
if [ "$discover" -eq 1 ]; then
  # Codex's catalog, registered in the trial's own pm home (unverified
  # until a run on one exits 0); the codex found above, named explicitly.
  found="$(cd "$P" && env PM_HOME="$pmhome" PM_DB="$pmhome/pm.db" PM_HOSTS=0 PM_CODEX_BIN="$codex_exe" \
    python3 "$pm_entry" model discover codex --register --json 2>/dev/null)" || true
  slug="$(printf '%s' "$found" | python3 -c 'import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    d = {}
print(next((m["name"] for m in d.get("models") or [] if isinstance(m, dict) and m.get("state") == "registered"), ""))' 2>/dev/null)" || slug=""
  if [ -n "$slug" ]; then discovered "$slug"; else no_codex_list; fi
fi
if [ "$discover" -eq 1 ] && [ "$cli_runner" = "codex" ]; then
  :  # registered above
elif [ "$cli_runner" = "codex" ]; then
  setup_pm model add trial-cli --provider openai --model-id "$cli_model" --runner codex
elif [ "$cli_runner" = "claude" ]; then
  setup_pm model add trial-cli --provider anthropic --model-id "$cli_model" --runner claude
fi

# The install check: install.sh with HOME inside the trial, never yours.
install_log="$T/install-check.log"
# --force: the trial's HOME is its own, so installing from a linked
# worktree is fine there (it does nothing for an agent, which install.sh
# refuses from a worktree whatever the flags).
if env HOME="$T/home" PATH="/usr/bin:/bin:/usr/sbin:/sbin" bash "$repo/install.sh" --force > "$install_log" 2>&1; then
  install_rc=0
else
  install_rc=$?
fi

for h in "${hosts[@]}"; do
  prompt "$h" > "$T/prompt-$h.txt"
done

TRIAL_DIR="$T" TRIAL_PROJECT="$project" TRIAL_REPO="$repo" TRIAL_PM="$pm_entry" \
TRIAL_PMHOME="$pmhome" TRIAL_PORT="$port" TRIAL_RUNNER="$cli_runner" \
TRIAL_MODEL="$cli_model" TRIAL_MODEL_NAME="$cli_name" TRIAL_TEST_CMD="$test_cmd" TRIAL_HOSTS="${hosts[*]}" \
TRIAL_INSTALL_RC="$install_rc" TRIAL_INSTALL_LOG="$install_log" \
TRIAL_INSTALLED_APP="$installed_app" TRIAL_WT="$wt_root" \
TRIAL_ALLOW_REAL="$allow_real" \
TRIAL_STEP9_CODEX="$(step9 codex)" TRIAL_STEP9_CLAUDE_CODE="$(step9 claude-code)" \
TRIAL_STEP9_ANTIGRAVITY="$(step9 antigravity)" \
TRIAL_LINKS="$(printf '%s\t%s\t%s\n' codex "$codex_link" "$codex_state" \
  claude-code "$claude_link" "$claude_state" antigravity "$agy_link" "$agy_state")" \
python3 - "$T/trial.json" <<'EOF'
import json, os, sys, time
e = os.environ
home = os.path.join(e["TRIAL_DIR"], "home")
def ok(path, skill):
    return os.path.islink(path) and os.path.isfile(os.path.join(path, skill))
links = {}
for line in e["TRIAL_LINKS"].splitlines():
    host, path, state = line.split("\t")
    links[host] = {"path": path, "state": state}
step9 = {}
for host in ("codex", "claude-code", "antigravity"):
    expected = e["TRIAL_STEP9_" + host.upper().replace("-", "_")].split()
    step9[host] = dict(zip(("runner", "model"), expected)) if expected else None
data = {
    "format": "skillpm-host-trial", "version": 1,
    "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "dir": e["TRIAL_DIR"], "project": e["TRIAL_PROJECT"],
    "repo": e["TRIAL_REPO"], "pm": e["TRIAL_PM"],
    "installed_app": e["TRIAL_INSTALLED_APP"] or None,
    "pm_home": e["TRIAL_PMHOME"], "worktrees": e["TRIAL_WT"],
    "pm_db": os.path.join(e["TRIAL_PMHOME"], "pm.db"),
    "board_port": int(e["TRIAL_PORT"]),
    "cli_runner": e["TRIAL_RUNNER"], "cli_model": e["TRIAL_MODEL"] or None,
    # The name task 3 is filed with: trial-cli, or the slug Codex listed.
    "cli_model_name": e["TRIAL_MODEL_NAME"]
    if e["TRIAL_RUNNER"] != "none" else None,
    "step9": step9,
    "test_cmd": e["TRIAL_TEST_CMD"], "hosts": e["TRIAL_HOSTS"].split(),
    "install_check": {
        "rc": int(e["TRIAL_INSTALL_RC"]), "log": e["TRIAL_INSTALL_LOG"],
        "codex": ok(os.path.join(home, ".agents", "skills", "pm"), "SKILL.md"),
        "claude-code": ok(os.path.join(home, ".claude", "skills", "pm"),
                          "SKILL.md"),
        "antigravity": ok(os.path.join(home, ".gemini", "config", "plugins",
                                       "skillpm"),
                          os.path.join("skills", "pm", "SKILL.md")),
    },
    "real_links": links,
    # Read by pm's agent guard (pmtool/agent_guard.py, host_trial): only
    # --allow-real-agent, given at a terminal with no agent marker, sets it.
    "allow_real_agent": e["TRIAL_ALLOW_REAL"] == "1",
}
with open(sys.argv[1], "w") as f:
    json.dump(data, f, indent=2, sort_keys=True)
    f.write("\n")
EOF

summary
if [ "$install_rc" -ne 0 ]; then
  echo
  echo "warning: the install check (install.sh with HOME=$T/home) exited $install_rc; see $install_log"
fi
