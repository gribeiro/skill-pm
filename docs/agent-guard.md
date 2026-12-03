# pm starts a real agent only in a real setup

`pmtool/agent_guard.py`; tests in `tests/test_agent_guard.py`.

## Why

On 2026-11-30 a worker ran `pm sprint close` in its temp project: a temp
`HOME` and `PM_HOME`, pm's code from its git worktree. The close started
the Insights analyst, which launched the real `claude` it found on `PATH`.
It had no credentials and exited at once, but it was a real launch of the
user's agent from a setup that was plainly not theirs. A temp `HOME` is
not enough to stop that: the binary is found on `PATH`.

pm already refuses to open the real home from a checkout's code (the
installed-app guard, `docs/storage.md`, "Which code may open the real
database"). This is the mirror case: code under test never starts the
user's real agent.

## The rule

pm refuses to start an agent binary when all of these hold:

1. **The binary was found under its default name.** `claude` (squad
   leads, the `claude` worker runner, the request assistant, the
   roadmap's product owner, the Insights analyst and its questions) or
   `codex` (the `codex` worker runner), found on `PATH`. A binary named
   by the caller is the caller's choice and is started: `PM_CLAUDE_BIN`,
   `PM_CODEX_BIN`, a model's own `options.command`, a `command` runner.
   That is how tests run a fake. A binary that isn't found at all is not a
   refusal: the launcher's usual "not found" applies.
2. **This is plainly not the user's real setup**, either of:
   - **a temporary home:** `HOME`, `PM_HOME` or `PM_DB` is inside a
     temporary folder, by real path: `TMPDIR`, the system's temp folder,
     `/tmp`, `/var/tmp`, and `/var/folders` on macOS (where every
     per-user `TMPDIR` lives). Every worker's and every test's home is
     there.
   - **a worktree's code:** the running `pmtool` sits in a linked git
     worktree (`.git` next to it is a file), and that worktree is not the
     installed app (the `~/.skillpm/app` link, or `~/.servicepm/app`,
     doesn't name it).
3. **The user didn't say otherwise:** `PM_ALLOW_REAL_AGENT=1` is not
   set. It is refused under an agent marker (`CLAUDECODE`, `PM_AGENT`,
   `CODEX_THREAD_ID`, `ANTIGRAVITY_AGENT`): it is for the user at their
   own terminal. When it is used, pm says so on stderr once per process.
4. **The user didn't allow it for this host trial.** A host trial
   (`scripts/host_trial.sh`, [hosts-checklist.md](hosts-checklist.md))
   runs a real host session on a temporary pm home, and its step 9 needs
   that session to start a real agent with `pm worker launch`. The
   environment variable can't serve: the session is an agent, and pm can't
   tell a variable the user put in its environment from one the agent
   set in its own command. So the opt-in is made when the trial is
   prepared: `host_trial.sh --allow-real-agent`, refused under an agent
   marker or without a terminal on stdin, writes `"allow_real_agent":
   true` in the trial's `trial.json`. pm allows the launch, under an agent
   marker too, when `PM_HOME` is the `pmhome` folder that a
   `trial.json` beside it (`format: skillpm-host-trial`) names, with the
   same `PM_DB` when that is set, and that flag is `true`; it says so on
   stderr once per process. A trial without it is refused with how its
   user gives it (below). What this cannot stop: an agent that edits
   `trial.json` by hand, or runs the script with its markers removed and
   a pseudo-terminal; the trial's prompt forbids both, and the opt-in
   counts only for a trial's own pm home, never for a test's or a
   worker's.

What keeps working: the installed app (`~/.skillpm/app` links the main
checkout, a plain clone, and `HOME` is the user's); a user running pm from
their own clone; an explicit `PM_HOME` or `PM_DB` the user set to a real
folder. None of those is temporary or a linked worktree. `--dry-run` of
`pm squad launch` and `pm worker launch` resolves nothing through the
guard and is unchanged.

## What a refusal looks like

Nothing starts, and one sentence says why and how to allow it:

```
pm did not start the real claude (/opt/homebrew/bin/claude): its HOME
(/var/folders/.../home) is in a temporary folder, so this is not your
real setup; to start it anyway, set PM_ALLOW_REAL_AGENT=1 at your own
terminal
```

(or `its code runs from the git worktree <path>` for the second case).
In a host trial prepared without the opt-in, the end names the trial
instead: `...; it is the host trial in <trial>, prepared without the
real-agent opt-in: to let a trial start real agents, prepare a new one at
your own terminal with scripts/host_trial.sh --allow-real-agent (an agent
session cannot give it)`.
The caller gets what a failed launch gives, with no traceback:

| launcher | where the sentence shows |
|---|---|
| `pm squad launch`, `resume`, `wake` | the command's error (exit 1); the squad stays idle |
| `pm worker launch` | the command's error, before any worktree, claim or run is made |
| the request assistant | the request's failure ("Couldn't start the assistant.", the sentence as detail) |
| the roadmap's product owner | the run's failure (`start`, the sentence as detail) |
| the Insights analyst (`pm insights write`, the board) | a failed run: `it was not started: <sentence>` |
| a question to the analyst | a failed question, reason `refused`, not counted as spent |
| `pm sprint close` | the close succeeds and adds `  insights: not started: <sentence>`; the failed run is on the Insights page |

## How it is enforced

- **One function.** `agent_guard.which(name, var)` is the one way pm
  resolves an agent binary it is about to start: `shutil.which(name)`
  as an `Approved` path, None when not found, or `agent_guard.Refused`
  (a `cli.PMError`). `var` is the variable that names the binary
  (`PM_CLAUDE_BIN`, `PM_CODEX_BIN`), or None when the caller named it.
- **One place to start an agent.** `squad_runtime._spawn` refuses an argv
  that holds no `Approved` path, so a launch that skipped the guard fails
  loudly instead of starting.
- **A walk.** `tests/test_agent_guard.py` lists every process pm starts
  (`subprocess.*`, `os.exec*`, `os.spawn*`, `os.fork`, `os.system`)
  by module and function: each is `squad_runtime._spawn` or in a table of
  what it starts (git, ps, pm itself, the project's test command, the
  user's hook commands, macOS `security`). A new process start fails the
  test until it is one or the other, and every function that calls
  `squad_runtime._spawn` must call `agent_guard.which`.

Skill board saved job runs (`pmtool/skill_runtime.py`) resolve the stock
`claude` or `codex` through `agent_guard.which` before the run is claimed
(a refusal there creates no run) and again in `_spawn_segment`, which
starts `worker_wrap.py --skill` through `squad_runtime._spawn`. The
wrapper runs the segment entry, which starts the approved runner
(`skill_runtime._run_model`, listed in the walk). A saved job's own `pm`
calls go to its command gate (`pmtool/skill_commands.py`,
docs/skill-board.md), never to a launch.

Plugin model runners (`api.model_runner`) are registered but pm never
calls their `launch()` today; if it starts to, that call goes through the
guard too.

## For tests and workers

- A test that needs a launch names a fake with `PM_CLAUDE_BIN` (or
  `PM_CODEX_BIN`, or a model's `options.command`) in its own environment.
  No test sets `PM_ALLOW_REAL_AGENT`.
- A worker's env file keeps `PM_INSIGHTS_AUTO=0` and
  `PM_CLAUDE_BIN=/nonexistent/claude`: belt and braces.
