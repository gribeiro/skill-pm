# QA Sprint 14: host integrations (install.sh, agent markers, plugin trust)

Task: `qa-s14-hosts-security`. Tested on main **8606b5e** (worktree branch
`pm/qa-s14-hosts-security`, from `squad/qa` = main 8606b5e + the QA tidy;
no product file differs from main). Under test: the two host integrations
merged from pull requests:

- **PR #1, Antigravity support** (merge **1826ef5**): `install.sh
  --claude|--antigravity`, root `plugin.json`, `ANTIGRAVITY_AGENT` in
  masking and plugin trust, `ANTIGRAVITY_*` dropped from child processes,
  Antigravity `transcript.jsonl` parsing and `brain` roots.
- **PR #2, Codex host** (merge **8a2fb98**): `install.sh --codex` (skill
  into `~/.agents/skills/pm`), `CODEX_THREAD_ID` in masking and plugin
  trust, `CODEX_THREAD_ID`/`CODEX_SESSION_ID`/`CODEX_TOOL_CALL_ID` dropped
  from child processes.

Test module: `tests/qa/test_hosts_s14.py` (new, 28 tests). Helpers:
`scripts/qa/s14_hosts_lib.py` (`World14`: a temp world with every host
variable removed, `run14(markers=..., tty=..., pty=...)`; `run_pty`: pm with
stdin and stdout on a pseudo-terminal; `InstallBox`: install.sh against a
temp HOME; `real_home_snapshot`). Probes: `python3 scripts/qa/s14_hosts_lib.py
markers` (the marker matrix through pm) and `... install` (the flag
matrix).

Safety: install.sh ran only with `HOME` set to a temp folder and `PATH`
of system folders (`/usr/bin:/bin:/usr/sbin:/sbin`), nothing else in its
environment (no `PM_HOME`/`PM_DB`). Every test compares the real home's
install folders (`~/.claude/skills[/pm]`, `~/.agents/skills[/pm]`,
`~/.gemini/config/plugins[/servicepm]`, `~/.local/bin[/pm]`, home from the
password database, not `$HOME`) by lstat before and after (read only:
existence, link target, mtime, inode), and `git status` of this checkout
before and after the install tests: both unchanged. Every `pm` ran as
`bin/pm` with temp `PM_DB`, `PM_HOME` and `HOME`. The real DB, the live
board and the real HOME's install were not touched. HOME unset or empty
was **not run** (see below).

Run:

    python3 scripts/qa/run_modules.py /tmp/out test_hosts_s14.py

## Results

| Module | Ran | Pass | Expected failures | Skipped | Failures |
| --- | --- | --- | --- | --- | --- |
| test_hosts_s14.py | 28 | 28 | 0 | 0 | 0 |

No bug found in the host integrations themselves. Two triage items
(docs and a robustness guard, not bugs): #64, #65.

## Delivered tasks

| Delivered | Result | Checked by |
| --- | --- | --- |
| PR #1 Antigravity support (1826ef5) | **pass** | install flags below; `ANTIGRAVITY_AGENT` rows below; `ChildEnv` (`ANTIGRAVITY_*` dropped); the Antigravity transcript leak test in `test_security_s14.AntigravityTranscript` (see security.md) |
| PR #2 Codex host (8a2fb98) | **pass** | install flags below; `CODEX_THREAD_ID` rows below; `ChildEnv` (`CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `CODEX_TOOL_CALL_ID` dropped) |

## install.sh: per flag

`install.sh --help` lists `[--claude] [--codex] [--antigravity]`; no flag
installs all three. `pm` is linked into `~/.local/bin/pm` whatever the
flags. There is **no uninstall** (no flag, nothing in the script):
`--uninstall` is an unknown option (exit 2, nothing written).

| Flags | Result | What lands under the temp HOME |
| --- | --- | --- |
| (none) | **pass** | `.agents/skills/pm` -> `skills/pm`, `.claude/skills/pm` -> `skills/pm`, `.gemini/config/plugins/servicepm` -> repo root, `.local/bin/pm` -> `bin/pm`; nothing else (no files, only the parent folders) |
| `--claude` | **pass** | `.claude/skills/pm`, `.local/bin/pm` |
| `--codex` | **pass** | `.agents/skills/pm`, `.local/bin/pm` |
| `--antigravity` | **pass** | `.gemini/config/plugins/servicepm`, `.local/bin/pm` |
| `--claude --codex`, `--claude --antigravity`, `--codex --antigravity`, all three, `--antigravity --claude` (order), `--codex --codex` (twice) | **pass** | the union of the hosts named, plus `pm` |
| Re-run (no flag, `--codex`, `--antigravity`, `--claude --codex`; three runs each) | **pass** | same tree, same output, no `Moved`, no `.bak.` |
| A second flag on top of a first (`--codex` then `--antigravity` then `--claude`; `--claude` then none) | **pass** | additive: earlier links stay |
| `-h`, `--help`, `--claude --help`, `--help --bogus`, `--codex -h --claude` | **pass** | exit 0, usage printed, **nothing written** (flags are all read before any link) |
| Unknown: `--bogus`, `--uninstall`, `--remove`, `uninstall`, `--CLAUDE`, `-c`, `""`, `--claude=1`, `--codex,--claude`, `claude`, `--gemini`, `--claude --bogus`, `--codex --antigravity --x`, `--bogus --help` | **pass** | exit 2, `Unknown option: X (use --claude, --codex or --antigravity)` on stderr, nothing on stdout, **nothing written** |
| Existing real folder/file at each of the 4 targets | **pass** | each moved to `<target>.bak.<timestamp>` (content kept), then linked; re-run moves nothing |
| `--codex` with real folders at the Claude and Codex targets | **pass** | only the Codex one moved |
| Existing link to another checkout | **pass** (by design) | replaced silently, no backup (only real files/folders are backed up; the other checkout is untouched) |
| Dangling link at `~/.local/bin/pm` | **pass** | replaced |
| PATH note | **pass** | `Note: <HOME>/.local/bin is not on your PATH` unless it is on PATH (first or last) |
| HOME with spaces | **pass** | all links right |
| Linked content | **pass** | `~/.agents/skills/pm/SKILL.md` and `~/.claude/skills/pm/SKILL.md` start with front matter `name: pm`; `~/.gemini/config/plugins/servicepm/plugin.json` is valid JSON, `name` `servicepm`, its `logo` file and `skills/pm/SKILL.md` exist |
| Installed `pm` | **pass** | `~/.local/bin/pm --version` and `-p x status` run with a temp `PM_DB` |
| Nothing outside the temp HOME | **pass** | the whole temp root listed after every run (only `home/...` changes, every link points into this checkout), real home snapshot and `git status` unchanged |
| HOME unset / empty | **not run** | unsafe to run (an empty HOME targets `/.agents`, `/.claude`... since `set -u` only catches unset); filed as triage #65 |

Not verified (no host installed here): that Codex really reads skills from
`~/.agents/skills` and Antigravity plugins from
`~/.gemini/config/plugins` (README_AGENTS.md says so).

## Agent detection: per marker

Markers read (grep of `pmtool/`): `PM_AGENT` (`plugin_trust.AGENT_ENV`),
`CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`
(`plugin_trust.HOST_AGENT_ENVS`); `text_mask.agent_env()` reads the same
four (`ChildEnv.test_markers_agree` pins that the two lists agree, and that
both give the same answer for every form). Both test the value's truth
(`os.environ.get(name)`): **any non-empty value counts, `0`, `false` and a
blank too**; an empty value counts as unset.

Forms run for each marker: a real value (`1`; Codex: a thread UUID), `1`,
`0`, a blank, `false`, empty, unset.

| Marker | Masking (`pm task add --detail`, stdin a terminal) | Plugin trust (`pm plugin add` and `enable`, stdin and stdout terminals, `PM_PLUGIN_TRUST=1`) | `pm hooks add` | Child env |
| --- | --- | --- | --- | --- |
| `PM_AGENT` | **pass**: real/1/0/blank/false masked, no warning; empty/unset kept as typed with the warning | **pass**: refused (exit 2, `PM_AGENT is set`, plugin not copied, not enabled) for every set form; allowed empty/unset | **pass** (refused real/0, allowed empty) | set to `1` |
| `CLAUDECODE` | **pass** (same) | **pass** (`CLAUDECODE is set`) | **pass** | dropped |
| `ANTIGRAVITY_AGENT` | **pass** (same) | **pass** (`ANTIGRAVITY_AGENT is set`) | **pass** | dropped (all `ANTIGRAVITY_*`) |
| `CODEX_THREAD_ID` | **pass** (same) | **pass** (`CODEX_THREAD_ID is set`) | **pass** | dropped (also `CODEX_SESSION_ID`, `CODEX_TOOL_CALL_ID`) |

Combined (`MaskingMarkers.test_combined`, `PluginTrustMarkers.test_combined_markers`):
all four set, all four `0`, each one set with the other three empty,
Codex + Antigravity together, `PM_AGENT=""` + `CLAUDECODE=0`: agent
(masked / refused); all four empty: person (kept / allowed). With two
markers the refusal names the first in `HOST_AGENT_ENVS` order.

Other gates:

- With no marker, the terminal decides: no terminal = agent (masked,
  `test_no_terminal_is_an_agent`); plugin trust needs stdin **and** stdout
  terminals without `PM_PLUGIN_TRUST=1` (stdin only: refused, `stdout is not
  a terminal`; real pty on both: allowed). `--author worker` (comment) is an
  agent with no marker.
- Other writer paths, one marker each (real value) and none:
  `task update --notes`, `comment add --author you`, `request add
  --no-assistant` masked as an agent and kept as typed for a person;
  `triage add` is always an agent's (its `--source` is worker, pm or qa).
- Child processes (`squad_runtime.lead_env`, `assistant.env_for`): every
  marker and session variable dropped, `PM_AGENT=1`, API keys kept.
  `CODEX_SANDBOX` (Codex's sandbox flag) is kept: not a session variable.

Look-alikes (session variables that are not markers), each alone at a
terminal, from the probe: `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_SESSION_ID`,
`ANTIGRAVITY_CONVERSATION_ID`, `ANTIGRAVITY_APP_DATA_DIR`, `CODEX_SESSION_ID`,
`CODEX_TOOL_CALL_ID`, `CODEX_SANDBOX`: all read as a person (text kept with
the warning). As documented in README_AGENTS.md (one marker per host); but
`changes/antigravity-support.md` says `ANTIGRAVITY_*` is recognized in
plugin trust and masking: a docs mismatch, triage #64 (with the plugin docs
that still name only `CLAUDECODE`/`PM_AGENT`). Not pinned by a test, so
adding them later is not a regression.

`ANTIGRAVITY_APP_DATA_DIR` also adds `<dir>/brain` to the transcript roots
(`transcripts.allowed_roots`); `PM_TRANSCRIPT_ROOTS` already lets any
environment add roots, so this widens nothing new (the roots are an
accident guard, transcripts are masked when read).

## Bugs filed

None for the host integrations. Triage: #64 (docs: marker lists in the
plugin docs and the Antigravity change note), #65 (install.sh does not
check `HOME`). Masking bugs from this task: docs/qa/sprint-14/security.md.
