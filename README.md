# claude-pm

An autonomous project-manager skill for Claude Code. Run `/pm <goal>` in any git repo and it:

1. reads the repo and splits the goal into prioritized tasks with checkable done definitions, grouped into sprints (one active, the next ones planned),
2. records them in a local task store (the `pm` CLI) and shows them on a local kanban board (`pm serve`, started by `/pm`),
3. hands ready tasks to worker agents (up to `max_workers` at once, default 6, on `worker_model`, default `opus`), each in its own git worktree on a `pm/<task>` branch,
4. reviews each branch itself (diff, tests, merge check),
5. merges branches that pass review (`auto_merge`, on by default) and starts whatever became ready,
6. closes each sprint when nothing in it can move, reports its retro (done, carried over, rework, blockers), starts the next one, and grooms the upcoming sprints while workers run,
7. keeps going until the goal's tasks are done or nothing is ready, then reports.

It doesn't ask before starting workers or merging. It does ask before pushing (unless `auto_push` is on: then it pushes the base after each merge) or opening PRs, before anything that would discard unmerged work, about non-trivial merge conflicts, and when a goal is too ambiguous to plan. It never touches your uncommitted changes.

## Steering it

You intervene through the local board or the chat. Board edits go straight into the task store; the PM re-reads state with `pm status`/`pm task show` before every decision (starting a worker, merging, each time a worker finishes), and treats your edits as instructions:

- **Move a card to `blocked` or `backlog`:** it won't be started or merged.
- **Change a priority:** work is re-ordered.
- **Set the owner to `you`:** the PM never starts, merges or touches that task.
- **Move a card from `review` or `done` back to `backlog`:** it gets redone or re-reviewed.
- **Turn off `auto_merge`** (`pm project set --no-auto-merge`, or ask the PM): passing branches wait in `review` with owner `you`; reply `/pm merge <task>` to merge one.
- **`/pm stop`:** no new workers start; running ones finish and are reviewed.

## Skill commands

| command | does |
|---|---|
| `/pm <goal>` | plan the goal and start working on it |
| `/pm` | status, then carry on with open work |
| `/pm status` | summary by column, no work started |
| `/pm next` | start the ready tasks |
| `/pm review <task>` | review a task's branch now |
| `/pm merge <task>` | merge a task now (for `review` tasks when `auto_merge` is off) |
| `/pm drop <task>` | delete a task and its branch (asks first) |
| `/pm stop` | stop starting new workers |
| `/pm squad-lead <name>: <goal>` | run as a squad's lead (started headless by `pm squad launch`, not typed by you) |

**Squads.** A small goal runs as above, with one PM. A large goal that splits along component boundaries (own paths, a small interface between them) gets squads: `/pm` becomes the **supervisor**. It creates the squads with their scopes, seeds each one's tasks, launches a headless lead per squad (`pm squad launch`), watches them (`pm status --squads`: per squad, needs-you and escalations, i.e. blocked tasks with owner `pm`; `pm squad ps`), answers their escalations, and merges each squad's branch into the base (`pm squad integrate`). Each lead runs the normal sprint loop on its own squad's tasks, merges its workers into `squad/<name>` (never the base, never pushed), and escalates cross-squad needs to the supervisor as supervisor-level tasks in the DB. A walkthrough is in `docs/squad-skill-dry-run.md`.

## The `pm` CLI

`bin/pm` is a standard-library-only Python CLI that holds all task state. Every command takes `-p/--project NAME` (default: the git repo's directory name, also from inside a linked worktree), `--repo PATH`, and `--json` (one JSON document; errors exit 2 with `{"error": ...}`).

| command | does |
|---|---|
| `pm orient` | repo root, base branch, dirty files, `pm/*` branches, project brief |
| `pm project set\|show\|list` | the project brief: `--goal`, `--base`, `--test-cmd`, `--conventions`, `--prefers-pr/--no-prefers-pr`, `--auto-merge/--no-auto-merge`, `--auto-push/--no-auto-push`, `--max-workers N`, `--worker-model NAME` |
| `pm task add\|list\|show\|move\|update\|drop` | manage tasks (status, priority, owner, branch, notes, dependencies, `--sprint NAME`; new tasks default to the active sprint, `--sprint ""` unschedules). `move --note TEXT` sets the notes and logs a `note` event; `update --notes TEXT` replaces them and `update --append-notes TEXT` (or `move --append-note TEXT`) adds TEXT on a new line |
| `pm sprint add NAME [--goal G]` | add a planned sprint |
| `pm sprint list` | sprints by position with task counts, plus unscheduled tasks |
| `pm sprint start NAME` | make a planned sprint active (at most one per project) |
| `pm sprint close [NAME] [--carry-to NAME]` | close the active (or named) sprint, move unfinished tasks to the next planned sprint (or `--carry-to`; `""` = unscheduled), print the retro: done, carried, rework (more than one worker run, as in `pm stats`, or sent back after review), blocked, average cycle time (first `in_progress` to last `done`, formatted as in `pm stats`: `55s`, `3m 20s`, `2h 5m`) |
| `pm sprint show [NAME]` | a sprint's goal, counts and tasks (default: active) |
| `pm next [--sprint NAME\|all] [--squad NAME\|-]` | ready tasks: backlog, dependencies done, owner not `you`, in the active sprint (if any), by priority. A dependency in another squad that was merged into `squad/<name>` only counts once `pm squad integrate <name>` has put it in the base; `--json` lists tasks held back this way under `waiting_on_integration` (also on `pm task show`) |
| `pm status [--sprint NAME\|all]` | standup summary by column, headed by the sprint's name and goal (default: the active sprint) |
| `pm log` | recent events (every write is logged) |
| `pm stats [--sprint NAME\|all]` | read-only delivery stats per sprint: done/total, average cycle time, rework rate, run success rate, then the slowest and reworked tasks (default: the active sprint, else all) |
| `pm test [PATH] [--timeout SECONDS]` | run the project's `test_cmd` with cwd = PATH (default: cwd), which must be the main checkout or a worktree of the project's repo; prints the command, directory, output tail and `PASS` / `FAIL (rc N)`. Exit code 0 on pass, 1 on failing (or timed-out, rc -1) tests, 2 on pm errors. `--json`: `{project, cwd, test_cmd, returncode, seconds, output}` (output truncated to the last 20000 characters). Read-only; lets headless workers test their worktree under `Bash(pm *)` |
| `pm review SLUG [--against BRANCH]` | commits, files, diff stat, merge check, and tests in a scratch worktree, against the base, or against `squad/NAME` for a task in a squad once that branch exists (what `pm merge --into` will hit); the output names the target. Commits, files, diff stat and the squad scope check cover only the branch's own work: base commits the target lacks, and merges the worker made of the base or target, are left out (the output says how many base commits the merge also brings into the target) |
| `pm merge SLUG [--no-tests] [--no-push] [--force]` | merge a reviewed branch into the base in the main checkout (`--no-ff`), run `test_cmd`, roll back its own merge if tests fail; on success delete the branch and its worktree, mark the task done, and push the base if `auto_push` is on. Refuses if the checkout is dirty, not on the base, or the merge would conflict. Also refuses a task you're holding (owner `you`, `backlog`, `blocked`) or one already done, unless `--force`; closes the task's open worker run as `ok` |
| `pm recover [--apply] [--squad NAME\|-]` | after a lost session: which `in_progress` tasks need review (commits ahead of the base), need resuming (no commits, but uncommitted or untracked files in the worktree; listed as `dirty`, never touched by `--apply`), or go back to backlog. `--apply` resets the last kind: closes the open worker run as `abandoned`, sets owner `pm`, clears a branch name that no longer exists. Left alone: `starting` (no branch yet and a run started under 2 minutes ago) and `held` (owner `you`). `--squad` limits it to one squad's tasks (`-`: supervisor-level tasks). An unknown project gives an empty result |
| `pm serve [--port N] [--open]` | serve the local board and its JSON API in the foreground; `--ensure` starts it detached (or reuses the running one, restarting it if it runs older code than the checkout) and prints its URL, `--status` (with `stale`) and `--stop` manage that server |

**`auto_merge`** is a per-project flag (default on). When on, the PM merges a branch with `pm merge` as soon as it passes review. When off, it leaves the task in `review` for you.

**`auto_push`** is a per-project flag (default off). When on, `pm merge` pushes the base branch (only it, never forced) to its upstream, or `origin`, after each successful merge; `--no-push` skips one. If a push is rejected or fails, the merge stays, a `push_failed` event is logged and later merges don't push until you run `pm project set --auto-push` again.

**`max_workers`** (default 6) caps how many workers run at once, and **`worker_model`** (default `opus`) is the model they run on: `pm project set --max-workers 8 --worker-model sonnet`.

**Database:** SQLite at `~/.claude/pm/pm.db`, created and migrated on first use. Set `PM_DB=/path/to/file.db` to use another one (the tests do this).

Run the tests with `python3 -m unittest discover -s tests`.

## Squad leads (headless sessions)

A squad's lead PM can run as a detached headless Claude Code session (design: `docs/squads-spike.md`).

| command | does |
|---|---|
| `pm squad launch NAME [--goal TEXT] [--model M] [--max-turns N] [--budget USD] [--trust tight\|broad] [--allow PATTERN ...] [--dry-run]` | start `claude -p "/pm squad-lead NAME: <goal>"` detached in the repo root with a new `--session-id`, stream-json output and the same `PM_DB`; set the squad `running` with its session and pid. Refuses while the lead is alive. `--dry-run` prints the argv, cwd and environment changes (JSON: `env`, `env_dropped`, and a `note` that the preview's `--session-id` is not the one the real launch will use) |
| `pm squad ps` | each squad's status, pid (alive or dead), session, log and session totals over every `result` event in the session's log: `turns` and `denials` (permission denials) summed, `denied` (the distinct denied commands or tools, first 10; `denied_distinct` counts them all), `cost_usd`, `segments` (result events), `runs` (launch plus resumes) and `last`, the final `result` (subtype, turns, cost, denials). A `running` squad whose pid is gone becomes `stopped`. `needs_resume` (with `resume_reason` and `resume_cmd`, also in `pm status --squads`) is true when the lead isn't alive and the squad has ready tasks (in the active sprint, if any; not ones still waiting on integration) or `in_progress` tasks; the text adds `resume: pm squad resume NAME`, or `pm squad launch NAME` for a squad with no session yet |
| `pm squad stop NAME` | SIGINT, then SIGTERM after 10 s (SIGKILL after 5 more); refuses unless the pid's command line contains `claude` |
| `pm squad logs NAME [--lines N] [--raw]` | a readable summary of the stream (text, tool calls, tool output, results), or the raw jsonl tail |
| `pm squad resume NAME [--message TEXT]` | relaunch with `--resume <session>` and the launch's flags (default prompt: "Continue: run pm recover --squad NAME and keep going") |

Defaults: model = the squad's `worker_model`, `--max-turns 400`, no budget cap. `--max-turns` and `--budget` (`--max-budget-usd`) are passed again to each launch and resume, so they apply to each launch or resume; `claude --help` doesn't say whether the budget also counts a resumed session's earlier spend. The executable is `$PM_CLAUDE_BIN` (default `claude`). Logs and launch flags live in `$PM_HOME/squads/<project>/` (default: next to the DB): `<name>-<session>.jsonl` (stdout), `.err`, and `<name>.json`.

**Totals.** A headless lead writes one `result` event per turn segment (each time a background worker wakes it up), and each resume appends more to the same log, so the last `result` alone undercounts. `num_turns` and `permission_denials` are per segment and `ps` sums them. `total_cost_usd` is already cumulative for the session, resumes included (checked in real logs: a resumed run's first `result` carries the previous run's total), so `cost_usd` is the last value.

**Environment.** The lead gets your environment with `PM_DB` (absolute) and `PM_HOME` (absolute, if set) added, minus the variables a parent Claude Code session sets for its own process tree, so a lead launched from inside a Claude session doesn't take on that session's identity or messaging socket: `CLAUDECODE`, `CLAUDE_PID`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_CODE_SESSION_ATTENDED`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_EXECPATH`, `CLAUDE_CODE_SSE_PORT` and anything starting with `CLAUDE_CODE_MESSAGING_`, `CLAUDE_CODE_CHILD_` or `CLAUDE_CODE_BRIDGE_`. Auth and configuration (API keys, `CLAUDE_CONFIG_DIR`, model and provider settings, proxies) are kept.

**Permission profiles.** Every lead runs with `--permission-mode dontAsk` (passed explicitly, so it never inherits your default mode), `--strict-mcp-config` (no MCP servers) and `--tools Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop`. Anything not pre-approved is denied, never prompted. `--dangerously-skip-permissions` and `bypassPermissions` are never passed.

- `tight`: `--allowedTools` = `Bash(git *)`, `Bash(pm *)`, `Bash(<test_cmd>*)` if the project has a `test_cmd`, and the non-Bash tools above.
- `broad` (default, chosen by the user): tight plus `Bash(python3 *)` (the spike's list). Note that this lets the lead run arbitrary Python without asking. Use `--trust tight` for a squad you want kept to git, `pm` and the test command.
- `--allow PATTERN` adds entries to either, e.g. `--allow 'Bash(npm *)'`.

## Squad integration branches

Each squad collects its workers' work on its own branch, `squad/<name>`; the supervisor reviews and merges that branch into the base.

| Command | What it does |
|---|---|
| `pm merge SLUG --into squad/NAME [--no-tests]` | merge the task's branch into `squad/NAME` instead of the base. The squad branch is created from the base on first use and checked out in its own worktree, `~/projects/.pm-worktrees/<project>/_squad-NAME`, so the main checkout stays on the base. Otherwise like `pm merge`: refuses on a dirty integration worktree or a conflict, runs `test_cmd` there and rolls back on failure, marks the task done, removes the worker branch and worktree. A squad branch is never pushed, even with `auto_push` |
| `pm squad integrate NAME [--no-tests] [--no-push]` | check `squad/NAME` against the base (commits, files, conflicts). If there is nothing new or a conflict, nothing changes. Otherwise it merges into the base in the main checkout, as `pm merge` does: `test_cmd` runs once, after the merge, and a failure resets the base. It keeps `squad/NAME` so the squad can go on using it. The base is pushed only when `auto_push` is on. `released` lists, per squad (`(supervisor)` for no squad), the tasks this integration made ready; the text says `released: web: web-greeting (resume: pm squad resume web)`, with the hint when that squad's lead isn't running |

On a conflict, merge the base into `squad/NAME` in the integration worktree, resolve it there, and run `pm squad integrate` again. `pm review SLUG` for a task in a squad warns about changed files outside the squad's scope and names the squad that owns each one, or says no squad does. It skips the check when the squad has no scope. `pm gc` never removes the integration worktree of a squad that still exists (it lists it as `squad`, "squad integration worktree"), even right after an integration when its branch is fully merged; once the squad is removed it is cleaned up like any other worktree. `pm gc --squads [--apply]` also removes the integration worktree of an existing squad when `squad/NAME` has no commits the base lacks, the worktree is clean, and no task of the squad is `in_progress` or `review`; anything else is kept with a reason (`ahead of <base> by N`, `dirty`, `squad has work in progress`). It removes only the worktree: the squad, its tasks and the `squad/NAME` branch stay, and the next `pm merge SLUG --into squad/NAME` re-creates the worktree from the branch (a branch left behind the base is fine; the worker branch brings the base's commits with it). With `--apply`, `pm gc` also removes the project's directory under the worktrees root once it is empty (`removed_root` in `--json`).

## Install

```sh
./install.sh
```

This links `skills/pm` into `~/.claude/skills/pm` and `bin/pm` into `~/.local/bin/pm`, so editing them here changes the installed ones. An existing non-symlink at either path is moved to a `.bak.<timestamp>` backup. It's safe to run again. If `~/.local/bin` isn't on your `PATH`, it says so. Start a new Claude Code session to pick up the skill.

## The board

The board is a local web page served by `pm serve` from the same SQLite store (`pmtool/server.py`, page in `pmtool/static/`). `/pm` starts it with `pm serve --ensure` and shows its URL (by default http://127.0.0.1:8765/). It lists tasks by column with sprint and project filters, and a "Needs you" strip and toggle with the tasks waiting on you: in review, owned by `you`, or blocked with an owner other than `pm`. One rule (`db.needs_you`) drives the board, `pm status` (`needs_you`), `pm status --all` and `pm status --squads`; a blocked task owned by `pm` is an escalation instead (waiting on the PM, or a squad lead's supervisor): it stays in the Blocked lane with an "Escalation" badge and is listed under `escalations` in `pm status --json` and `--all`. The board lets you change a task's status, priority, owner, sprint and notes; those edits are written to the DB directly, so there is nothing to sync. It only listens on loopback and has no authentication. `/api/info` reports a `build` fingerprint of the code the server started with; `pm serve --ensure` stops and replaces a server whose build differs from the checkout (one it can identify as a `pm serve` for the same DB), and the page reloads itself when the build changes, or shows "The board server is out of date" when a route it needs is missing.

**Squad boards.** For a project split into squads, `/squads` shows one card per squad (plus the supervisor-level "No squad" bucket) with its goal, status, progress (done/total), how many tasks need you (in review, owned by you, or blocked with an owner other than `pm`; a blocked task with owner `pm` is an escalation to the PM or supervisor, counted as `escalations` in the JSON and `pm status --squads`) and what's in progress. `/squad/<name>` is the same lanes as the main board filtered to that squad, and the board's Squad filter switches between them. Both update live and can be opened directly; add `?project=<name>` to pick the project. A project without squads shows an empty state on `/squads` and no Squad filter. The JSON behind them is `GET /api/squads?project=`, `GET /api/squads/<project>/<name>` and `GET /api/tasks?project=&squad=` (`(supervisor)` for tasks in no squad).

## Development

`scripts/check.sh` compiles the package, runs the unit tests and a CLI smoke test. `scripts/board_shots.py --out DIR` screenshots the board with headless Chrome and writes `desk-light.png`, `desk-dark.png` (1440x900 CSS px at scale factor 1, so 1440x900 pixels) and `phone-light.png`, `phone-dark.png` (390x844 CSS px, mobile emulation at scale factor 2, so 780x1688 pixels). It serves a throwaway DB seeded with demo data (`--tasks N`, default 40) or, with `--db PATH`, a temp copy of that DB, which it never opens or writes. `--path /squads` (repeatable) adds the same four shots of another page, prefixed with its name (`squads-desk-light.png`), and `--project NAME` picks the project. It needs Chrome (`$CHROME`, the standard macOS location, or `google-chrome`/`chromium` on `PATH`) and exits with code 2 without it. It uses only the standard library, cleans up Chrome, the server and its temp files even when interrupted, and is not part of `scripts/check.sh`.
