# claude-pm

An autonomous project-manager skill for Claude Code. Run `/pm <goal>` in any git repo and it:

1. reads the repo and splits the goal into prioritized tasks with checkable done definitions, grouped into sprints (one active, the next ones planned),
2. records them in a local task store (the `pm` CLI) and mirrors them to a shared kanban board (a claude.ai artifact),
3. hands ready tasks to worker agents (up to `max_workers` at once, default 6, on `worker_model`, default `opus`), each in its own git worktree on a `pm/<task>` branch,
4. reviews each branch itself (diff, tests, merge check),
5. merges branches that pass review (`auto_merge`, on by default) and starts whatever became ready,
6. closes each sprint when nothing in it can move, reports its retro (done, carried over, rework, blockers), starts the next one, and grooms the upcoming sprints while workers run,
7. keeps going until the goal's tasks are done or nothing is ready, then reports.

It doesn't ask before starting workers or merging. It does ask before pushing (unless `auto_push` is on: then it pushes the base after each merge) or opening PRs, before anything that would discard unmerged work, about non-trivial merge conflicts, and when a goal is too ambiguous to plan. It never touches your uncommitted changes.

## Steering it

You intervene through the board or the chat. The PM pulls the board before every decision (starting a worker, merging, each time a worker finishes), and treats your edits as instructions:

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

## The `pm` CLI

`bin/pm` is a standard-library-only Python CLI that holds all task state. Every command takes `-p/--project NAME` (default: the git repo's directory name, also from inside a linked worktree), `--repo PATH`, and `--json` (one JSON document; errors exit 2 with `{"error": ...}`).

| command | does |
|---|---|
| `pm orient` | repo root, base branch, dirty files, `pm/*` branches, project brief |
| `pm project set\|show\|list` | the project brief: `--goal`, `--base`, `--test-cmd`, `--conventions`, `--prefers-pr/--no-prefers-pr`, `--auto-merge/--no-auto-merge`, `--auto-push/--no-auto-push`, `--max-workers N`, `--worker-model NAME` |
| `pm task add\|list\|show\|move\|update\|drop` | manage tasks (status, priority, owner, branch, notes, dependencies, `--sprint NAME`; new tasks default to the active sprint, `--sprint ""` unschedules) |
| `pm sprint add NAME [--goal G]` | add a planned sprint |
| `pm sprint list` | sprints by position with task counts, plus unscheduled tasks |
| `pm sprint start NAME` | make a planned sprint active (at most one per project) |
| `pm sprint close [NAME] [--carry-to NAME]` | close the active (or named) sprint, move unfinished tasks to the next planned sprint (or `--carry-to`; `""` = unscheduled), print the retro: done, carried, rework, blocked, average cycle time |
| `pm sprint show [NAME]` | a sprint's goal, counts and tasks (default: active) |
| `pm next [--sprint NAME\|all]` | ready tasks: backlog, dependencies done, owner not `you`, in the active sprint (if any), by priority |
| `pm status [--sprint NAME\|all]` | standup summary by column, headed by the sprint's name and goal (default: the active sprint) |
| `pm log` | recent events (every write is logged) |
| `pm stats [--sprint NAME\|all]` | read-only delivery stats per sprint: done/total, average cycle time, rework rate, run success rate, then the slowest and reworked tasks (default: the active sprint, else all) |
| `pm review SLUG` | commits, files, diff stat, merge check, and tests in a scratch worktree |
| `pm merge SLUG [--no-tests] [--no-push]` | merge a reviewed branch into the base in the main checkout (`--no-ff`), run `test_cmd`, roll back its own merge if tests fail; on success delete the branch and its worktree, mark the task done, and push the base if `auto_push` is on. Refuses if the checkout is dirty, not on the base, or the merge would conflict |
| `pm recover [--apply]` | after a lost session: which `in_progress` tasks need review, which go back to backlog |
| `pm board snapshot DIR --version ID=N ... [-o FILE]` | build a board file from an ArtifactData listing saved to `DIR` (`tasks/<id>.json`, `projects/<id>.json`, `sprints/<id>.json`) plus the doc versions |
| `pm board import FILE [--apply]` | carry board edits (status, priority, owner, sprint; sprints added on the board; project auto_merge, max_workers, worker_model) into the DB |
| `pm board export [--board FILE] [--out-dir DIR [--force]]` | ArtifactData batch writes that make the board match the DB; with `--out-dir`, doc data goes to files referenced by `file_path` |

**`auto_merge`** is a per-project flag (default on). When on, the PM merges a branch with `pm merge` as soon as it passes review. When off, it leaves the task in `review` for you.

**`auto_push`** is a per-project flag (default off). When on, `pm merge` pushes the base branch (only it, never forced) to its upstream, or `origin`, after each successful merge; `--no-push` skips one. If a push is rejected or fails, the merge stays, a `push_failed` event is logged and later merges don't push until you run `pm project set --auto-push` again.

**`max_workers`** (default 6) caps how many workers run at once, and **`worker_model`** (default `opus`) is the model they run on: `pm project set --max-workers 8 --worker-model sonnet`.

**Database:** SQLite at `~/.claude/pm/pm.db`, created and migrated on first use. Set `PM_DB=/path/to/file.db` to use another one (the tests do this).

Run the tests with `python3 -m unittest discover -s tests`.

## Install

```sh
./install.sh
```

This links `skills/pm` into `~/.claude/skills/pm` and `bin/pm` into `~/.local/bin/pm`, so editing them here changes the installed ones. An existing non-symlink at either path is moved to a `.bak.<timestamp>` backup. It's safe to run again. If `~/.local/bin` isn't on your `PATH`, it says so. Start a new Claude Code session to pick up the skill.

## The board

`board/pm-board.html` is the source of the board page. It's published as a claude.ai artifact with the `db` and `user` capabilities, and keeps two collections:

- `tasks`: one document per task, id `<project>--<slug>`
- `projects`: one brief per project (goal, base branch, test command, conventions, prefers_pr, auto_merge, max_workers, worker_model)
- `sprints`: one document per sprint, id `<project>--<sprint-slug>` (name, goal, status, position, started, closed); each task doc carries its `sprint` name

The DB is the source of truth; the PM pushes it to the board with `pm board export` and pulls your edits back with `pm board snapshot` and `pm board import`. The board URL is set in `skills/pm/SKILL.md`. It's private to its owner. To use your own board, publish `board/pm-board.html` as an artifact with `db` and `user` capabilities and put its URL in the skill.
