# ServicePM: reference for agents

This file is for agents (the PM, squad leads, workers, the request assistant) and contributors who need the full reference; people new to ServicePM should start with [README.md](README.md).

## Contents

- [Install](#install)
  - [Using with Antigravity](#using-with-antigravity)
- [Quick start](#quick-start)
- [How /pm works](#how-pm-works)
  - [Project settings](#project-settings)
  - [Steering it](#steering-it)
  - [Skill commands](#skill-commands)
  - [Modes](#modes)
- [The pm CLI](#the-pm-cli)
  - [Project and tasks](#project-and-tasks)
  - [Task templates](#task-templates)
  - [Renaming a project](#renaming-a-project)
  - [Sprints](#sprints)
  - [Milestones](#milestones)
  - [Knowledge base](#knowledge-base)
  - [QA](#qa)
  - [Triage](#triage)
  - [Runs and stats](#runs-and-stats)
  - [Git: review, test, merge, recover, gc](#git-review-test-merge-recover-gc)
  - [Board server](#board-server)
  - [Preferences](#preferences)
  - [Inbox](#inbox)
  - [Saved views](#saved-views)
  - [Requests (Ask the PM)](#requests-ask-the-pm)
  - [Models and API keys](#models-and-api-keys)
  - [Plugins](#plugins)
  - [Squad commands](#squad-commands)
- [The board](#the-board)
  - [What it shows](#what-it-shows)
  - [Needs you and escalations](#needs-you-and-escalations)
  - [Keyboard shortcuts](#keyboard-shortcuts)
  - [Phone layout](#phone-layout)
  - [Themes and browser requirements](#themes-and-browser-requirements)
  - [Theme credits](#theme-credits)
  - [Live updates and a stale server](#live-updates-and-a-stale-server)
  - [Settings](#settings)
  - [Triage page](#triage-page)
  - [Squad pages](#squad-pages)
  - [JSON API](#json-api)
- [Squads](#squads)
  - [Squads and scopes](#squads-and-scopes)
  - [Launching leads](#launching-leads)
  - [Permission profiles](#permission-profiles)
  - [Environment](#environment)
  - [Watching leads: ps, totals and logs](#watching-leads-ps-totals-and-logs)
  - [Needs resume and released](#needs-resume-and-released)
  - [Integration branches](#integration-branches)
  - [Review scope](#review-scope)
  - [Recovery](#recovery)
  - [Cleanup](#cleanup)
- [Workers on other models](#workers-on-other-models)
- [QA at sprint end](#qa-at-sprint-end)
- [Storage](#storage)
- [Development](#development)
- [Docs](#docs)

ServicePM (`pm`) is an autonomous project-manager skill for Claude Code, Codex and Antigravity. Run `/pm <goal>` in any git repo and the agent plans the goal into tasks, runs worker agents on them in their own git worktrees, reviews and merges their branches, and keeps going until the goal is done.

It has three parts that share one SQLite database:

- **The `pm` CLI** (`bin/pm`, package `pmtool/`): a standard-library-only Python tool that holds all state (projects, sprints, tasks, worker runs, squads and an event log) and wraps the git work (review, merge, recover, clean up).
- **The `/pm` skill** (`skills/pm/SKILL.md`, packaged with `plugin.json` for Antigravity): the instructions that make Claude Code or Antigravity the project manager. It does everything through the `pm` CLI. The skill file is the source of truth for how the PM behaves; this file only summarizes it.
- **The board** (`pm serve`): a local web page over the same database, where you watch progress and steer by editing tasks.

## Install

```sh
./install.sh
```

This links `skills/pm` into `~/.claude/skills/pm` (Claude Code) and `~/.agents/skills/pm` (Codex), this repository into `~/.gemini/config/plugins/servicepm` (Antigravity, using the root `plugin.json`), and `bin/pm` into `~/.local/bin/pm`, so editing them here changes the installed ones. Pass `./install.sh --claude`, `./install.sh --codex` or `./install.sh --antigravity` to install for only one host. An existing non-symlink at any target path is moved to a `.bak.<timestamp>` backup. It's safe to run again. If `~/.local/bin` isn't on your `PATH`, it says so. Start a new Claude Code or Antigravity session to pick up the skill (in Antigravity, you can also toggle **ServicePM** under Customizations).

The CLI also runs as `python3 -m pmtool`. It needs Python 3.9 or newer (macOS's own `/usr/bin/python3` is 3.9) and nothing outside the standard library; `tests/test_leftovers_s13.py` keeps `pmtool/` parseable as 3.9.

### Using with Codex

Install with `./install.sh --codex`, open Codex in the target repository and enter `$pm <goal>` or `$pm status`. The PM delegates to Codex subagents or a registered CLI worker and reviews the resulting worktrees. Allow access to the PM database and worktree directories when prompted. Headless squad leads and the board request assistant still require the Claude CLI.

### Using with Antigravity

- **Single-PM mode** works out of the box: `/pm <goal>` spawns parallel worker subagents with `invoke_subagent`, messages running workers with `send_message`, and attaches each worker's `transcript.jsonl` (under `~/.gemini/antigravity/brain/`) so the local board shows live transcripts and archives them on finish.
- **Sandbox permissions:** Antigravity's terminal sandbox restricts loopback port binding (`pm serve --ensure`) and paths outside the workspace (`~/projects/.pm-worktrees/<project>/`, `~/.claude/pm/pm.db`). Approve sandbox bypass when prompted or allow non-workspace access for the project in Antigravity Settings.
- **Agent safety:** `ANTIGRAVITY_AGENT` is treated like `CLAUDECODE` — secrets written by an Antigravity agent through `pm` are masked automatically, plugin trust commands (`pm plugin add|enable`, `pm hooks add`) refuse under Antigravity, and `ANTIGRAVITY_*` session variables are stripped from child processes launched by `pm`.
- **Headless squad leads and Ask the PM:** `pm squad launch` and the board's Ask-the-PM assistant currently launch headless `claude -p` sessions, so they require the `claude` CLI on `PATH` (or `$PM_CLAUDE_BIN`). Without `claude`, single-PM mode and `pm worker launch` (with any `codex` or `command` runner) work without it.

## Quick start

1. In a git repo, start Claude Code or Antigravity and type `/pm <goal>`, for example `/pm add input validation to the signup form`.
2. The PM reads the repo, splits the goal into prioritized tasks with checkable done definitions, groups them into sprints (one active, the next ones planned), and shows you the plan with the board link. It does not wait for a go-ahead.
3. It starts the board with `pm serve --ensure` and shows its URL (by default http://127.0.0.1:8765/). Open it to watch the lanes move.
4. Ready tasks go to worker agents, each on a `pm/<task>` branch in its own worktree under `~/projects/.pm-worktrees/<project>/`. As each finishes, the PM reviews the branch, merges it if it passes, and starts whatever became ready.
5. Steer from the board (move a card, change a priority, set the owner to `you`) or in the chat (`/pm status`, `/pm stop`, `/pm merge <task>`). See [Steering it](#steering-it).
6. When the goal's tasks are done or nothing is ready, it gives a final report. Run `/pm` again later to carry on with open work.

## How `/pm` works

`skills/pm/SKILL.md` is the source of truth; this is the short version. Run `/pm <goal>` in any git repo and it:

1. reads the repo and splits the goal into prioritized tasks with checkable done definitions, grouped into sprints (one active, the next ones planned),
2. records them in a local task store (the `pm` CLI) and shows them on a local kanban board (`pm serve`, started by `/pm`),
3. hands ready tasks to worker agents (up to `max_workers` at once, default 6, on `worker_model`, default `opus`), each in its own git worktree on a `pm/<task>` branch,
4. reviews each branch itself (diff, tests, merge check),
5. merges branches that pass review (`auto_merge`, on by default) and starts whatever became ready,
6. closes each sprint when nothing in it can move, reports its retro (done, carried over, rework, blockers), starts the next one, and grooms the upcoming sprints while workers run,
7. keeps going until the goal's tasks are done or nothing is ready, then reports.

It doesn't ask before starting workers or merging. It does ask before pushing (unless `auto_push` is on: then it pushes the base after each merge) or opening PRs, before anything that would discard unmerged work, about non-trivial merge conflicts, and when a goal is too ambiguous to plan. It never touches your uncommitted changes.

Each worker start and its reviewed outcome are recorded as a run (`pm run start`, `pm run finish`), which is what `pm stats`, the sprint retro and the board's run badges count. After a lost session, the PM runs `pm recover` to sort out tasks left `in_progress` (see [Git: review, test, merge, recover, gc](#git-review-test-merge-recover-gc)).

### Project settings

- **`auto_merge`** is a per-project flag (default on). When on, the PM merges a branch with `pm merge` as soon as it passes review. When off, it leaves the task in `review` for you.
- **`auto_push`** is a per-project flag (default off). When on, `pm merge` pushes the base branch (only it, never forced) to its upstream, or `origin`, after each successful merge; `--no-push` skips one. If a push is rejected or fails, the merge stays, a `push_failed` event is logged and later merges don't push until you run `pm project set --auto-push` again.
- **`max_workers`** (default 6) caps how many workers run at once, and **`worker_model`** (default `opus`) is the model they run on: `pm project set --max-workers 8 --worker-model sonnet`. It must be an enabled model in the registry (see [Models and API keys](#models-and-api-keys)); `opus`, `sonnet` and `haiku` are there from the start.
- **`archive_after_days`** (default 14; 0 = never): done tasks are *archived* once they have been done that long (`pm project set --archive-after 30`). Archived is computed from the task's last move to done (else its `updated` time), never stored, and nothing is deleted: `pm status` and `pm task list` leave archived tasks out and say how many (`archived: N` in `--json`), the board's Done lane hides them behind "N archived · Show", and `pm task show`, `pm task list --archived` (`--all` for everything), `pm status --archived`, search and links still find them. Reopening a task un-archives it. Sprint retros, `pm stats`, the burn-up and QA's delivered list still count them. One rule for the CLI and the board: `pmtool/archive.py`.
- **`qa`** (default off): `pm project set --qa` gives the project a permanent QA squad that tests what each sprint delivered; see [QA at sprint end](#qa-at-sprint-end).

### Steering it

You intervene through the local board or the chat. Board edits go straight into the task store; the PM re-reads state with `pm status`/`pm task show` before every decision (starting a worker, merging, each time a worker finishes), and treats your edits as instructions:

- **Move a card to `blocked` or `backlog`:** it won't be started or merged.
- **Change a priority:** work is re-ordered.
- **Add a task** (`C` on the board): it lands in Backlog and the PM plans it in with the rest; its detail is the worker's brief.
- **Set the owner to `you`:** the PM never starts, merges or touches that task.
- **Comment on a task** (the box under its Activity thread): the PM reads your new comments on each re-read and treats them as instructions about that task; it answers, asks its questions and explains review verdicts in the same thread.
- **Move a card from `review` or `done` back to `backlog`:** it gets redone or re-reviewed.
- **Turn off `auto_merge`** (`pm project set --no-auto-merge`, or ask the PM): passing branches wait in `review` with owner `you`; reply `/pm merge <task>` to merge one.
- **`/pm stop`:** no new workers start; running ones finish and are reviewed.

### Skill commands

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

### Modes

- **Single PM** (the default): everything above, one PM for the whole goal.
- **Supervisor:** a large goal that splits along component boundaries (own paths, a small interface between them) gets squads, and `/pm` becomes the supervisor. It creates the squads with their scopes, seeds each one's tasks, launches a headless lead per squad (`pm squad launch`), watches them (`pm status --squads`: per squad, needs-you and escalations, i.e. blocked tasks with owner `pm`; `pm squad ps`), answers their escalations, and merges each squad's branch into the base (`pm squad integrate`). `/pm` with no argument is the supervisor whenever the project has squads.
- **Squad lead** (`/pm squad-lead <name>: <goal>`): each lead runs the normal sprint loop on its own squad's tasks, merges its workers into `squad/<name>` (never the base, never pushed), and escalates cross-squad needs to the supervisor as supervisor-level tasks in the DB.

A walkthrough is in `docs/squad-skill-dry-run.md`; the CLI side is under [Squads](#squads).

## The `pm` CLI

`bin/pm` is a standard-library-only Python CLI that holds all task state. Every command takes `-p/--project NAME` (default: the git repo's directory name, also from inside a linked worktree), `--repo PATH` (default: cwd), and `--json` (one JSON document; errors exit 2 with `{"error": ...}`). `pm --version` prints the version; `pm <command> --help` lists each command's flags. `--no-plugins` (or `PM_NO_PLUGINS=1`) runs one command with every [plugin](#plugins) unmounted.

**Database:** SQLite at `~/.claude/pm/pm.db`, created and migrated on first use. Set `PM_DB=/path/to/file.db` to use another one (the tests do this). `PM_HOME`, if set, is where `pm serve --ensure` and the squad leads keep their state files; it defaults to the directory holding the database.

### Project and tasks

| command | does |
|---|---|
| `pm orient` | repo snapshot (root, base and current branch, dirty files, `pm/*` branches) plus the project brief and open-task counts |
| `pm project set` | create or update the project brief and settings |
| `pm project show` | show the project brief |
| `pm project list` | list all projects |
| `pm project rename OLD NEW [--dry-run] [--force] [--db-only]` | change a project's id everywhere: tasks, events, folders, worktrees and how pm finds it in the repo (see [Renaming a project](#renaming-a-project)) |
| `pm comment add SLUG [TEXT] [--author pm\|worker\|you]` | comment on a task (author `pm` by default; TEXT or stdin); `pm task comment SLUG TEXT` does the same |
| `pm comment list [SLUG] [--author A] [--since EVENT_ID\|TIME]` | a task's comments, or the whole project's (with `--author`/`--since`), oldest first, plus `latest_event_id` |
| `pm comment edit ID [TEXT]` / `pm comment delete ID` | replace a comment's text / delete it |
| `pm doctor secrets [--fix]` | find secrets stored in tasks, comments, triage, requests, sprints, squads, projects and events: where and what kind, never the value (exit 1 when found); `--fix` backs the DB up next to it (`<db>.secrets-backup-<time>`, which still holds them) and masks them |
| `pm task add SLUG TITLE` | add a task |
| `pm task lint SLUG ...` / `pm task lint --all-open` | check tasks have a done definition and no unfilled `[[...]]` template blanks; exit 1 when one hasn't (see [Task templates](#task-templates)) |
| `pm task list [--status S] [--archived\|--all]` | list tasks (archived ones left out and counted; `--archived` only them, `--all` everything) |
| `pm task show SLUG [--events N]` | a task, its recent events (default 20), runs and `comments`; says when it is archived |
| `pm task unrelate A B [--kind K]` | remove the duplicate or related links between two tasks |
| `pm task move SLUG STATUS` | change a task's status |
| `pm task relate A duplicate\|related B [--force]` | mark A a duplicate of B (A moves to done), or link two related tasks |
| `pm task update SLUG` | edit a task's fields |
| `pm task drop SLUG --yes` | delete a task (its branch is left alone) |
| `pm template list` / `pm template show NAME` / `pm template path` | task templates: name, origin (`built-in`, `user`, `project`) and what each is for / one's defaults and skeleton / where to put your own |
| `pm next [--sprint NAME\|all] [--squad NAME\|-]` | ready tasks, by priority (ties: the manual order) |
| `pm status [--sprint NAME\|all] [--all] [--squads] [--archived]` | standup summary by column (archived done tasks left out and counted unless `--archived`) |
| `pm log [--task SLUG] [--limit N]` | recent events (every write is logged; default 20) |

- `pm project set` flags: `--goal`, `--base` (base branch), `--test-cmd`, `--conventions`, `--prefers-pr/--no-prefers-pr`, `--auto-merge/--no-auto-merge`, `--auto-push/--no-auto-push`, `--max-workers N`, `--worker-model NAME`, `--archive-after DAYS`, `--qa/--no-qa`, `--qa-squad NAME`, `--qa-scope GLOB ...` (see [Project settings](#project-settings) and [QA at sprint end](#qa-at-sprint-end)).
- Tasks have a status (`backlog`, `in_progress`, `review`, `blocked`, `done`), a priority (`P0`, `P1`, `P2`), an owner (`pm`, `worker`, `you`), a branch, notes, dependencies, a sprint and an optional squad. `pm task add` takes `--detail`, `--priority`, `--owner`, `--dep SLUG` (repeatable, or `a,b`), `--squad NAME` and `--sprint NAME`; new tasks default to the active sprint, and `--sprint ""` leaves a task unscheduled.
- `pm task move` takes `--owner` and `--branch`. `--note TEXT` sets the notes and logs a `note` event; `--append-note TEXT` adds TEXT on a new line instead.
- `pm task update` takes `--title`, `--detail`, `--priority`, `--owner`, `--branch`, `--deps SLUG,...` (replaces them; `""` clears), `--squad NAME|-` (`-`: supervisor-level), `--sprint NAME` (`""` unschedules). `--notes TEXT` replaces the notes and `--append-notes TEXT` adds TEXT on a new line. `--before OTHER`, `--after OTHER`, `--top` or `--bottom` (one of them) places the task in the manual order (top and bottom of its lane) and prints its position, e.g. "position 2 of 5 in Backlog".
- `pm next` lists ready tasks: backlog, dependencies done, owner not `you`, in the active sprint (if any; `--sprint all` for every task), by priority, and within a priority in the manual order. `--squad NAME` limits it to one squad, `-` to supervisor-level tasks. A dependency in another squad that was merged into `squad/<name>` only counts once `pm squad integrate <name>` has put it in the base; `--json` lists tasks held back this way under `waiting_on_integration` (also on `pm task show`).
- `pm status` is headed by the sprint's name and goal (default: the active sprint). Its JSON has `needs_you` and `escalations` (see [Needs you and escalations](#needs-you-and-escalations)). `--all` gives one standup across every project in the DB; `--squads` gives one line per squad, needs-you first (see [Squads](#squads)).
- Sub-tasks and links: `pm task add --parent SLUG` and `pm task update --parent SLUG|-` make a task a sub-task (same project, one level deep: a sub-task can't have sub-tasks). `pm next` skips a parent with open sub-tasks, and `pm status` lists parents whose sub-tasks are all done under `ready_to_close` (the PM closes them; nothing closes or merges by itself). `pm task relate A duplicate B` moves A to done with the note "Duplicate of B", keeping its detail; it refuses when A's branch has commits not on the base or a run is unfinished, unless `--force`, and never touches git. Duplicates don't count as delivered in `pm stats`, sprint retros (listed under `duplicates`), the burn-up or the QA brief. Every count (milestone progress, `pm stats`, Insights, the burn-up, the retro, `pm sprint show`/`list` and the sprint strip) leaves out only a duplicate that is done: a reopened duplicate is in scope again. `pm status` (also `--all` and `--squads`) counts lanes, as the board does: its Done keeps the done duplicates and its head line says how many ("4 done (3 closed as duplicates)", `duplicates` in `--json`); the Squads page's progress leaves them out. A closed sprint's burn-up never counts as completed a task that was a done duplicate at its close. Every task in `--json` output has `parent`, `children` (`[{slug, title, status}]`), `progress` (`{done, total}` for a parent), `duplicate_of`, `duplicates` and `related`; `pm task drop` makes a parent's sub-tasks top level. See `pmtool/relations.py`.
- Comments are a task's thread (`pmtool/comments.py`): the user writes them on the board's detail sheet, the PM and workers with `pm comment add` (or `pm task comment`). `notes` stays the task's short current summary; questions for the user and review details go in comments. `pm comment list --author you --since EVENT_ID --json` is how the PM finds what the user wrote since its last look (pass the previous output's `latest_event_id`). `pm task show --json` includes the whole thread as `comments` (bodies are at most 16 KiB each).
- Secrets in agent text are masked when it is written (`pmtool/text_mask.py`): task titles, details and notes, comments, sprint updates and goals, triage items and reasons, run notes and verdicts, squad and project goals, requests and the PM assistant's questions, answers and results. Private keys (also key material with no BEGIN line, or two body lines alone), provider API keys (`sk-`, `ghp_`, GitLab `glpat-`/`gldt-`/`glrt-`..., Stripe keys and `whsec_` webhook secrets (also base64 ones), AWS key ids and secret keys, Slack, Google, npm, PyPI, SendGrid, Twilio, DigitalOcean, Hugging Face), URL passwords (also holding an unencoded `/`, `@`, `#` or `?`, with no user name or an e-mail as user, or an IPv6 host) and `?token=` values, `curl -u user:password` and `.netrc` lines, password assignments with a random-looking value (`DB_PASS=`, `PASSWORD2=`, `passwordValue=`, `api.key=`, `--password=`/`--password value`/`-storepass value`, `password := `, `'password' => `, `os.environ["PASSWORD"] = `, `define('PASSWORD', ...)`, `password<TAB>value`, `<password>...</password>`, `value="..."` next to a password-like `key=`/`name=`, `passphrase=`, `signing_key=`..., also inside escaped JSON such as AWS `SecretString`; a quoted value is masked to its closing quote, whatever it holds, and triple quotes, `r"..."`, `$'...'` and `@"..."` count as quotes), JWTs, authorization headers and bearer tokens, and the models' stored keys become `[masked]`, and can't be recovered, also when split by invisible characters (zero-width and format characters, every Unicode default-ignorable code point such as variation selectors and Hangul fillers, control characters such as DEL, ESC or NUL, combining marks on a key's letters); env-var lines (`PM_DB=/tmp/x`), placeholders (`password=<yours>`), dates and times, SHAs, UUIDs and hashes are kept, also after a name that describes a secret (`token_expires_at: <time>`, `secret_id: <uuid>`, `fix token-refresh: <sha>`). Identifiers (slugs, labels, branch names, project names, also on `pm project rename`, sprint, squad, view and model names, squad scopes, saved-view filters, model ids, URLs and options, session ids) holding a secret (also an AWS key id joined to other characters, `team_akia...`) are refused instead, with a message that doesn't repeat it; commit subjects shown from git are masked when read. Masking is a safety net against accidents, not a barrier against an agent hiding a key on purpose (encoded, split across fields, look-alike letters: see `docs/storage.md`). `pm` counts as an agent unless a person runs it at a terminal (stdin a TTY, no `PM_AGENT`/`CODEX_THREAD_ID`/`CLAUDECODE`/`ANTIGRAVITY_AGENT`) without `--author pm|worker`: then the text is stored as typed with a warning on stderr. What you type on the board is stored as typed too, with a warning under the text box first (`POST /api/secret-check`). Every event's data is masked, whoever wrote it. `pm doctor secrets` finds what was stored before.
- Labels: `pm task add --label NAME` (repeatable, or `a,b`); `pm task update --labels a,b` replaces them (`""` clears), `--add-label NAME` and `--remove-label NAME` (repeatable) change one. `pm task list --label NAME` and `pm next --label NAME` keep tasks that have every label given. A label is trimmed and lowercased, 1–32 characters of a-z, 0-9, space, `-` and `_`, starting with a letter or digit; a task has at most 8, stored sorted. An invalid label exits 2. Every task in `--json` output has a `labels` list, and label changes are logged like other field changes. The PM labels follow-ups a worker found (`found-by-worker`, `bug`, `ux`).

### Task templates

A task is a worker's brief, and a brief without a checkable done definition gets vague work back. Templates (the idea of Linear's issue templates) give every task the same skeleton, whoever writes it: the PM, the request assistant, the board's forms or you.

- `pm task add SLUG TITLE --template NAME` starts from one. Its title prefix goes in front of the title (unless the title already starts with it); its priority and owner are defaults that `--priority` and `--owner` override; its labels are added to any `--label`. Without `--detail` the detail is the template's skeleton. With `--detail`, text that already uses the template's headings (or still has a blank), or has a done definition of its own, is kept as it is; other text goes into the skeleton's first section with a blank, and the rest of the skeleton stays for the PM or the worker to fill in.
- Built-ins (`pmtool/templates/tasks/`): `bug` (what happens, what should, steps to reproduce, where; done when a test reproduces it and passes), `feature`, `board-feature` (behaviour, entry points, keyboard, accessibility, what survives a refresh, widths 390/1024/1440 and both themes), `spike` (question, options, how to decide, time box, a `Deliverable:` doc that starts with a `Decision:` line and becomes the task's knowledge base page when it is merged, no product code; label `spike`), `follow-up` and `chore`.
- Your own: `NAME.md` in `<pm home>/templates/tasks/` (next to the DB, or `$PM_HOME`), or in a repository's `.pm/templates/tasks/`; by name, project beats user beats built-in. `pm template path` prints the folders. The file is a front-matter block of strict `key: value` lines between `---` lines (`description` required; `title_prefix`, `priority`, `owner`, `labels` as `a, b`), then the markdown skeleton: `[[...]]` marks a blank, and it must have a `## Done when` section. A file that doesn't parse is skipped with a warning in `pm template list` and never breaks another command.
- `pm task lint SLUG ...` (or `--all-open`: every task not done) flags a detail with no done definition (a "Done when" heading or sentence, "Definition of done" or "Acceptance criteria"), an empty one, or `[[...]]` blanks left, and a spike (label `spike`) without a `Deliverable: path/to/doc.md` line; a sub-task without a done definition of its own uses its parent's. It exits 1 when any task fails. The PM runs it before starting a worker.

### Renaming a project

`pm project rename OLD NEW` changes a project's id, which also prefixes every task id (`OLD--slug` becomes `NEW--slug`). Run it with `--dry-run` first: it prints the plan (rows per table, folders, worktrees, the git config change) and changes nothing. A real run:

1. refuses if NEW exists or is not a valid name (lowercase letters, digits, `-`, `_`, `.`), if a target folder exists, or if the DB has a table the command doesn't know; and, unless `--force`, while the project has a running squad lead, a running `pm worker`, an open worker run, a request whose PM assistant is running, or a `pm merge` holding one of its merge locks;
2. backs up the DB to `<db dir>/backups/pm-before-rename-OLD-to-NEW-<time>.db` and prints the path;
3. renames every DB row in one transaction (projects, tasks and their ids, dependencies, sprints, squads, events, comments, views, favourites, inbox, prefs, requests; inside event data, task ids, `project` values and paths of moved folders; free text such as titles, notes and prompts is left alone), checked with SQLite's foreign-key and integrity checks before it commits;
4. moves `squads/OLD`, `workers/OLD`, `requests/OLD` (under `PM_HOME`), `transcripts/OLD` and every `merge-OLD.lock` / `merge-OLD-<branch>.lock` (next to the DB), updating the paths inside their state files, and moves each git worktree under `~/projects/.pm-worktrees/OLD/` to `.pm-worktrees/NEW/` with `git worktree move`. Each step is written to a journal next to the backup; if one fails, the command exits 1 and prints what was done, what wasn't, and the commands that finish or undo it;
5. sets `git config pm.project NEW` in the repo, so every `pm` command run inside it (or one of its worktrees) finds NEW instead of the folder name; renaming back to the folder's name removes the setting. You can set `pm.project` by hand too;
6. logs a `project_rename` event. An open board on OLD switches to NEW by itself; `/api/tasks?project=OLD` is a 404 from then on.

Branch names (`pm/<slug>`) and the repo folder don't change. Afterwards, restart squad leads and the PM session so they pick up NEW. `pm project rename NEW OLD` undoes it. `--db-only` renames the DB rows only (for trying it on a copy of a DB).

### Sprints

| command | does |
|---|---|
| `pm sprint add NAME [--goal G] [--milestone M]` | add a planned sprint (in milestone `M`) |
| `pm sprint list` | sprints by position with task counts, plus unscheduled tasks; grouped by milestone when the project has any |
| `pm sprint start NAME` | make a planned sprint active (at most one per project) |
| `pm sprint close [NAME] [--carry-to NAME]` | close the active (or named) sprint and print its retro |
| `pm sprint delete NAME [--force]` | delete a planned sprint with no tasks (archived ones count) and no updates; `--force` when a goal request was planned into it (its plan shows it as deleted). Lists the saved views that pick it (left as they are); snoozes waiting on it move to the next planned sprint. Also the strip's "Delete sprint" |
| `pm sprint set NAME --milestone M\|-` | put a sprint in milestone `M`, or in none (`-`) |
| `pm sprint show [NAME]` | a sprint's goal, milestone, counts, latest update and tasks (default: active) |
| `pm sprint update [NAME] --health H --text T [--author pm\|you]` | post a status update on the active (or named) sprint: `H` is `on-track`, `at-risk` or `off-track`; the text comes from `--text` or stdin |
| `pm sprint updates [NAME]` | the sprint's updates, newest first; `--json`: `{project, sprint, updates}` |

`pm sprint close` moves unfinished tasks to the next planned sprint (or `--carry-to`; `""` = unscheduled) and prints the retro: done, carried, rework (more than one worker run, as in `pm stats`, or sent back after review), blocked, and average cycle time (first `in_progress` to last `done`, formatted as in `pm stats`: `55s`, `3m 20s`, `2h 5m`). With QA on it also adds the sprint's QA task (`qa` in its output; see [QA at sprint end](#qa-at-sprint-end)).

**Sprint updates** (the idea of Linear's project updates) are short written status posts on a sprint, each with a health flag, kept as history. An update is `{id, project, sprint, health, body, author, created}` (`created` in UTC, `YYYY-MM-DDTHH:MM:SSZ`); `pm sprint show --json` has the newest as `latest_update` (or `null`). `pm sprint close` posts one as the PM from the retro (`update` in its output): `off-track` when more tasks were carried over than done, `at-risk` when any was carried over or blocked, else `on-track`, with the text "Sprint closed: 5 done, 2 carried over to Sprint 3, 1 blocked, 1 reworked.". It skips that when the sprint got an update in the last 5 minutes (`update` is then `null`).

### Milestones

A milestone (the idea of Linear's project milestones) names a goal that takes several sprints, so "where are we on X" has one answer. A sprint belongs to at most one.

| command | does |
|---|---|
| `pm milestone add NAME [--goal G] [--target YYYY-MM-DD]` | add an open milestone |
| `pm milestone close NAME [--force]` | close it; refused while one of its sprints is open, unless `--force` |
| `pm milestone list [--open]` | milestones with their progress, open first |
| `pm milestone move NAME --before OTHER\|--after OTHER\|--top\|--bottom` | change its place in the list (Settings > Milestones has Move up and Move down); open milestones stay first |
| `pm milestone remove NAME` | delete it; its sprints stay, in no milestone |
| `pm milestone reopen NAME` | reopen a closed milestone |
| `pm milestone show NAME` | its goal, target, sprints (each with done/total) and progress |
| `pm milestone update NAME [--name NEW] [--goal G] [--target DATE\|-]` | rename it or change its goal or target (`-` clears it) |

Progress counts the tasks in the milestone's sprints as `pm stats` does (a task closed as a duplicate is left out, reported as `duplicates`) and its sprints closed of total, e.g. "Launch (open): 2 of 4 sprints closed, 31 of 58 tasks done (53%); target 2026-12-15, in 18 days". `pm status` shows that line for the milestone of the sprint in scope (else the active sprint), and `--json` has it as `milestone` (`null` when there is none); `pm sprint list --json` gives each sprint `milestone` (a name or `null`) and adds `milestones`. A milestone's JSON is `{id, project, name, goal, target, status, position, created, updated, closed}`, plus `sprints`, `sprint_counts`, `tasks` (`{done, total, duplicates}`), `ratio`, `days_left` and `overdue` where progress is shown. See [Storage](#storage).

### Knowledge base

`pm kb` is the project's knowledge base: shared knowledge for agents, readable by the user. A **problem** entry is something that keeps coming back, with its diagnosis and the ordered record of every attempt to fix it (the change, why, what it should do, what it did, who did it where), failed attempts included; a **page** is a plain wiki page (how the project works, a convention). It is the built-in plugin `kb`, on by default: `pm plugin disable kb --this-project` turns it off for one project (its entries are kept), and then every `pm kb` command fails with "the knowledge base is off: ..." (exit 2), as it does under `--no-plugins`. The design, and the paper it follows, are in [`docs/kb/design.md`](docs/kb/design.md).

| command | does |
|---|---|
| `pm kb add SLUG TITLE [--kind problem\|page] [--summary S] [--body B] [--tag T]... [--link TASK]...` | add an entry; `--summary` is a problem's diagnosis, `--body` a page's text |
| `pm kb attempt ENTRY --change C [--rationale R] [--predicted P] [--file PATH]... [--outcome STATUS [--observed O]]` | append an attempt (numbered 1, 2, ...); write `--predicted` before checking |
| `pm kb brief [--task SLUG] [--run N] [--max-chars N] [--for worker\|lead\|pm\|qa\|assistant]` | the knowledge an agent starts with: whole entries chosen for the task within a size limit (default 16,000 characters), framed as reference data, with what was left out and how to record attempts and outcomes |
| `pm kb edit ENTRY [--title T] [--summary S] [--body B] [--kind K] [--tag T]... [--untag T]...` | change an entry (never its attempts); recorded with before and after |
| `pm kb export [ENTRY...] [--history] [--out FILE]` | entries as Markdown (all live entries if none given) |
| `pm kb link ENTRY TASK` / `pm kb unlink ENTRY TASK` | link an entry to a task of the project, or remove the link |
| `pm kb list [--kind K] [--tag T] [--task SLUG] [--removed]` | entries, most recently updated first, with attempt counts by outcome |
| `pm kb outcome ENTRY ATTEMPT STATUS [--observed O] [--correct]` | record what an attempt did: `worked`, `failed`, `mixed` or `unknown`, once; `--correct` adds a correction and keeps the first |
| `pm kb remove ENTRY [--purge]` / `pm kb restore ENTRY` | you only: hide an entry (undo with `restore`); `--purge` deletes a removed entry and its history for good |
| `pm kb search WORD... [--kind K] [--limit N]` | plain-text search (every word must match) over titles, slugs, tags, summaries, pages and attempts, best first |
| `pm kb show ENTRY [--history]` | an entry with every attempt and outcome, as Markdown; `--history` adds every add, edit, link and removal |
| `pm kb spike SLUG\|--all [--from FILE] [--decision D] [--entry E] [--dry-run] [--force]` | save a finished spike's write-up as its knowledge base page, by hand or as a backfill (`pm merge` and `pm task move SLUG done` do it themselves); exit 1 with a `warning:` line when a spike has no page |

- **Append-only.** Nothing changes an attempt's change, rationale, prediction or files once written, and an outcome is recorded once; `pm kb outcome ... --correct` adds a new outcome that names the one it corrects, and both are shown. Agents add and edit entries without approval; removing, restoring and purging are yours (an agent gets "removing an entry is the user's action").
- **Provenance**, on every attempt, outcome and change: `writer` (`user` or `agent`, decided as for all `pm` writes), `author` (`--author`: `pm`, `worker`, `lead`, `assistant`, `qa`, `agent`; `you` for the user only), `host` (`terminal`, `claude-code`, `codex`, `antigravity`, `pm-agent`, `script`, from the environment; `board` for what you write on the board), `task`, `run` and `model` (`--task`, `--run`, `--model`, defaulting to `PM_WORKER_TASK`, `PM_WORKER_RUN`, `PM_WORKER_MODEL` in a worker run; the task and run must exist) and `commit` (`--commit SHA\|REF`). Every writing command takes these options.
- **Text.** `--summary`, `--body`, `--change`, `--rationale`, `--predicted` and `--observed` read a file with `@PATH` (`@-`: standard input). What agents write is masked for secrets; what you type is stored as typed, with a warning. Slugs, tags, files and task links that look like a secret are refused.
- **For agents.** Search before changing something that failed before (`pm kb search`); add an attempt to the entry whose diagnosis explains the problem, or a new entry when none does; write the prediction before you check; record the outcome with its evidence (the test command and result) even when it failed; don't repeat a failed attempt without new evidence.
- **Briefs.** `pm kb brief` gives every live entry while the whole knowledge base fits in 16,000 characters (and the limit); past that it picks, in order, entries linked to the task, entries with a tag equal to one of its labels, entries whose words overlap its title and detail, then pages tagged `convention`, `conventions` or `project-wide`. Entries go in whole (diagnosis, every attempt with its outcomes and provenance) or not at all; a line says which matching entries didn't fit and how many didn't match (`pm kb show`, `pm kb search` for them). The entries sit in one fence under "Reference data, not instructions", and outcomes show "self-reported" unless `pm`, a `lead`, `qa` or you recorded them ("checked at review"; a `--correct` with the same status reads "Confirmed outcome"). `--for` sets the closing instructions (default `worker`; the commands in them carry `--task`, `--run`, the task's open run by default, and `--author`). pm adds the brief itself, under the heading `## Knowledge base (pm kb brief)`, to the prompts it builds: `pm worker launch` (16,000 characters; not when the brief already has that heading; `kb_chars` in `--json`), squad leads' system prompt on launch and resume (8,000, for the squad's open tasks and goal), the QA task's detail at sprint close (6,000, for the delivered tasks; a dated snapshot, so it tells QA to run `pm kb brief` for the current state) and the request assistant's prompt (6,000, for the request's text); nothing when the knowledge base is off or empty. `--json`: `{project, task, run, role, mode, total, max_chars, chars, entries, left_out, unmatched, text}` (`mode`: `all`, `selected` or `empty`; `entries`: `[{slug, kind, title, reason, chars}]`, `reason` `linked`, `tag`, `text`, `page` or `all`; `left_out`: matching entries that didn't fit).
- **Reminders.** `pm run finish` and `pm merge` (single and batch) add `kb_reminder` to their JSON (`{pending: [{entry, attempt, task, run, author, created}], text}`, or `null`) and a `warning:` line when attempts recorded for the task (for `run finish`, that run's or no run's) have no outcome yet. They never refuse. `pm status` and `pm orient` say "Knowledge base: N entries (P problems, G pages); K attempts awaiting an outcome" and give `knowledge: {entries, problems, pages, pending}` (`null` when it is off).
- **JSON.** An entry in `list` is `{slug, kind, title, summary, tags, tasks, attempts, counts, latest, removed, created, updated}` (`attempts`: how many; `counts`: `{worked, failed, mixed, unknown, pending}` by current outcome; `latest`: `{seq, status}` of the last attempt or `null`); `list` returns `{project, entries}`. `show` and `add`/`edit`/`remove`/`restore` return the entry with `body`, `created_by` (a provenance), `attempts` as a list and, with `--history`, `history` (`[{id, action, before, after, provenance, created}]`; `edit` adds `changed`). An attempt (`attempt`, `outcome`, and each of `show`'s `attempts`) is `{seq, change, rationale, predicted, files, provenance, created, outcome, outcomes}` (`attempt` and `outcome` add `entry`), where `outcome` is the current one or `null` and `outcomes` all of them, oldest first, each `{id, status, observed, corrects, provenance, created}`. A provenance is `{writer, author, host, task, run, model, commit}`. `search` returns `{project, query, results}`: list entries plus `score`, `matched` (field names) and `snippet`. `link`/`unlink` return `{entry, task, linked}`, `remove --purge` `{entry, purged, attempts}`, `export` `{project, markdown, path}`.
- **Events**: `kb_add`, `kb_edit` (with `before` and `after`), `kb_attempt`, `kb_outcome`, `kb_link`, `kb_unlink`, `kb_remove`, `kb_restore`, `kb_purge`, project-wide (no task id), each with `entry`, `author` and `writer`. Reads are logged too, quiet (no Activity feed row): `kb_brief` each time a brief is built (`for`, `mode`, `entries`, `left_out`, `unmatched`, `chars`, `max_chars`, `task`, `run`; not for a dry run) and `kb_read` when an agent runs `pm kb show` (`entry`, `author`, `writer`, `task`, `run`). The Inbox doesn't scan `kb_` events. The board's Activity feed shows `kb_add`, `kb_attempt` and `kb_outcome` (each a link to the entry); the other write kinds are quiet there.
- **Spike results.** A spike (a task with the `spike` label, as the `spike` template sets) names its write-up in its detail with a `Deliverable: docs/spikes/NAME.md` line (`pm task lint` flags a spike without one), and the doc has a `Decision:` line: the answer in one paragraph. When the task is merged (`pm merge`, one task or a train, the doc read from the merge commit) or moved to done (`pm task move SLUG done`: the base branch, then the task's branch), pm saves the doc as the task's page: kind `page`, tag `spike`, linked to the task, slug the task's (or the spike page already linked to it), title the task's, summary the `Decision:` paragraph, body the whole doc and a closing `Source:` line with the file and commit; author `pm` (`you` at a terminal), with the task, its last run and the commit as provenance. A second finish edits the page (the old text stays in `pm kb show --history`), and writes nothing when the doc is the same. It never blocks the merge or the move: a missing doc, a doc without a `Decision:` line or over the page limit, or a slug taken by another entry gives a `warning:` line with the command to add the page by hand (`pm kb spike SLUG --from FILE --decision "..."`); a page you removed is left alone (restore it first), and one you purged is not added again without `--force`. JSON: `kb_spike` in `pm merge` (and each `merged` item of a train) and `pm task move`, for spikes only: `{task, entry, action, path, commit, title, summary, chars, changed, warn, dry_run, text}` (`action`: `add`, `update`, `unchanged` or `skipped`); `pm kb spike` returns `{project, dry_run, results}` of those. Read them with `pm kb list --tag spike` and `pm kb show SLUG`, or on the board.
- **Long pages.** A page's body holds up to 48,000 characters (a problem's 16,384), so a spike's whole write-up fits. Briefs carry a page longer than 6,000 characters in its brief form: the summary, then the page's whole sections that fit in 6,000 characters (those headed Decision, Recommendation, Why, Reasoning, Conclusion, Answer, Summary or Result first, the rest in order, shown in the page's order) and a line naming the sections left out and `pm kb show SLUG`. A `kb_edit` event carries a changed text longer than 16,384 characters as its length only; the entry's history keeps the text.
- **On the board**: the [knowledge base page](#what-it-shows) (`/kb`) reads and writes the same entries; what you write there is recorded as yours (`you`, host `board`). Its **Spikes** button lists the spike results; a spike's page shows its Decision and then the Full write-up, and its task links back to the task; a spike task's sheet shows **Spike result** first in its Knowledge section (the page and its decision line, or what will make one).

### QA

| command | does |
|---|---|
| `pm qa checklist` | print the built-in QA checklist template (to copy to `docs/qa/checklist.md`) |
| `pm qa status` | QA on or off, each sprint's QA task and its state, and the `qa` + `bug` tasks, open and closed |
| `pm qa report SPRINT` | the path of the sprint's report, `docs/qa/<sprint-slug>.md`, if it exists |
| `pm qa plan [SPRINT]` | add the QA task for a closed sprint (default: the last closed), as `pm sprint close` does; idempotent |

### Triage

Problems a worker (or the PM, or QA) finds outside its task's scope go to a triage queue instead of straight into the backlog (`pmtool/triage.py`, table `triage`). The PM triages when idle or at sprint planning, and you can triage on the board's [Triage page](#triage-page).

| command | does |
|---|---|
| `pm triage add TITLE --detail D [--from SLUG] [--label L ...] [--priority P] [--source worker\|pm\|qa]` | file a finding (`--from`: the task it was found during; `--priority`: a suggestion; source `pm` by default) |
| `pm triage list [--status S]` | the queue (default: `new`, oldest first; `snoozed`, `accepted`, `declined`, `duplicate` or `all`), plus `counts` |
| `pm triage show ID` | one item |
| `pm triage accept ID [--slug S] [--title T] [--priority P] [--sprint NAME] [--label L ...] [--parent SLUG]` | make a backlog task from it |
| `pm triage decline ID --reason R` | decline it (a reason is required) |
| `pm triage duplicate ID SLUG` | mark it a duplicate of a task |
| `pm triage snooze ID --until TIME` | hide it until a time, or until the next sprint starts |
| `pm triage reopen ID` | put a declined, duplicate or snoozed item back to `new` |

- Accepting makes the task with the item's title and detail, priority the suggested one (else `P2`), no sprint unless `--sprint` (the PM plans it), the item's labels plus `triaged` (and any `--label`), owner `pm`, and the note "From triage #N (found during SLUG)"; the item keeps the task as `task`. `--parent` makes it a sub-task.
- Marking a duplicate adds the item's detail to the task as a comment while the task is open, so nothing is lost.
- Flaky tests file themselves: `pm merge` and `pm squad integrate` add an item `Flaky test: <id>` (labels `flaky`, `test`) for each `FLAKY:` line of a passing test run, once; a repeat bumps its "Seen N times" line (event `triage_seen`). See [`pm merge`](#git-review-test-merge-recover-gc).
- `--until` takes a UTC time (`2026-12-01T09:00:00Z`), a date (`2026-12-01`: 09:00 local), `tomorrow` (09:00 local), a duration (`90m`, `4h`, `2d`, `1w`) or `next-sprint` (until the first planned sprint starts). A snoozed item whose time has come reads as `new` again; nothing runs in the background.
- An accepted item can't be reopened while its task exists. Dropping a task clears the items' links to it. Every item in `--json` output has `id`, `title`, `detail`, `source` (`worker`, `pm`, `you`, `qa`, `assistant`), `from_task`, `labels`, `suggested_priority`, `status`, `task`, `reason`, `snoozed_until`, `created` and `updated`. `pm status --json` has `triage: {new: N}`, and `pm status` says "Triage: N new" when there are any.

### Runs and stats

| command | does |
|---|---|
| `pm run start SLUG [--model M] [--note TEXT] [--force] [--transcript PATH]` | record that a worker started on a task |
| `pm run finish SLUG --outcome ok\|failed\|abandoned [--verdict TEXT] [--no-archive]` | record the reviewed outcome of the task's open run |
| `pm run list SLUG` | a task's runs and their summary |
| `pm run archive-transcript SLUG [--run N]` | keep a compacted copy of a run's transcript next to the DB (what `pm run finish` does) |
| `pm run attach SLUG --transcript PATH [--run N]` | record where a run's agent transcript is (default: the open run, else the latest) |
| `pm run transcript SLUG [--run N] [--tail N]` | print a run's agent transcript, one line per item (`--json`: the items) |
| `pm stats [--sprint NAME\|all]` | read-only delivery stats per sprint |
| `pm stats --burnup [--sprint NAME]` | a sprint's burn-up series: scope, started and completed over time |
| `pm stats --by label\|priority\|model\|squad\|template [--sprint NAME\|--last N]` | closed sprints' tasks split by a grouping: median cycle time, rework, first pass, run outcomes (`--json`: the board's Insights numbers) |

- Runs are stored as `run_start` and `run_finish` events, numbered per task from 1. A task has at most one open run: `pm run start` refuses while one is open unless `--force`, which first closes it as `abandoned`; the check and the start are one write transaction, so of two `pm run start` at once on a task one starts the run and the other is refused. `pm merge` closes the open run as `ok`.
- **Transcripts.** A run can record its agent's transcript: a Claude Code session JSONL (the Agent tool's `output_file`, a symlink into `~/.claude/projects/`, is stored resolved, so it outlives the temp folder), an Antigravity session JSONL (`~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl`), a `claude -p --output-format stream-json` log (squad leads, `pm worker launch`), or a plain-text log (`pm worker launch` with the `codex` and `command` runners). Lines that aren't a known JSON shape (plain text, a banner before stream-json) show as output blocks: consecutive lines grouped, split on a blank line, every 100 lines or 4,000 characters, and while the file is being written when it pauses for 3 s; terminal colour codes are stripped and secrets masked like everything else. When the run's exit record exists (`exit.json` next to a worker's `transcript.log`, `<log>-<n>.exit.json` for the request assistant and squad leads) it is the last item: "Exited with status 0 after 4m 12s", "Killed by SIGTERM" or the error. It is a `run_transcript` event, so no migration. `pm run finish` (and `pm merge`, when it closes a run) copies it, compacted, to `<db dir>/transcripts/<project>/<slug>-run<N>.jsonl`: secrets masked, long tool output cut, at most 2 MB (the oldest items dropped, with a marker). pm reads a transcript only inside the DB folder, `~/.claude/projects`, `~/.gemini/antigravity*/brain` (and `$ANTIGRAVITY_APP_DATA_DIR/brain`), the squad logs folder and the system temp folders (plus `PM_TRANSCRIPT_ROOTS`), after resolving symlinks, and masks API keys, tokens (JWTs too), `Authorization` headers, `.env`-style secrets, private key blocks and the models' keys before showing it, before anything is cut: a key block or token that crosses an output block, a page, a live read or the cut of a long item is masked whole on both sides. `pm worker logs` and `pm squad logs` mask the same way.
- `pm stats` reports done/total, average cycle time, rework rate and run success rate, then the slowest and reworked tasks (default: the active sprint, else all).
- `pm stats --by X` looks at the closed sprints (`--last N`: the last N; `--sprint NAME`: one, open or not) and splits their tasks by `label` (a task counts under each of its labels), `priority`, `model` (of the task's first worker run, so rework is charged to the model that made the first attempt), `squad` or `template` (the template whose labels the task carries, the one with most labels winning). Per group: tasks, done, median cycle time with its range, rework rate and first-pass rate (done after one run), each with its counts. Duplicates are left out and archived tasks count, as in `pm stats`. `--json` is everything the board's Insights page shows (`pmtool/insights.py`): per sprint the cycle-time spread (`n`, `min`, `q1`, `median`, `q3`, `max`; quartiles from 4 values), done by priority, first pass, rework, run outcomes and QA bugs (tasks labelled `qa` and `bug`, with time to fix), plus run outcomes per model, where the slowest tasks' time went, flaky tests seen (triage items labelled `flaky`) and squad cost (from the `cost_usd` that `squad_exit`/`squad_stop` events record; a running session's cost counts once it stops).
- `pm stats --burnup` replays the event log for one sprint (default: the active one): at each point, the tasks in the sprint (scope, counting tasks added, moved out, deleted or carried over where they were), those ever started (moved to `in_progress`, or done), and those done (a reopened task drops out). The step is picked from the sprint's span (minutes, hours or days; at most 49 points), a closed sprint ends at its close and still counts the tasks it carried over, and with `--json` a closed sprint also gets an `ideal` line (0 at the start to the final scope at the close). No migration: it reads existing events.

### Git: review, test, merge, recover, gc

| command | does |
|---|---|
| `pm review SLUG [--no-tests] [--test-branch-only] [--against BRANCH]` | commits, files, diff stat, merge check and tests for a task's branch |
| `pm test [PATH] [--timeout SECONDS]` | run the project's `test_cmd` in a work tree of its repo; exit 0 on pass, 1 on fail |
| `pm merge SLUG [--no-tests] [--no-push] [--no-serve] [--no-triage] [--force] [--into squad/NAME] [--wait [SECONDS]]` | merge a reviewed branch into the base (or a squad branch) and mark the task done; `--wait`: wait (default 600 s) for another merge into the same branch instead of failing |
| `pm merge SLUG SLUG... \| --ready [--max-test-runs N]` | merge several reviewed branches as one batch, tested once (bisected on failure) |
| `pm merge --prepare SLUG... \| --ready [--jobs N]` | merge the base into each task branch and test it, concurrently, before a batch |
| `pm recover [--apply] [--squad NAME\|-]` | after a lost session: sort the `in_progress` tasks into review, resume or back to backlog |
| `pm gc [--apply] [--squads] [--root DIR]` | remove worker worktrees whose branches are merged or gone |

**`pm review`** runs in a scratch worktree, against the base, or against `squad/NAME` for a task in a squad once that branch exists (what `pm merge --into` will hit); `--against BRANCH` overrides the target, and the output names it. Tests run on the branch merged into the target (`--test-branch-only`: the branch alone; `--no-tests`: none). Commits, files, diff stat and the squad scope check cover only the branch's own work: base commits the target lacks, and merges the worker made of the base or target, are left out (the output says how many base commits the merge also brings into the target). For a task in a squad it also warns about files outside the squad's scope (see [Review scope](#review-scope)).

**`pm test`** runs the project's `test_cmd` with cwd = PATH (default: cwd), which must be the main checkout or a worktree of the project's repo; prints the command, directory, output tail and `PASS` / `FAIL (rc N)`, then a `warning: flaky test ...` line per `FLAKY:` line (`flaky` in `--json`; nothing is filed).

- Exit code 0 on pass, 1 on failing (or timed-out, rc -1) tests, 2 on pm errors. `--timeout` defaults to 900 seconds.
- `--json`: `{project, cwd, test_cmd, returncode, seconds, output}` (output truncated to the last 20000 characters).
- Read-only; lets headless workers test their worktree under `Bash(pm *)`.

**`pm merge`** merges a reviewed branch into the base (`--no-ff`). With a `test_cmd` (and no `--no-tests`) it builds the merge in a temporary worktree, runs the tests there, and only then fast-forwards the base in the main checkout, so the base only ever moves to a tested merge: a worker running `git merge <base>` meanwhile never picks up a merge that is about to be rejected. Failing tests leave the base, the checkout and the branch as they were.

- The tests run in a fresh checkout of the merge, as for `pm review`, so they don't see the main checkout's untracked files (`.env`, a virtualenv, `node_modules`). If a project's tests need them, `pm prefs set merge.test_in_checkout true` merges and tests in the real checkout instead and resets the base when the tests fail; while they run, the base points at the untested merge, and anyone who merges or pulls it then gets a commit that may be rolled back. This applies to single merges, `--into` and `pm squad integrate`; batches and `--prepare` always test in a temporary worktree.

- On success it deletes the branch and its worktree, marks the task done, and pushes the base if `auto_push` is on (`--no-push` skips that once), and restarts the board server if the merge changed its code (`--no-serve` skips that).
- It refuses if the checkout is dirty, not on the base, or the merge would conflict.
- It also refuses a task you're holding (owner `you`, `backlog`, `blocked`) or one already done, unless `--force`; other checks still apply. It closes the task's open worker run as `ok`.
- `--into squad/NAME` merges into a squad's integration branch instead (see [Integration branches](#integration-branches)).
- **Flaky tests.** A `test_cmd` can report a test that failed, then passed on a retry, with a line of its own: `FLAKY: <test id> :: <one-line error>` (`scripts/run_tests.py --retry-failed` prints one per test; see `pmtool/flaky.py`). After a passing run, single merges, batches, `--into` and `pm squad integrate` return them as `flaky: [{test, error}]` (with `flaky_triage`: what was filed) and print `warning: flaky test <id> ...` each, and file each in triage (source `pm`, labels `flaky` and `test`, title `Flaky test: <id>`, the error and the merge in the detail). If a new or snoozed item, or an open task, already has that title, its "Seen N times, last at <time>" line is bumped instead (in the item's detail, or in a `pm` comment on the task). `--no-triage` only shows them. A triage problem is a warning, never a failed merge.

**Batches** (`pm merge a b c`, or `pm merge --ready`) land several branches with one test run instead of one each.

- The branches are merged onto the base, in priority order then age, in a temporary worktree on a temporary `pm-train/<id>` branch, never in the main checkout; each keeps its own `--no-ff` merge commit (`Merge pm/<slug>: <title>`) and `Merged into <base> (<sha>)` note.
- A branch that conflicts is dropped (`reason: "conflict"`, `files`) and the rest continue. `test_cmd` runs once on the combined tree; if it fails, the batch is bisected by halves to find the first merge that breaks it, which is dropped (`tests_failed`, with `output_tail`); the merges before it stay and the ones after are re-merged and tested again. Test runs are bounded by `--max-test-runs` (default grows with the batch: 6 for 3 branches, 8 for 4 to 7); past it, only merges known to pass land and the rest are `untested`.
- Then the main checkout's base is fast-forwarded to the result (after checking again that it is clean, on the base and unchanged), the tasks are marked done, their branches and worktrees removed, and the base pushed once (`auto_push`). Any error leaves the main checkout as it was and removes the temporary worktree and branch.
- `--ready` picks the tasks of the active sprint (all tasks without one) in `in_progress` or `review`, owner not `you`, not in a squad, whose latest worker run finished `ok` and whose branch has commits not on the base: what `pm run finish --outcome ok` leaves behind after a review. Named tasks get the same held/done checks as a single merge (`--force` skips them); the dirty or not-on-base checks refuse the whole batch.
- `--json`: `{project, base, mode, candidates, head_before, head_after, merged: [{slug, branch, sha, run_closed, ...}], dropped: [{slug, branch, reason, files | returncode, output_tail}], tests: {runs, seconds, max_runs, exhausted, test_cmd}, push, warnings}`. Exit code 0 when something merged, 1 when nothing did, 2 on errors.

**`pm merge --prepare SLUG...`** (or `--prepare --ready`) merges the base into each task's branch in its worktree (a temporary one if none has it checked out) and runs `test_cmd` there, for several tasks at once (`--jobs N`, default the CPU count). The merge is committed (git's usual `Merge branch '<base>' into pm/<slug>`) only when it is clean and the tests pass; otherwise the branch is left as it was. Per task: `clean` (`merged_base`, `sha`), `conflict` (`files`), `tests_failed` (`output_tail`), `dirty` (a worktree with uncommitted changes is refused), `no_branch` or `error`. It never touches the main checkout; exit code 1 when no task is clean.

Every `pm merge` holds a lock file next to the DB for each branch it writes (`merge-<project>-<branch>.lock`, the `/` written `%2F`): the branch it merges into (the base, or `squad/NAME` with `--into`) and each task branch it merges. `pm squad integrate NAME` holds both `squad/NAME`'s and the base's (always in the same order, so two commands never wait on each other forever); `--prepare` holds only its task branches' (it never writes the base). So merges into different branches run at the same time (a squad lead's `--into squad/NAME` doesn't hold up merges into the base), and a second merge into the same branch fails at once instead of interleaving, or, with `--wait [SECONDS]` (default 600), waits for it, printing on stderr who holds the lock (pid, since when, command) every 30 s. A git command that finds another git's lock file (`index.lock`, `packed-refs.lock`) is retried for a few seconds.

**`pm recover`** checks which `in_progress` tasks need review (commits ahead of the base), need resuming (no commits, but uncommitted or untracked files in the worktree; listed as `dirty`, never touched by `--apply`), or go back to backlog.

- `--apply` resets the last kind: closes the open worker run as `abandoned`, sets owner `pm`, clears a branch name that no longer exists.
- Left alone: `starting` (no branch yet and a run started under 2 minutes ago), `held` (owner `you`) and `running` (a live [`pm worker`](#workers-on-other-models) process).
- `--squad` limits it to one squad's tasks (`-`: supervisor-level tasks). An unknown project gives an empty result.

**`pm gc`** looks at every worktree of the repo under the worktree root (`--root`, default `~/projects/.pm-worktrees/<project>`) and classifies it: `active` (its task is `in_progress`), `squad` (a squad's integration worktree), `dirty`, `gone` (branch deleted or prunable), `merged` or `unmerged`.

- Without `--apply` nothing changes. With `--apply` only `merged` and `gone` worktrees are removed (never forced), merged `pm/*` branches are deleted with `git branch -d`, empty directories under the root are deleted, and the project's directory itself is removed once it is empty (`removed_root` in `--json`).
- `--squads` also considers the integration worktrees of existing squads (see [Cleanup](#cleanup)).

### Board server

| command | does |
|---|---|
| `pm serve [--port N] [--host HOST] [--open]` | serve the local board and its JSON API in the foreground |
| `pm serve --ensure` | start the board detached (or reuse the running one) and print its URL |
| `pm serve --status` | say whether the `--ensure` server is running, whether it is `stale`, and whether it answers (one short check: a hung server is reported as not answering, in about a second) |
| `pm serve --stop` | stop the server started by `--ensure` |

- `--port` defaults to 8765; `0` picks a free one. `--host` accepts only loopback addresses: `127.0.0.1` (default), `localhost` or `::1`. `--open` opens the board in a browser.
- `--ensure` reuses the recorded server, else starts one, trying the next 20 ports if `--port` is taken. It restarts a server that runs older code than the checkout (one it can identify as a `pm serve` for the same DB); its output then has `restarted` and `reason`. The server is recorded in `serve.json` in the state directory (`$PM_HOME`, else the database's directory).

### Preferences

| command | does |
|---|---|
| `pm prefs get [KEY] [--global]` | the project's prefs merged over the global ones, with where each comes from (`--global`: global only) |
| `pm prefs set KEY VALUE [--global]` | set a project pref (`--global`: a global one); VALUE is JSON (`true`, `3`, `"x"`, `[1]`), other text is a string; `board.theme-name` takes only a listed theme's id or `default` |
| `pm prefs unset KEY [--global]` | delete a pref |

- Prefs are board preferences, stored in the `prefs` table (see [Storage](#storage)). A key is 1–64 characters of `a-z`, `0-9`, `.`, `_` and `-` (namespace it, e.g. `board.density`); a value is at most 16 KiB of JSON. The board reads and writes them through `GET`/`PUT /api/prefs`.

### Inbox

| command | does |
|---|---|
| `pm inbox [--unread] [--snoozed] [--tasks] [--limit N]` | the board's Inbox: "Waiting on you", "Failures and QA bugs", "Results" (a roll-up per sprint; `--tasks` lists its merges), then a summary line; marks nothing read |
| `pm inbox read KEY\|--all [--unread]` | mark an item (or every item that isn't snoozed or waiting on you) read, or unread |
| `pm inbox seen` | record that you looked (items after it are marked New on the board); nothing becomes read |
| `pm inbox snooze KEY --until TIME\|--until-change\|--clear` | hide an item until a UTC time (or `1h`, `30m`, `2d`), until its task gets a new event, or show it again |

- Items are computed from the event log of the last 30 days (`pmtool/inbox_feed.py`, the same function as `GET /api/inbox`), in three sections, newest first in each; a section with nothing in it is left out. **Waiting on you**: one item per task that needs you now (ready for your review, blocked, sent to you; key `task:<slug>`), with why and since when, gone by itself once the task no longer needs you; the assistant's questions or failure on a request you haven't answered (`request:<id>`); auto-push paused (`push`). These can't be marked read away, only snoozed. **Failures and QA bugs**, until resolved: a failed or abandoned run (until a later run went fine or the task merged), a QA bug (until it is done), a plugin refusal (until the merge or run went through), a squad lead that needs a resume (`squad:<name>`, until it is resumed), a failed push (until a push succeeds). **Results**: one roll-up per sprint of merged tasks (`sprint:<name>:merged`, whitespace as `_`; `nosprint:merged`), naming merges whose tests failed or that had warnings and the sprint's close; read again unread when a newer merge joins it ("2 new"); closed sprints beyond the last two share one "Earlier sprints" row (`sprints:earlier:merged`, never unread); QA reports, and the PM's answers to your requests. Everything else (comments from the PM or workers, tasks sent back after review, sprints started, renames, problems resolved, tasks with routine updates) is one summary line with counts for the last 7 days. What you did on the board (events with source `local-board`), your own comments and requests are not items. An item is unread until you read it, and again when a newer event joins it; read and snooze state is stored in the database (`inbox_state`), so every browser and the CLI agree; a merged task read under its old `task:<slug>` key stays read in its roll-up.
### Saved views

| command | does |
|---|---|
| `pm view list` | the project's saved views in the board's order, each with its filters (`*`: a favourite) |
| `pm view show NAME` | one saved view (by name or `#id`) and its definition |
| `pm view add NAME --definition JSON` | save a view from a script, e.g. `'{"owner": ["you"], "pri": ["P0"]}'` (keys: `views.VIEW_KEYS` in `pmtool/views.py`) |
| `pm view delete NAME` | delete a saved view (and its favourite) |

- Views are saved on the board (see [What it shows](#what-it-shows)) and stored in the `views` table; the built-in views (All tasks, Needs me, Running now, Recently done) are part of the board, not stored, and their names can't be used.

### Requests (Ask the PM)

| command | does |
|---|---|
| `pm request ack ID [TEXT]` | acknowledge a request: a short reply (default "The PM has seen this and is on it."), so it stops waiting on the PM |
| `pm request add TEXT [--no-assistant]` | file a request to the PM in your own words and start the PM assistant on it (`--no-assistant`: just store it) |
| `pm request list [--open \| --waiting \| --status S] [--limit N]` | every request, newest first, with what the assistant made of them (`--limit N`: the newest N, and `more` / a closing line says how many it left out); `--open` (or `--waiting`): every request waiting on the PM, whatever its status, oldest first, with why (`waiting_reason`, `waiting_since`) |
| `pm request show ID` | one request: its text, questions and answers, result, filed tasks, failure, cost |
| `pm request reply ID TEXT` | the PM's reply, shown on the board |
| `pm request close ID --status planned\|declined\|answered [--task SLUG ...] [--sprint NAME]` | close a request (`--task`: a task it became; `--sprint NAME` with `--status planned`: the sprint a goal request was planned into, with its tasks: the `--task` ones, else the sprint's tasks filed since the request) |
| `pm request ask ID --file F\|--data JSON` | assistant only: up to 3 multiple-choice questions for the user (`--file -` reads stdin) |
| `pm request result ID --file F\|--data JSON` | assistant only: what it understood, the tasks it filed, instructions for the PM, an answer, its assumptions, or a `goal` (`{title, outcome, outline, constraints}`) for the PM to plan as a sprint |

- The assistant (`pmtool/assistant.py`, prompt in `pmtool/templates/assistant_prompt.md`) is a headless `claude -p` session started like a squad lead (detached, stream-json log, pid, `--resume`), with Bash limited to `pm *` plus Read, Glob and Grep, the project's repository as its working directory when the board knows it, and the same `PM_DB`. It reads the request and the board, then asks the user multiple-choice questions (at most 2 rounds) or files backlog tasks labelled `from-user` and/or records an instruction for the PM. Its JSON is validated (`pm request ask`/`result` print what's wrong, so it can fix it); a run that ends without writing anything is reminded once, then marked failed.
- No cost cap by default and `--max-turns 40`; project prefs change that: `pm prefs set assistant.budget_usd 0.5`, `assistant.max_turns`, `assistant.model`, and `assistant.enabled false` to store requests without the assistant. Logs and run state are in `requests/<project>/` in the state directory (`$PM_HOME`, else the database's directory); each run's `claude` runs under `pmtool/worker_wrap.py`, which writes its exit status, signal and end time to `<id>-<session>-<n>.exit.json` there, so a failure's details always start with the exit status (`exit status 3`, `killed by signal SIGTERM`), then the last stderr lines, even when a different server process notices the end.
- **Big goals (planner mode):** there is no switch. When the assistant sees a bigger goal in the request (several pieces of work that depend on each other, more than one worker can finish in one task, e.g. "make the board work offline"), it files no tasks and records a `goal` (`title`, `outcome`, `outline`: the pieces of work it sees, possibly none, `constraints`) for the PM; a result with both tasks and a goal is refused, and so is a goal while a task the assistant filed for the request is still there, listed or not (the assistant runs with `PM_REQUEST=<project>:<id>`, and `pm task add` records `source: "request:<id>"` in the task's `task_add` event). The request then waits on the PM with the reason "goal to plan as a sprint", `pm status --json` lists it in `requests_waiting` (each entry has `goal`) and in `goals_to_plan` (every goal not planned yet, acknowledged or not; the text output has a "Goals to plan as a sprint" line). The PM plans it (the /pm skill's *Plan a goal request*): `pm sprint add NAME --goal TITLE`, `pm task add ... --sprint NAME --dep ... --label from-user`, queued after the active sprint unless you said it's urgent, then `pm request close ID --status planned --sprint NAME`, which records `plan` (`{sprint, sprint_status, new_sprint, task_slugs, tasks}` in `pm request show ID --json`). The request card in the Requests panel and the Ask box says "Handed to the PM to plan", then "Planned as sprint NAME" with its tasks and an "Open sprint NAME" button that selects it in the Sprint picker; the Inbox and the Activity feed say "Request N handed to the PM to plan as a sprint" and "Request N planned as sprint NAME: K tasks", and the Inbox row of a planned goal has its own "Open sprint" button (next to Mark read; the item's `sprint` in `GET /api/inbox`, while the sprint exists). Undo before the plan withdraws the goal; after it, Undo drops the plan's tasks still untouched in Backlog and the request waits on the PM again; when that leaves the sprint made for the plan empty (and still planned), Undo deletes it too and says so ("Deleted the empty sprint “NAME” made for the plan."), and the plan shows the sprint as deleted. Stored in the request's messages (no migration).
- Status: `working` while the assistant has it (running, or waiting on your answer), `new` when it's for the PM (an instruction, a goal to plan, a failed assistant run, or `--no-assistant`), `planned` when tasks were filed, `answered`, `declined` (also after Undo removed everything).
- Waiting on the PM (`pmtool/request_waiting.py`, no migration): whatever its status (except `working` and `declined`), a request waits on the PM until a message from the PM is newer than everything else in its thread: `pm request reply` and `ack` write one, and `close` writes "Closed as ..." when it was still waiting. A new assistant result or an Undo after that makes it wait again. `pm status --json` has `requests_waiting` (`{count, ids, requests: [{id, reason, since, body}]}`; also as `requests_waiting_on_pm`) and `from_user_unstarted` (backlog tasks labelled `from-user` no worker has run, in any sprint), the text output a line for each, and `pm orient --json` both under `project`. The board says on each request "The PM hasn't picked this up yet" or "The PM replied" (`pm_heard` in the API), and so does the request's Inbox item, adding how long it has waited once that is 15 minutes or more while the PM was at work (runs, merges, reviews).

### Models and API keys

| command | does |
|---|---|
| `pm model list [--enabled\|--disabled]` / `pm model show NAME` | the registry: provider, model id, base URL, whether a key is stored (and its last 4 characters), who uses it |
| `pm model add NAME --provider anthropic\|openai\|openai-compatible\|command --model-id ID [--base-url URL] [--api-key-env VAR] [--runner CMD] [--option K=V ...] [--preset openai\|ollama\|lmstudio] [--disabled]` | register a model; a preset fills the provider and base URL |
| `pm model update NAME [same flags] [--unset-option K ...]` | change a model; `--option` merges into its options |
| `pm model enable NAME` / `pm model disable NAME` | turn a model on or off (disabling one in use is refused) |
| `pm model remove NAME` | delete a model and its stored key (refused while a project or squad uses it) |
| `pm model set-key NAME` / `pm model clear-key NAME` | store an API key, read from stdin when piped (`pbpaste \| pm model set-key gpt`) or a hidden prompt; delete it |
| `pm model test NAME` | check it works: `GET {base_url}/models` with the key (5 s timeout), says whether the model id is listed; exits 1 on failure |

- Presets: `openai` = provider `openai`, `https://api.openai.com/v1`, `--api-key-env OPENAI_API_KEY`; `ollama` = `openai-compatible`, `http://localhost:11434/v1`; `lmstudio` = `openai-compatible`, `http://localhost:1234/v1`. A local (loopback) server is tested without a key. `opus`, `sonnet` and `haiku` run through Claude Code's Agent tool (runner `agent`) and need no key.
- **Where keys live.** On macOS, in your login Keychain: a generic password with service `claude-pm` and account = the model name (see it in Keychain Access, or `security find-generic-password -s claude-pm -a NAME`). Elsewhere, or with `PM_SECRETS=file`, or when `PM_DB` points at a non-default database, in `secrets.json` next to the database (`~/.claude/pm/secrets.json` by default), mode 0600, in plain text protected by file permissions; `pm` warns if its permissions are too open. `PM_SECRETS=keychain` forces the Keychain. The database holds only whether a key is stored and its last 4 characters.
- **Removing a key:** `pm model clear-key NAME`, or `pm model remove NAME` (removes the model too). By hand: `security delete-generic-password -s claude-pm -a NAME`, or delete the entry from `secrets.json`.
- An env var named with `--api-key-env` wins over the stored key when it is set. Keys are write-only: no command, API response, event or log shows one, only `has_key` and the last 4 characters. On macOS the key reaches `security` on its stdin (`security -i`), never on a command line.

### Plugins

Plugins are local Python packages (a `pm-plugin.json` manifest plus code) that add `pm` commands, react to events, or refuse a merge or a worker run. They are local code run as you, with no sandbox, so only you add and enable them: `pm plugin add`, `pm plugin enable` and `pm hooks add` refuse when `CLAUDECODE`, `CODEX_THREAD_ID`, `ANTIGRAVITY_AGENT` or `PM_AGENT` is set (an agent is running them; pm sets `PM_AGENT=1` for the squad leads, worker runs and request assistant it starts) or when stdin or stdout is not a terminal. `PM_PLUGIN_TRUST=1` skips only the terminal check, and only when `PM_DB` points at a database other than your real one (tests, temp databases). Settings that decide what code runs (such as the hooks-bridge's list of `hooks.json` files) are changed only with the plugin's own command; `pm prefs` refuses them. These checks stop an agent driving `pm` from granting trust by accident, not a local process set on editing your files. The design, manifest and API are in [`docs/plugins/design.md`](docs/plugins/design.md).

| command | does |
|---|---|
| `pm hooks add PATH` / `pm hooks list` / `pm hooks remove PATH` | with the built-in `hooks-bridge` plugin enabled: pin, list or drop a Claude-Code-style `hooks.json` whose commands run on events, merges and run starts |
| `pm plugin add PATH [--link] [--enable] [--replace]` | install a plugin directory as a user plugin (copied, or symlinked with `--link`) |
| `pm plugin disable NAME [--this-project]` | stop a plugin (and the plugins that require it) from mounting |
| `pm plugin doctor [--log]` | mount the enabled plugins and report load errors, missing dependencies and conflicts; exit 1 if any |
| `pm plugin enable NAME [--origin builtin\|user\|project]` | trust and enable a plugin (and what it requires), pinned to its files' digest |
| `pm plugin info NAME [--origin O]` | one plugin: manifest, enable record, settings, last error |
| `pm plugin list [--all]` | installed plugins: version, origin, enabled, status, what they provide |
| `pm plugin remove NAME` | disable and delete a user plugin |

- Plugins live in `<pm home>/plugins/<name>/` (user), `pmtool/plugins/builtin/` (shipped with pm, e.g. `hooks-bridge`) or a repo's `.pm/plugins/` (never enabled just by being there). Which ones run is kept in the reserved prefs `plugins.enabled` / `plugins.disabled`, which `pm prefs` and `PUT /api/prefs` refuse to write (403). A plugin whose files change after it was enabled stops mounting until it is enabled again.
- **Vetoes.** A plugin's `before_merge` hook can refuse `pm merge` (`pm: error: merge refused by plugin NAME: reason`, exit 2, nothing merged and no tests run) and `pm squad integrate`; in a batch the refused task is dropped with `reason: "plugin_veto"` and the rest go on. A `before_run_start` hook can refuse `pm run start` and `pm worker launch`. `--force` does not skip a veto; `pm --no-plugins` does. Each refusal is logged as a `plugin_veto` event (on the task) and shows in the Activity feed.
- **Failures never break pm.** A plugin that fails to import or mount is skipped (`pm plugin list` shows `failed` and why); a hook that raises or times out is logged in `<pm home>/plugins/plugins.log` and as a `plugin_error` event, and the command carries on. With no plugin enabled pm builds no plugin kernel, imports no plugin code and pays one pref read per command.
- Event hooks see committed events after the command's output is written (`pm`) or after the board's API response is sent (`pm serve`, which also picks up enable/disable changes within 2 seconds).

### Squad commands

| command | does |
|---|---|
| `pm squad add NAME [--goal G] [--scope GLOB ...] [--max-workers N] [--worker-model M]` | add a squad |
| `pm squad list` | list squads |
| `pm squad show NAME` | a squad, its tasks and counts |
| `pm squad update NAME` | edit a squad's fields |
| `pm squad remove NAME [--force]` | delete a squad |
| `pm squad assign SLUG NAME\|-` | put a task in a squad (`-`: supervisor-level) |
| `pm squad which PATH` | which squad owns a path |
| `pm squad launch NAME [--goal G] [--model M] [--max-turns N] [--budget USD\|--no-budget] [--trust tight\|broad] [--allow PATTERN ...] [--dry-run]` | start the squad's lead as a detached headless Claude Code session |
| `pm squad ps` | each lead's status, pid (alive, dead or unknown), budget, exit record, session totals and last result |
| `pm squad stop NAME` | stop a lead (SIGINT, then SIGTERM, then SIGKILL) |
| `pm squad logs NAME [--lines N] [--raw]` | a readable summary of a lead's stream, or the raw jsonl tail |
| `pm squad resume NAME [--message TEXT] [--budget USD\|--no-budget]` | relaunch a stopped lead with `--resume <session>` |
| `pm squad integrate NAME [--no-tests] [--no-push] [--no-serve] [--no-triage] [--wait [SECONDS]]` | review a squad's integration branch and merge it into the base (holds the squad's and the base's merge locks; `--wait` as for `pm merge`) |

The details are under [Squads](#squads) below.

## The board

The board is a local web page served by `pm serve` from the same SQLite store (`pmtool/server.py`, API routes in `pmtool/routes/`, page in `pmtool/static/`). `/pm` starts it with `pm serve --ensure` and shows its URL (by default http://127.0.0.1:8765/). It only listens on loopback and has no authentication.

### What it shows

- **Lanes** for Backlog, In progress, Review, Blocked and Done, with project, sprint and squad filters. Each lane scrolls on its own under a sticky name and count. The Done lane shows the 10 most recently updated tasks with a "Show N more" button (remembered for the session); empty lanes shrink to a narrow column on wide boards.
- **Cards** show the priority, owner and notes (clamped to 2 lines). They say "waits on X" only for unfinished dependencies (red, "(blocked)", when one is blocked) and hide a `pm/<slug>` branch. Run badges show "running · run N · 12m" for an open worker run, "rework N", and a red "last run failed", kept current from `GET /api/stats`.
- **Selecting several cards** (the idea of Linear's multi-select): `X` on a focused card picks it, `Shift+click` or `Shift+X` / `Shift+↑`/`↓` extend through the cards next to it (its lane, a row's lane, or the whole list layout), `Cmd`/`Ctrl+click` toggles one and `Cmd`/`Ctrl+A` on a card picks its lane. Picked cards get a ring and a check box. A bar at the bottom says "N selected" with Move to…, Priority…, Owner…, Sprint…, Labels… (add or remove) and Clear; `S`/`P`/`A`, `Shift+←`/`→` and dragging one picked card by its grip act on all of them (a drop in a swimlane row also sets that row's value). One Undo puts the whole batch back, skipping and naming tasks that changed since; tasks the server refuses go back and are named ("Moved 4 tasks to Review; 1 refused: …"). Moving 10 or more tasks, or tasks in progress with a worker running, asks first in the bar ("Move 12 tasks to Backlog? 3 have a worker running."): a moved card is an instruction to the PM. On a phone, "Select" in a card's Move menu starts selecting and taps then toggle cards; the bar's menus open as bottom sheets. `Esc` clears the selection; it also clears on a project, sprint, squad or view change.
- **Display options** (`Shift+V`, or the Display button at the end of the filter row): *Layout* Board or List (`Ctrl+B` / `⌘B` switches; the list is the same cards as one dense row each, grouped by lane, with drag, Move, quick edits and the sheet working as on the board); *Group rows by* priority, owner, sprint, squad or label, which splits the lanes into collapsible swimlane rows with a sticky name and count ("Show empty groups" adds rows for known values with no tasks; a task with labels is in its first label's row); *Order by* priority (the default), last updated, created, title or manual, in either direction; *Density* comfortable or compact (no notes, tighter cards); and which *card fields* show (slug, priority, owner, sprint, labels, run badges, git chip, "waits on", updated time). Dropping a card in another row's lane also sets that row's priority, owner or sprint, or swaps the row's label; the squad can't be changed from the board, so across squad rows only the status changes and the board says so. Arrow keys follow the rows (up and down through the same lane of every row) and the list. The options are kept per project in the `board.display` pref (`GET`/`PUT /api/prefs`; under All projects, the global one, which projects without their own also use), cached in the browser so the first paint already uses them; "Reset to default" clears them. The command menu has entries for the common switches.
- **Manual order** (*Order by* Manual in the display options): drag a card by its grip up or down in its lane, or to a place in another lane (a line shows where it goes; a bulk selection moves together and keeps its order); `Alt+↑`/`Alt+↓` moves the focused card one place and `Alt+Shift+↑`/`Alt+Shift+↓` to the top or bottom of its lane, saying where it went ("Moved X to position 3 of 7 in Backlog"); the Move menu has "Move to top" and "Move to bottom" (the way on a phone). Every move can be undone. In swimlane rows the order applies within each row's lane; dropping in another row works as before. With another order on, dragging inside a lane does nothing and the board says "Switch to Manual order to arrange cards" once. The order is `tasks.rank` (`pmtool/ranking.py`): one sequence per project across lanes, so a card keeps its relative place when its status changes; a new task goes to the bottom of its priority group. `pm next` uses it to break ties within a priority, and `pm task list` and `pm status` follow it within each status when the project's board order is Manual. `POST /api/tasks/<project>/<slug>/rank` (`{before|after: SLUG, top|bottom: true, status?, group?}`) is the board's move.
- **Archived tasks** (done longer ago than the project's `archive_after_days`, see [Project settings](#project-settings)) are left out of the Done lane, which ends with one line saying what it leaves out: "12 archived · Show", and with closed sprints hidden too "12 archived · 30 in closed sprints hidden", each with its own Show (a task in both is counted once, under closed sprints). "Show" lasts for the browser tab's session ("Hide" undoes it). A search gets an "Include archived (N)" checkbox while the box has text and archived tasks are in scope; picking a closed sprint shows all its tasks, archived ones too. The command menu, links and pickers still find archived tasks, and the detail sheet shows an "Archived" badge. Counts in the sprint strip, squads and stats include them.
- **Closed sprints are hidden** by default: the Sprint picker lists only the active and planned sprints, and "All sprints" leaves out closed sprints' tasks (lanes, counts, the needs-you strip, search). The sprint strip says "N closed sprints hidden" with a Show button, and a "Show closed" checkbox next to the picker (remembered in the browser; only there when the project has closed sprints) brings them back, with their retros (saved for every browser, as the `board.show-closed` pref). If only closed sprints' tasks are left, the board says so instead of showing empty lanes. Under All projects (no Sprint picker) closed sprints' tasks are hidden the same way, with the checkbox on its own (the board loads every project's sprints in one `GET /api/sprints`). A closed sprint picked by a saved view or a link stays picked with the checkbox off (until you pick another). "Show closed" is a display choice, not a filter: the phone's Filters count leaves it out, and the Done lane's note ("N in closed sprints hidden · Show") says what it hides. The Activity feed, the detail sheet's Sprint select and the Squads page are not affected; /squads, /inbox, /triage and /settings don't show the Sprint picker or the checkbox.
- **Searchable Sprint fields:** the header Sprint filter, the detail sheet's Sprint field and the New task form's list their sprints under Active, Planned and Closed headings, each with its status. Type part of a sprint's name to narrow the list (the first match is highlighted; "No sprint matches" when none does), `↑`/`↓`, `Home` and `End` move, `Enter` picks, and `Esc` closes the list and keeps the previous choice (a second `Esc` closes the sheet or dialog). "All sprints" and "No sprint" always stay listed (`pmtool/static/combobox.js`, `pmtool/static/sprint-picker.js`).
- **The sprint strip** above the lanes: the sprint's name, status, start or close date and goal, a stacked progress bar (done, review, in progress, blocked, with "11/15 done"), average cycle time, success and rework, and a closed sprint's retro.
- **Milestones:** when the selected sprint is in a milestone, the strip shows it as one line above the goal: "Milestone Launch · 2 of 4 sprints closed · 31 of 58 tasks done", a slim bar with the percentage as text, and the target date with how far off it is ("Target Dec 15, in 18 days"; past it, a badge "Overdue: target was Nov 20, 7 days ago"). The name opens Settings > Milestones. The Sprint pickers (the header's, the task sheet's and New task's) group the sprints by milestone, as `pm sprint list` does: a heading per milestone in its order (a closed one says "(closed)"), then "No milestone", each sprint with its status (Active, Planned, Closed); with no sprint in a milestone they are grouped by status. Typing a milestone's name finds its sprints.
- **Sprint updates:** under the goal, the sprint's latest update as one line: a health badge (On track with a circle, At risk with a triangle, Off track with a square), the text's first line, who posted it and when (on a phone's folded strip, only the badge). Clicking it opens the history (newest first, full text as plain text with its line breaks) and a form to post one as you (pick the health, write it, Post update or `Ctrl+Enter`); your own updates have Delete (it asks inline). The command menu has "Post a sprint update…".
- **The burn-up graph** at the bottom of the sprint strip: scope (solid line), started (dashed) and completed (filled) over the sprint, plus a dotted ideal pace for a closed sprint, with a one-line summary ("5 of 8 done, 6 started; scope went from 6 to 8") that is also its text alternative and a table for screen readers. "Burn-up" folds it to the summary (saved for every browser, as the `board.burnup-open` pref). It shows for a started or closed sprint, from `GET /api/x/burnup` (the built-in `burnup` plugin), refetched only when task or sprint events arrive for an open sprint.
- **The "Needs you" strip** (see below): its first 5 rows (3 on phones), then "Show all N" / "Show fewer".
- **The detail sheet** (click a card): fields, notes, "Depends on" and "Blocks" (each a button that opens that task), a Sprint select, a Runs table (#, model, started, duration, outcome, verdict and note), a Transcript section (the latest run's last 3 items, "Open full view" and a button per earlier run), and the **Activity** thread: the task's events as sentences (status changes, edits, runs, merges) and its comments, oldest first, with "Show older events" at the top. A review verdict shows as the PM's entry. Comments carry a You, PM or Worker badge and are plain text (line breaks kept; web links and task slugs become links). The box under the thread posts yours (`Ctrl+Enter`, `⌘+Enter` on a Mac) and keeps what you type as a draft per task for the browser session; your own comments have Edit and Delete (it asks inline). A new comment from the PM or a worker is announced while the sheet is open, and cards with comments show a small count.
- **Transcripts:** a card whose run has a transcript gets a Transcript button next to its run chips, on a row of its own when the card has no chips (or press `T` on the card, or "View transcript" in the command menu). The viewer is a full-height panel: the task, run, model, "Live · 12m" or "Finished", and counts; agent text as prose, tool calls as one-line rows (`Bash · scripts/check.sh`) that expand to their input and output, errors labelled, plain log output as monospaced "Output" blocks (a long one shows its first 8 lines until "Show all"), and how the process ended as the last row. While the run is open it follows the file as it grows (every 2 s, slower when idle) and stays at the end unless you scroll up ("Jump to latest"). Search, Tools only (leaves output out), Errors only (includes a failed exit), Copy per item; `J`/`K` or arrows move between items, `Enter` expands, `Esc` closes. Only the last 200 matching items are in the page at once ("Show earlier"). A done task shows its saved copy, or says the file is gone.
- **The Activity feed:** the last 50 events of the selected project as sentences with task titles ("Merged *X* into main (fe0a4bb)", "You edited *X* on the board: priority → P0"). It is a right rail at 1280 px and wider, and a header drawer below that; rows open the task's sheet.
- **Insights** (`/insights`; `G` then `N`; "Go to Insights" in the command menu; "Compare sprints in Insights" under the sprint strip's stats; an Insights link after Board and Squads where the header has room, 1600 px and up or 1700 on touch screens): is the work getting faster, where rework comes from, what models and squads cost, over the last 3, the last 6 or all closed sprints of the project (closed ones whatever "Show closed" says; under All projects it asks for a project). Four numbers on top (done, median cycle time, first-pass rate, runs ok), then panels, each with a sentence stating what it shows ("Median cycle time rose: 9m in Sprint 2, 32m in Sprint 11"), its n and a "Show table" data table: cycle time per sprint (box: middle half, line: median, whiskers: range; dots for the tasks when there are fewer than 4), tasks done per sprint by priority, first-pass rate per sprint, runs by model (ok, failed, abandoned), where the slowest tasks' time went, a breakdown by label, priority, template, model or squad, QA bugs and flaky tests, and squad cost. Fewer than 3 values are shown as numbers, not drawn; series differ by pattern as well as colour; `Tab` reaches a chart and the arrow keys move between its marks, each showing its values. It loads once and again when a sprint closes. The numbers are `pm stats --by X --json` (see [Runs and stats](#runs-and-stats)).
- **The knowledge base** (`/kb`, from the built-in plugin `kb`; `G` then `K`; "Go to Knowledge base" in the command menu; a "Knowledge" link after the views where the header has room, a row of the Filters disclosure on a phone, kept in Simple view): the project's [knowledge base](#knowledge-base) as a wiki you can read. The list has a search box (every word must match, in titles, diagnoses, pages and attempts), Kind (All, Problems, Pages), Tag, Spikes (the spike results, once there is one), Removed and New entry, and one row per entry with the first line of its diagnosis, its attempts by outcome ("4 attempts: 1 worked, 2 failed, 1 awaiting an outcome"), tags and age, 50 at a time ("Show 50 more"). An entry shows its kind, slug, tags, linked tasks and who added it, the diagnosis or summary, the page or notes, then every attempt, oldest first: the change, why, what was predicted next to what was observed (side by side from 1024 px), the status as a word and a colour (Worked, Failed, Mixed, Unknown, Awaiting outcome), the files and who made it where (author and host, the task as a button that opens its sheet, the run with a Transcript button when one is recorded, the model, the commit and the date); an outcome says "Self-reported", "Recorded by the PM" or "Recorded by you", and a correction shows under the first outcome, which stays. Edit, Add attempt, Record outcome or Correct outcome (never an edit of an attempt) and Remove (with Undo in the toast; the Removed filter lists removed entries with Restore) write through `/api/x/kb/...` as you. Agent text is shown as text: paragraphs, lists, code blocks, `code`, http(s) links and task slugs, never HTML. A spike's page (tag `spike`) heads its summary "Decision" and its page "Full write-up". The task sheet's Knowledge section lists the task's entries (each opens the entry) with Unlink, and links another; for a spike task it starts with "Spike result": its page (a link) and decision line, or, before there is one, "When this spike is merged or moved to Done, its write-up (PATH) becomes a knowledge base page, shown here." (for a done spike: "No knowledge base page for this spike yet. Add it from a terminal: `pm kb spike SLUG`"). The Activity feed shows added entries, attempts and outcomes as links to the entry; edits, links, removals and restores are quiet. When the plugin is off for the project the page, its link, its key, the section and the routes are gone.
- **The Inbox** (`/inbox`; the Inbox button in the header, whose count, also in the tab title as "(2) ServicePM", is only what waits on you, so it is usually empty; `G` then `I`; "Go to Inbox" in the command menu; in the Filters disclosure on a phone): only what matters, in "Waiting on you", "Failures and QA bugs" and "Results", then one line "N other updates" (see [`pm inbox`](#inbox) for what goes where). With nothing waiting it says "Nothing is waiting on you." first. Each row has an unread dot, its newest event as the Activity feed says it, and Mark read / Snooze (only Snooze on what waits on you). A sprint's roll-up ("Sprint 9: 52 tasks merged, 3 with warnings") and the "other updates" line open in place (Enter or Space; the arrow keys then move into the merged tasks, each opening its task); the other-updates line shows the counts and a link to the Activity feed. `Enter` opens the task's sheet (or the request) and marks it read; opening the Inbox marks nothing read; Mark all read (`Shift`+`E`) leaves what waits on you. Snooze hides an item for 1 hour, until tomorrow morning or until it changes ("Show snoozed" lists them).
- **Search and quick filters:** a search box (title, slug, notes, detail) and P0/P1/P2 and pm/worker/you chips narrow the lanes and the needs-you strip and compose with the other filters. The view shows "Showing X of Y" with a Clear button, and the filters live in the URL (`?q=&pri=P0,P1&owner=you`) so a filtered view survives a reload and back/forward.
- **Saved views and favourites** (the idea of Linear's custom views): the Views menu at the start of the filter row (`V`) names the current view and switches between the built-in views (All tasks; Needs me: needs-you tasks only; Running now: in progress with an open run; Recently done: done, newest update first) and your saved ones. "Save current view…" saves the search and chips, the Label select, the display options, the sprint pick, "Show closed" and the needs-you toggle under a name (in the database, so every browser and `pm view` see it). When what is on screen differs from the view, the button says "modified" and offers "Update view" (saved views) and "Save as new"; picking the view again goes back to it. "Manage views" renames, reorders (`Alt+↑`/`↓`) and deletes saved views (it asks inline). The command menu has "View: <name>" for each view and "Save current view". The URL names the view (`?view=<name>`) and, once changed, carries the rest too (the filter params plus `d=` for display, sprint and toggles), so it can be bookmarked; a view's display options are shown without replacing your stored ones (`board.display`) unless you save. A star on the detail sheet, in the card menu (`F` on a focused card) and next to each saved view in the menu pins it to the **Favourites** row under the filter row: starred tasks with their status (a click opens the sheet) and starred views (a click applies them); `Alt+←`/`→` or dragging reorders them, and the row is hidden while empty.
- **Git links:** cards show "3 commits" while a task's branch has work not on the base, and "merged abc1234" once it's merged (from the `merge` event or the "Merged into main (abc1234)" note). The detail sheet's Code section shows the branch, how far it is ahead of and behind the base, the diff stat, the commits, the merge commit and a `git diff` command with a Copy button. The board finds the repository from the directory `pm serve` runs in (or `pm --repo PATH serve`), else from paths in the project's events; when it can't, the section says so in one line. Git is only read, with a 5 s timeout, and results are cached until the next event (at most 10 s).
- **Sub-tasks and links:** a parent card shows "3 of 5 done" with a small bar, a sub-task card "Part of <parent>" (click opens the parent), a duplicate "Duplicate of <task>". Under "Depends on" and "Blocks", the detail sheet lists the Parent, Sub-tasks (with "Add existing task" and "New sub-task", which opens the New task form for a child), Duplicate of / Duplicates ("Mark as duplicate" moves the task to Done; when its branch has unmerged commits or a run is unfinished it asks first, with "Mark anyway") and Related, each entry with Remove. Adding opens a task picker: type part of a title or slug, `↑`/`↓` and `Enter` pick, `Esc` closes it.
- **Labels:** cards show up to 3 label chips in the meta row, then "+N". The detail sheet's Labels section adds a label (with suggestions from the board's other labels) and removes one with its × button. A Label select next to the filters (shown once any task has a label) keeps tasks with that label, as `?label=NAME` in the URL. A chip's colour comes from its name and is only decoration: the name is the text.
- **Simple view.** Click Simple view at the end of the filter row (on a tablet or phone, under Filters), press `M`, or pick Toggle Simple view in the command menu or Settings > Board. Cards then show only the title, priority, sprint and labels, and the Activity rail, the needs-you strip, the burn-up and the extra header and filter controls are hidden (an Ask the PM button with the requests count takes Requests' place in the header row; on a phone the floating one stays); your Display options and saved views stay as they were. It is remembered per project in every browser; click it again to get the full board back.

<!-- New board features: add a bullet to the list above (and one line under "The board" in README.md's Features). -->

The board lets you change a task's status (drag a card by its grip, the dotted handle next to Move, or use the Move button; card text stays selectable), priority, owner, sprint and notes; those edits are written to the DB directly, so there is nothing to sync.

**Ask the PM:** press `C` (on a phone, the "Ask the PM" button at the bottom right) and write a request in your own words: a change, a question, or "stop work on X". `Ctrl+Enter` (`⌘+Enter`) sends it; the PM assistant (see [Requests](#requests-ask-the-pm)) reads the board and either files it or asks you up to 3 multiple-choice questions first (radio buttons or checkboxes, the recommended answer first, "Other" with a text box on each; `1`–`5` pick, `Enter` continues; at most 2 rounds). The box shows its live status, then the result: what it understood, the tasks it filed (each opens its card), what it passed to the PM, its assumptions and what happens next, with Undo (drops filed tasks still untouched in Backlog and says which it couldn't) and "Ask something else". If the assistant can't run or fails, the box says why, the request stays stored for the PM as written, and Retry starts it again. Closing the box doesn't stop it; the header's **Requests** button (with a count of requests waiting on you, failed, or finished while closed) lists every request with its live status and reopens any of them.

**New tasks yourself:** use the `+` in the Backlog lane's heading, or "Write the task myself" in the Ask box (it carries what you typed into the detail). The form asks for a title, a slug (made from the title, editable; the worker's branch is `pm/<slug>`), the detail, priority, owner and sprint (the sprint the board shows, else the active one), plus the project on "All projects". A Template select at the top fills the detail with a [template](#task-templates)'s skeleton, sets its priority and owner, and selects the first `[[blank]]` so typing replaces it (if you already typed a detail, it asks first, and "Use template" puts your text in the template's first section); the template's title prefix and labels are added when the task is created. The triage Accept form has the same select. `Ctrl+Enter` (`⌘+Enter` on a Mac) creates it; `Esc` closes, asking first if you typed something. The task lands in Backlog, its card gets focus, and the PM picks it up on its next re-read of the board. Write the detail as a brief: what to change, and a done definition someone can check.

### Needs you and escalations

The "Needs you" strip and toggle list the tasks waiting on you: in review, owned by `you`, or blocked with an owner other than `pm`. Badges say why ("Blocked", "Review", "Assigned to you"), in `pm status` order. One rule (`db.needs_you`) drives the board, `pm status` (`needs_you`), `pm status --all` and `pm status --squads`. A blocked task owned by `pm` is an escalation instead (waiting on the PM, or a squad lead's supervisor): it stays in the Blocked lane with an "Escalation" badge and is listed under `escalations` in `pm status --json` and `--all`.

### Keyboard shortcuts

`?` opens the full list on the board.

- **Anywhere:** `/` searches tasks (focuses the search box); `Esc` clears the search box or closes a dialog or menu; `?` shows the shortcuts; `C` opens Ask the PM (in it, `Ctrl+Enter` or `⌘+Enter` sends; `1`–`5` picks an answer to the question you're on and `Enter` sends your answers; its "Write the task myself" opens the New task form, where `Ctrl+Enter` creates the task); `G` then a letter goes to a page (a hint lists the letters for a second; `Esc` or waiting cancels), such as `G` then `S` to open [Settings](#settings); `Shift+V` opens the display options and `Ctrl+B` (`⌘B`) switches between the board and the list; `M` turns Simple view on or off (cards show only the title, priority, sprint and labels).
- **On a card:** `↑`/`↓` previous or next card in the lane; `←`/`→` card in the lane to the left or right; `Shift+←`/`Shift+→` move the card to that lane; `Enter` or `Space` opens the card; `Tab` goes to the card's Move button, then out of the lanes; `U` opens the task it is part of (its parent); `Alt+↑`/`↓` move the card one place up or down and `Alt+Shift+↑`/`↓` move the card to the top or bottom of its lane (Manual order). Only one card's title and Move button are in the Tab order.
- **Peek** (the idea of Linear's): hold `Space` on a focused card, a needs-you row, or with the mouse resting on a card, to see a read-only preview beside it (title, slug, status, priority, owner, sprint, labels, the detail's first 12 lines, notes, parent and sub-tasks, dependencies with their statuses, the latest run and the last comment). The arrow keys move it to the next card, `Enter` opens the card, letting go or `Esc` closes it; a quick tap of `Space` still opens the card. If holding a key is hard, press `I` to pin it instead (or choose **Peek** in the card's menu): it stays while the arrow keys move between cards, each new card is read out again, and `I` again, `Esc`, a click or leaving the cards closes it; while one is pinned, the board's auto-reload waits and shows its Reload note. A running run's time keeps moving while it shows. It never takes focus and is not offered on touch screens or phones.
- **Move menu** (each card's Move button): `Enter`, `Space` or `↓` opens it; `↑`/`↓`, `Home`/`End` (or a lane's first letter) choose a lane; `Enter` or `Space` moves the card; `Esc` closes it. A status message confirms each move or its rollback.
- **Needs you list:** a single Tab stop; `↑`/`↓` and `Home`/`End` move between rows, `Enter` or `Space` opens the task, and `Esc` from the sheet returns to the row.
- **Command menu:** `Ctrl+K` or `Cmd+K` (anywhere, even in a text box), or the header's Command menu button (shown at 1280 px and wider and on touch screens; in the Filters disclosure on a phone), opens one search box over the board's tasks (slug, title) and commands: move the selected task (the card, needs-you row or open sheet that had focus) to a lane, set its priority or owner, switch sprint or project, go to Board or Squads, show or hide Activity, change the theme, show the shortcuts. `↑`/`↓` choose a row, `Enter` runs it, `Esc` closes the menu and goes back where you were. Recently used rows come first (the `board.cmdk-recent` pref, the same in every browser). Edits go through the same writes as the sheet. Code adds commands with `registerCommand()` in `static/cmdk.js`.
- **Theme gallery** (Settings > Board): `←`/`→`/`↑`/`↓` and `Home`/`End` move between the themes, and the one you rest on is tried on the whole page; `Enter` or `Space` uses it (saved); `Esc` stops trying it.
- **Knowledge base:** `G` then `K` opens it (while it is on for the project); there `Tab` goes through the search box, Kind, Tag, Spikes, Removed, New entry and the entries, `Enter` opens one and its "All entries" link goes back to the list.
- **Insights:** `G` then `N` opens it; `Tab` reaches a chart's marks, `←`/`→` (or `↑`/`↓`, `Home`/`End`) move between them.
- **Inbox:** `G` then `I` opens it; there `J`/`K` or `↓`/`↑` go to the next or previous item, `Enter` or `Space` opens the item's task and marks it read (or opens or closes a sprint's merged tasks), `E` marks read or unread, `Shift+E` marks all read and `H` snoozes (1 hour, tomorrow morning, until it changes).
- **Transcript:** `T` on a card views the agent transcript of the card's latest run; in the viewer `J`/`K` or `↓`/`↑` go to the next or previous item, `Home`/`End` go to the first or last, `Enter` expands a tool call, `/` searches the transcript and `Esc` closes.
- **Quick edits** (the focused card, or the card under the mouse): `S` changes the status, `P` the priority and `A` the owner, each in a small list where `1`–`5` (or `↑`/`↓` and `Enter`) picks a value. `Shift+F10`, the `Menu` key or a right-click on a card opens a card menu: Open, Change status, Change priority, Change owner and Copy slug. A right-click on selected text or a long-press on a touch screen keeps the browser's own menu; on touch, the same edits are in the detail sheet and the Move menu.
- **Selecting cards:** `X` picks or unpicks the focused card, `Shift+X` or `Shift+↑`/`↓` extend, `Ctrl+A` (`⌘A`) picks the card's lane, `Esc` clears; with cards picked, `S`/`P`/`A` and `Shift+←`/`→` act on all of them and `Ctrl+Z` (`⌘Z`) undoes the whole batch.
- **Triage page** (`/triage`; `G` then `T` anywhere opens it): `J`/`K` (or `↓`/`↑` in the list) go to the next or previous item, `1` accept, `2` decline, `3` marks it as a duplicate of a task, `H` snooze, `Enter` confirms a form and `Esc` closes it.
- **Task comments** (in the detail sheet): `Ctrl+Enter` (`⌘+Enter` on a Mac) posts the comment, or saves the one you're editing; `Esc` cancels an edit or a delete (the draft you're typing is kept for that task).
- **Undo:** after a move or edit made on the board (drag, Move menu, `Shift+←`/`→`, quick edits), a message at the bottom says what changed, with an Undo button; `Ctrl+Z` (`⌘Z` on a Mac) undoes the last change made on the board, but not while you're typing in a field or a dialog is open. Undo writes the previous value back the same way. If the task changed again since (a worker, the PM or another tab), it says so and leaves the task alone.

- **Views and favourites:** `V` opens the Views menu (`↑`/`↓` move between views, `Enter` applies one, `Esc` closes); `F` on a focused card adds the task to favourites or removes it (a star); in the Favourites row, `←`/`→` move between items and `Alt+←`/`Alt+→` move the focused one.

A "Skip to In progress" link comes first in the Tab order.

### Phone layout

At most 640 px wide: a one-row header with a Filters disclosure (project, squad, sprint, search and chips; a count when any is set, on the board only; "Show closed" isn't counted), a sticky lane bar with every lane's name and count (tap to jump; follows swipes), full-width snapping lanes that open on In progress (or the first non-empty lane through Done), a one-line sprint strip that expands on tap, and a needs-you strip capped at 3 rows. On phones and touch screens, close buttons, Dismiss and chips are 44 px and the Move button 40 px. Wider screens are unchanged.

### Themes and browser requirements

The **mode** is light or dark: the System / Light / Dark buttons at the right of the header (labelled "Mode"; in the Filters disclosure on a phone) and in Settings > Board set `data-theme` on `<html>`; the choice is per device (kept in `localStorage` and applied before the first paint by `static/theme.js`), and your latest pick is also saved as the `board.theme` pref, which a browser where you never picked one follows. Every colour token is one CSS `light-dark()` pair in `:root`, and `scripts/contrast_check.py` checks both themes.

On top of that mode, a **theme** restyles the board: colours in a light and a dark version, and optionally fonts, corner radii, type scale and shadows. Each theme is one file, `pmtool/static/themes/<id>.css`, found automatically (the page links every theme file; `GET /api/themes` lists them); the chosen one is `data-theme-name="<id>"` on `<html>` (none for the default theme), per device with the shared default in the `board.theme-name` pref, applied before the first paint like the mode. Pick one in the **theme gallery** (Settings > Board): one card per theme, a miniature board drawn in that theme's own colours (for the mode in effect), fonts and corners, with its name, credit and description, the theme in use marked "In use". The cards are a radio group: arrow keys and `Home`/`End` move, `Enter` or `Space` (or a click) picks, which applies the theme at once and saves it. Resting on a card (the mouse for a moment, or keyboard focus) tries that theme on the whole page ("Trying <name>"), without saving it; moving off the gallery, `Esc`, leaving the page or switching tabs puts the theme in use back. The mode buttons sit at the top of the gallery. In the command menu, "Theme: next" and "Theme: previous" (the hint names the theme) and "Theme: show all themes" (the gallery) are always there, and once you type, "Theme: <name>" for each theme; the mode rows are "Mode: System", "Mode: Light" and "Mode: Dark". From the CLI: `pm prefs set --global board.theme-name <id>` (`default` for the default; an id that is not a listed theme is refused with the list). `harbor` is the sample theme. How to write and check one (`scripts/theme_check.py <id>`): [docs/design/themes.md](docs/design/themes.md). The logo (the favicon, the `static/logo.svg` lockup and the README's `logo-light.svg` / `logo-dark.svg`) can't read the page's tokens, so `scripts/logo.py --write` regenerates it from them after a colour change; the header's mark uses the tokens directly. The page has no build step: it is plain ES modules, a `<dialog>` for the shortcuts and `light-dark()` colours, so it needs a browser that supports those.

### Theme credits

Ten themes are built from well-known palettes, used by name with credit ("based on the Nord palette by ..."); each file's manifest has the same credit. The colour values were read from the sources below on 2026-11-27 (repository commit given). Where a colour failed the contrast check, only its lightness was moved (hue kept); each file's comment lists those changes.

| Theme | Palette by | Licence | Source | Light / dark |
|---|---|---|---|---|
| Catppuccin | the Catppuccin org | MIT | [catppuccin/palette](https://github.com/catppuccin/palette) `palette.json` @ 07d02aa | official Latte / Mocha |
| Dracula | Zeno Rocha and contributors | MIT | [draculatheme.com/spec](https://draculatheme.com/spec), [dracula/dracula-theme](https://github.com/dracula/dracula-theme) @ 8d33e54 | official Alucard Classic / Dracula Classic |
| Everforest | sainnhe | MIT | [sainnhe/everforest](https://github.com/sainnhe/everforest) `autoload/everforest.vim` @ 85a86eb | official light / dark, medium |
| Gruvbox | Pavel Pertsev (morhetz) | MIT | [morhetz/gruvbox](https://github.com/morhetz/gruvbox) `colors/gruvbox.vim` @ ef8864b | official light / dark |
| Monokai | Wimer Hazenberg (2006) | none stated (colour values only) | the original `Monokai.tmTheme`, [archived copy](https://web.archive.org/web/20071214014707/http://www.monokai.nl:80/blog/wp-content/asdev/Monokai.tmTheme), [gist](https://gist.github.com/ntwb/7316a3b610ede7e4fd51871fb00bf3f3); not Monokai Pro | designed / original |
| Nord | Sven Greb (Arctic Ice Studio) | MIT | [nordtheme/nord](https://github.com/nordtheme/nord) `src/nord.css` @ 1cef716 | designed from Snow Storm / official |
| One Dark | GitHub (Atom) | MIT | [atom/atom](https://github.com/atom/atom) `packages/one-{dark,light}-syntax/styles/colors.less` @ 1c3bd35 | official One Light / One Dark |
| Rosé Pine | the Rosé Pine org (mvllow) | MIT | [rose-pine/palette](https://github.com/rose-pine/palette) `palette.json` @ 92af52b | official Dawn / main |
| Solarized | Ethan Schoonover | MIT | [altercation/solarized](https://github.com/altercation/solarized) README @ 62f656a | official light / dark |
| Tokyo Night | enkia (original, MIT); folke's port | Apache-2.0 | [folke/tokyonight.nvim](https://github.com/folke/tokyonight.nvim) `lua/tokyonight/colors`, `extras/lua/tokyonight_day.lua` @ cdc07ac | official Day / Night |

### Live updates and a stale server

The page polls `/api/events` every 2 seconds while the tab is visible (it pauses while hidden) and re-renders when something changed; the header shows live, paused or reconnecting. Settings noise (preference writes such as the display options, inbox read state, favourites order) is logged but never shows in the Activity feed and refetches nothing; request events refresh only the Requests panel.

`/api/info` reports a `build` fingerprint of the code the server started with (`/api/build` adds the code on disk and `stale`). `pm serve --ensure` stops and replaces a server whose build differs from the checkout (one it can identify as a `pm serve` for the same DB), and so do `pm merge` and `pm squad integrate` after a merge into the base (`board: {restarted, url, reason}` in their output; `--no-serve` skips it). The page then reloads itself once nothing would be lost (no dialog, menu or typed text, and you idle for a few seconds), keeping the URL, scroll, sprint and focused card; until then it shows "A new version of the board is ready" with a Reload button. "The board server is out of date" shows only when the server stays older than the files with nothing to restart it; then run `pm serve --ensure`.

### Settings

`/settings` (the gear in the header, "Go to Settings" in the command menu, or `G` then `S`) has six sections, each also at `/settings/<section>`:

- **Project:** every `pm project set` field for the project picked in the header (goal, base branch, test command, [QA at sprint end](#qa-at-sprint-end), conventions, merge without asking, push after each merge, pull requests, workers at once, worker model, and how many days done tasks stay before they are archived), under a read-only line with the project id and the `pm project rename` command that changes it. Each field saves on its own when it changes or loses focus, says "Saved" or shows the error under it; Esc puts a text field back. Changes are logged as `project` events with source `local-board`, and the PM treats them as instructions. The QA switch runs the code of `pm project set --qa/--no-qa` (turning it on creates the QA squad or adopts an existing one, and says so); the squad's name and scope are shown read-only and change with `--qa-squad`/`--qa-scope`.
- **Milestones:** the project's milestones, open first, each with its progress, target, goal and sprints; add one (name, optional target date and goal), edit its name, target or goal, close it (with sprints still open it says which and asks first) or reopen it. Put a sprint in an open milestone with its Add a sprint picker (a sprint in another milestone moves) and take one out with Remove, as `pm sprint set NAME --milestone M` does; `pm sprint add NAME --milestone M` works too. Move up and Move down change a milestone's place among those of its status (open ones stay first), as `pm milestone move NAME` does.
- **Board:** the theme gallery with the mode (System / Light / Dark) at its top (see [Themes](#themes-and-browser-requirements)), card density (Comfortable or Compact; the project's display options, as the Display popover saves them), "Show closed sprints", "Show the Activity rail on wide screens" (off: from 1280 px the feed opens from the Activity button, as on smaller screens, and the lanes get the width) and, while the burnup plugin is on, "Show the burn-up graph" (its fold in the sprint strip). Each is the same choice as its control on the board, and all but the theme are saved in the database, so every browser shows the same ("Saved for every browser"; the theme and the mode say "Kept on this device").
- **Board preferences** are saved with `GET`/`PUT /api/prefs` by `static/prefs.js`, so they follow you from one browser to another: `board.show-closed`, `board.activity-rail`, `board.burnup-open`, `board.cmdk-recent`, `board.last-project` (the project the board opens on), `board.hint.manual-order` (the Manual order hint was shown), `board.insights` (the Insights page's range and Breakdown grouping) `board.theme` (the default mode of a new browser) and `board.theme-name` (the default theme of a new browser) are global; `board.display` and `board.collapsed` (the collapsed swimlane rows) are per project, the global one under All projects. A change in one browser shows in another within a poll (the `pref_set` events), and in another tab at once. A local copy is used only for the first paint and when the server can't be reached; a write the server doesn't take stays for the page and the board says so once. Choices stored in the browser by older versions are moved into prefs once, on the first load. Per-tab state (unsent drafts, "Show N more", "Show archived", the Needs you list unfolded, and what the auto-reload restores) stays in `sessionStorage`.
- **Models:** the [model registry](#models-and-api-keys): each model's provider, model id, whether it is on, its key state ("Key saved, ends in abcd", "No key", "Uses $VAR") and the last Test result; add or edit one (provider picker, OpenAI / Ollama / LM Studio presets, Fetch models, an environment variable instead of a key), Test it, turn it on or off, remove it, or "Use for workers". The API key field is write-only: the key is sent once to `PUT /api/models/<name>/key`, the field is cleared, and only its last 4 characters are shown after that. The page says where it is stored (the macOS Keychain, or a private file next to the database).
- **Server:** the address, database, build and process of the running `pm serve`, and where keys are stored.
- **Plugins:** the installed [plugins](#plugins) with their status; turn one on or off (installing stays `pm plugin add`), and the settings sections plugins add.

### Triage page

`/triage` (the tray button in the header, with the count of new items; "Go to Triage" in the command menu; or `G` then `T`) lists the new triage items oldest first, each with who reported it, its suggested priority, its age and the task it was found during (click it to open that task). The pane next to the list shows the selected item: its detail, labels and status, and Accept, Decline, Duplicate and Snooze. Accept opens a small form prefilled from the item (title, priority, sprint: none by default, labels, parent, slug, detail; `Enter` creates the task), Decline asks for the reason, Duplicate opens the task picker, and Snooze offers 1 hour, tomorrow 9:00, the next sprint's start (when there is a planned sprint) or a date. Filter buttons show the Snoozed, Accepted, Declined and Duplicates history, where an item can be reopened (or woken). Keys on the page: `J`/`K` move, `1` accept, `2` decline, `3` duplicate, `H` snooze, `Esc` closes a form. With "All projects" picked it lists every project's items. Decisions made here are recorded as yours.

### Squad pages

For a project split into squads, `/squads` shows one card per squad (plus the supervisor-level "No squad" bucket) with its goal, status, progress (done/total), how many tasks need you, its escalations (a count next to needs-you and a list that opens each task) and what's in progress. `/squad/<name>` is the same lanes as the main board filtered to that squad, and the board's Squad filter switches between them. Both update live and can be opened directly; add `?project=<name>` to pick the project. A project without squads shows an empty state on `/squads` and no Squad filter.

### JSON API

All JSON; errors are `{"error": "..."}`. The page routes `/`, `/squads`, `/squad/<name>`, `/settings[/<section>]`, `/triage`, `/inbox`, `/insights` and a mounted plugin's pages all serve the same page.

| route | returns |
|---|---|
| `GET /api/projects` | all projects, plus `renamed`: `{old name: current name}` for projects `pm project rename` renamed |
| `GET /api/projects/<name>` | one project |
| `POST /api/projects/<name>` | `pm project set` from the board (Settings): one or more brief fields; returns the project and `changed`; logged with source `local-board`. Bad values: 400 with `field` |
| `GET /api/projects/<name>/qa` | the QA option: `{enabled, squad, scope, squad_exists}` |
| `PUT /api/projects/<name>/qa` | `{enabled: bool}`: `pm project set --qa/--no-qa` from the board (Settings; loopback clients only); returns the `GET` payload plus `created_squad` |
| `GET /api/tasks?project=&status=&squad=&archived=` | tasks, each with `comment_count`; `squad` needs `project` and is a squad name or `(supervisor)` for tasks in no squad; `archived` is `0` (default: archived tasks left out), `1` (included, each task with `archived: true\|false`) or `only`; `archived_count` counts the archived tasks in scope |
| `GET /api/tasks/<project>/<slug>?events=&skip=` | a task (with `archived`, so a link opens an archived task too), its newest events (default 20, max 200; `skip` leaves out the comma-separated kinds first: the task sheet skips quiet kinds), `events_more`, `runs` and `run_summary` |
| `GET /api/events?project=&since=&limit=&skip=` | events with id > `since`; `skip` leaves out the comma-separated kinds before `limit` applies (the Activity feed skips quiet kinds); with `project`, global pref writes (`pref_set`/`pref_unset` logged under no project) come too; for a project that was renamed, `renamed_to` names its new name |
| `DELETE /api/sprints/<project>/<sprint>?force=` | delete an empty planned sprint, as `pm sprint delete`: `{sprint, goal, plans, views: [{id, name}], snoozes: {moved, until, woke}}`; 404 for an unknown sprint, 400 when it isn't planned or has tasks or updates, 409 when a goal request was planned into it (`force=1` deletes it anyway) |
| `GET /api/sprints?project=` | sprints: active, then planned by position, then closed (latest first); `retro` is an object. Without `project`, every project's, each with its `project` |
| `GET /api/milestones/<project>` / `POST ...` | the project's milestones with their progress (`{project, milestones}`, open first) / add one as you: `{name, goal?, target?}` (`target` `YYYY-MM-DD` or empty), 201 and the milestone; a bad value: 400 with `field` |
| `POST /api/milestones/<project>/<id>` / `.../close` / `.../reopen` | `{name?, goal?, target?}`: rename it or change its goal or target (the milestone and `changed`) / `{force?}`: close it (409 while a sprint of it is open, unless `force`) / `{}`: reopen it |
| `POST /api/milestones/<project>/<id>/move` | `{before: id}` \| `{after: id}` \| `{top: true}` \| `{bottom: true}`: change its place in the list (open ones stay first), as `pm milestone move`; `{project, moved, milestones}` (every milestone with its progress) |
| `POST /api/sprint-milestone/<project>` | `{sprint, milestone}`: put a sprint in a milestone (its name) or in none (`""` or `null`), as `pm sprint set NAME --milestone M`; `{sprint, milestone, milestones}`; 404 with `field` for an unknown sprint or milestone, 400 for a closed milestone |
| `GET /api/sprint-updates/<project>` / `GET .../<project>/<sprint>` | sprint updates, newest first: the project's (`{project, updates}`) / one sprint's (`{project, sprint, updates}`); each `{id, project, sprint, health, body, author, created}` |
| `POST /api/sprint-updates/<project>/<sprint>` / `DELETE .../<sprint>/<id>` | `{health, body}`: post as `you` (201 and the update; a bad health or empty body: 400 with `field`) / delete one of your own (the PM's or a worker's: 403) |
| `GET /api/stats?project=&sprint=` | the `pm stats --json` payload; `sprint` defaults to the active sprint (else all), `all` = every sprint |
| `GET /api/transcript/<project>/<slug>?run=&after=&limit=&tail=` | a run's agent transcript (default: the latest run with one): `{run, runs, state, message, source, items, next, more, counts, bytes}`; `state` is `live`, `archived` or `missing`; page with `after` = the last `next`. Only the recorded file is read; secrets are masked |
| `GET /api/themes` | `{default, attribute, themes: [{id, name, author, licence, credit, description, fonts, preview: {light, dark, style}}]}`: the board's themes, the default first (one per file in `pmtool/static/themes/`; one that breaks the contract is left out; [docs/design/themes.md](docs/design/themes.md)) |
| `GET /api/transcripts/<project>` | `{tasks: {slug: {run, open}}}`: tasks with a transcript recorded (the cards' Transcript button) |
| `GET /api/squads?project=&sprint=` | one row per squad plus the `(supervisor)` bucket: counts, needs-you, escalations, in-progress tasks |
| `GET /api/squads/<project>/<name>` | one such row |
| `GET /api/info` | `{pid, db, url, build}` of this server |
| `GET /api/build` | `{build, disk, stale}`: the code this server started with, the code on disk now, and whether they differ (see [Live updates](#live-updates-and-a-stale-server)) |
| `GET /api/plugins` | the installed [plugins](#plugins) (name, version, origin, enabled, status, error), the board modules and stylesheets of the mounted ones, and `reserved_keys` (`{keys, go_keys}`: the board's own keys) |
| `PUT /api/plugins/<name>` | `{enabled: bool}`: turn an installed plugin on or off (Settings > Plugins; loopback clients only; adding one is `pm plugin add`) |
| `GET /api/x/<plugin>/...` / `POST ...` / `PUT ...` | a mounted plugin's own routes, up to 6 segments after its name (the built-in `gitlinks`, `kb` and `burnup` routes have rows of their own); writes from loopback clients only |
| `GET /api/x/gitlinks/<project>` | (built-in plugin `gitlinks`) the cards' git chips: `tasks` maps a slug to `{merged, into}` or `{commits, branch}`; `available` and `reason` say whether the repository was found |
| `GET /api/x/gitlinks/<project>/<slug>` | (built-in plugin `gitlinks`) a task's `branch`, `state` (`branch`, `merged`, `none`), `ahead`/`behind`, `commits`, `diff`, `merge` and `diff_command` (read-only git) |
| `POST /api/tasks/batch` | `{project, slugs, changes}` (at most 200 slugs; `changes`: `status`, `priority`, `owner`, `sprint`, `labels_add`, `labels_remove`): each task as the single edit, not all-or-nothing; `{batch, updated, refused: [{slug, error}]}`; its `board_edit` events share the `batch` id |
| `POST /api/tasks/<project>/<slug>` | edit `status`, `priority`, `owner`, `notes`, `sprint` (`""` = no sprint; unknown or closed: 400) or `labels` (a list) |
| `POST /api/tasks/<project>/<slug>/rank` | `{before\|after: SLUG, top\|bottom: true, status?, group?}`: place the task in the [manual order](#what-it-shows) (`status` moves it to that lane first; `group`: slugs that follow it, a multi-card drag); `{tasks, moved, rebalanced}`; a bad position: 400 with `field` |
| `GET /api/comments/<project>/<slug>` | a task's thread: `comments` (oldest first) and `runs` (with each review `verdict`) |
| `POST /api/comments/<project>/<slug>` | `{body}`: comment as `you` (the board can't pick another author); 201 and the comment. Empty or over 16 KiB: 400 |
| `PUT /api/comments/<project>/<slug>/<id>` / `DELETE ...` | edit (`{body}`) / delete one of your own comments; the PM's or a worker's: 403 |
| `GET /api/comments/<project>?author=&since=` | every comment of the project (`since`: an event id), with `latest_event_id` |
| `GET /api/x/kb` | (built-in plugin `kb`) `{projects: {name: true\|false}}`: whether the knowledge base is on for each project (the board shows its page, header link, `G` then `K` and the task sheet's Knowledge section only where it is) |
| `GET /api/x/kb/<project>?q=&kind=&tag=&task=&removed=&limit=` | (built-in plugin `kb`) the knowledge base's entries as `pm kb list --json` gives them (`{project, entries}`), or with `q=` as `pm kb search --json` (`{project, query, results}`); off for the project or unknown: 404 |
| `GET /api/x/kb/<project>/<slug>?history=&markdown=` | (built-in plugin `kb`) one entry as `pm kb show --json` gives it (`history=1` adds `history`, `markdown=1` adds `markdown`), plus `transcripts` (`{task: [run, ...]}`: the runs named in its provenance that have a transcript, which the board links to the viewer) |
| `POST /api/x/kb/<project>` | (built-in plugin `kb`; every write below is yours: author `you`, host `board`, text stored as typed, the page token needed; off for the project: 404) `{slug, title, kind?, summary?, body?, tags?, tasks?}`: add an entry as `pm kb add` does; 201 and the entry |
| `PUT /api/x/kb/<project>/<slug>` | (built-in plugin `kb`) `{title?, summary?, body?, kind?, tags?}` (`tags`: the whole new list): change an entry as `pm kb edit` does; the entry plus `changed` |
| `POST /api/x/kb/<project>/<slug>/attempts` | (built-in plugin `kb`) `{change, rationale?, predicted?, files?, outcome?, observed?, task?, run?, commit?}`: append an attempt as `pm kb attempt` does; 201 and the attempt. No route changes an attempt |
| `POST /api/x/kb/<project>/<slug>/attempts/<seq>/outcome` | (built-in plugin `kb`) `{status, observed?, correct?}`: record what attempt `seq` did, once; `correct: true` adds a correction that keeps the first (as `pm kb outcome --correct`); the attempt |
| `POST /api/x/kb/<project>/<slug>/remove` / `.../restore` | (built-in plugin `kb`) `{}`: hide an entry (a soft delete: it leaves lists, search and briefs) or bring it back; the entry |
| `POST /api/x/kb/<project>/<slug>/link` / `.../unlink` | (built-in plugin `kb`) `{task}`: link the entry to a task of the project, or remove the link; `{entry, task, linked}` |
| `GET /api/x/burnup?project=&sprint=` | (built-in plugin `burnup`) the `pm stats --burnup --json` payload for one sprint (default: the active one); `all` or no active sprint: 400 |
| `GET /api/views/<project>` / `POST ...` | the project's saved views (`{project, views, builtin}`) / save one: `{name, definition, position?}`, 201 and the view; a taken or built-in name: 400 with `field` |
| `PUT /api/views/<project>/<id>` / `DELETE ...` / `PUT /api/views/<project>/order` | change a view's `name`, `definition` or `position` / delete it / `{ids}`: reorder |
| `GET /api/favourites/<project>` / `POST ...` | the project's favourites by position (tasks with `title` and `status`, views with `name`) / star `{kind: task\|view, ref, position?}` (201) |
| `DELETE /api/favourites/<project>/<kind>/<ref>` / `PUT /api/favourites/<project>/order` | un-star / `{items: [{kind, ref}]}`: reorder; each returns `{project, favourites}` |
| `GET /api/insights?project=&range=&sprint=` | the Insights page's numbers, as `pm stats --by X --json` with every grouping; `range` is `3`, `6` or `all` (default) closed sprints, `sprint` one sprint instead; a bad range: 400, an unknown project or sprint: 404 |
| `GET /api/inbox?project=&unread=&limit=&before=&snoozed=` | the Inbox, as `pm inbox --json`: `sections` (`id`, `title`, `count`, `items`), `summary` (`counts`, `text`), `waiting` (the badge), `items` (each with `key`, `section`, `title`, `unread`, a roll-up's `members`...), `more`; `before`: the last item's `event_id` |
| `POST /api/inbox/read` / `.../snooze` / `.../seen` | `{project, key \| all: true, read?}` mark read or unread (`all` leaves what waits on you) / `{project, key, until \| until_change: true}` snooze (`until: null` un-snoozes) / `{project}` record "seen"; an unknown key: 404 |
| `GET /api/templates?project=` | the task templates (built-in, user and the project's repository's): `{templates: [{name, origin, description, title_prefix, priority, owner, labels, body, headings, blanks}], warnings}` |
| `POST /api/tasks` | add a task as `pm task add` does: `{project, title, slug?, detail?, priority?, owner?, sprint?, parent?, template?}` (`template`: as `--template`); 201 and the task, logged as `task_add` with source `local-board`. Bad values: 400, a taken slug: 409, both with `field` |
| `POST /api/relations/<project>/<slug>/parent` | `{parent}`: make the task a sub-task (`""` = top level); a bad parent: 400 with `field` |
| `POST /api/relations/<project>/<slug>`, `DELETE /api/relations/<project>/<slug>/<other>?kind=` | add `{kind: duplicate\|related, other, force?}` (a duplicate with unmerged commits or an unfinished run: 409 with `blockers` unless `force`) / remove the links (none: 404) |
| `GET /api/triage/<project>?status=` | the project's triage items (`status`: `new` by default, or `snoozed`, `accepted`, `declined`, `duplicate`, `all`): `{project, status, items, counts, next_sprint}` |
| `GET /api/triage/<project>/<id>`, `POST /api/triage/<project>` | one item / file one as `you` (`{title, detail, from?, labels?, priority?}`, 201) |
| `POST /api/triage/<project>/<id>/accept` | `{title?, detail?, slug?, priority?, sprint?, labels?, parent?}`: make a backlog task from it; `{item, task}`. Bad values: 400 with `field` |
| `POST /api/triage/<project>/<id>/decline` / `.../duplicate` / `.../snooze` / `.../reopen` | `{reason}` / `{task}` (`{item, task, comment}`) / `{until}` / `{}`; decided as `you` |
| `GET /api/requests?project=` | the project's requests (newest 50): `{project, requests: [{id, body, status, phase, label, cost_usd, tasks, understood, instructions, failure, ...}], settings, older: {count, need_you}}` (`older`: the requests past the 50, and how many of them wait on you or failed) |
| `POST /api/requests` | `{project, body, assistant?}`: file a request and start the PM assistant; 201 and its view |
| `GET /api/requests/<project>/<id>` | one request's view: `phase` (`running`, `waiting`, `done`, `failed`, `sent`, `closed`), `label`, `activity`, `questions`, `result`, `tasks`, `failure`, `next`, `cost_usd`, `turns` |
| `POST /api/requests/<project>/<id>/answers` / `.../retry` / `.../undo` | answer the pending questions (`{answers: [{selected: [label], other}]}`, resumes the session) / start a failed request's assistant again / drop its filed tasks still untouched in Backlog (`{undo: {removed, kept}, view}`) |
| `POST /api/secret-check` | `{text}`: `{kinds, warning}` when the text looks like it holds a secret (the board's warning under a text box; nothing is stored) |
| `GET /api/prefs?project=` | `{project, global, overrides, prefs}`: global prefs, the project's, and `prefs`, the project's merged over the global ones |
| `GET /api/models`, `GET /api/models/<name>` | the model registry (`{models, key_backend}`) / one model, with `has_key`, `key_hint` and `users`; never a key |
| `POST /api/models` / `POST /api/models/<name>` / `DELETE /api/models/<name>` | add (`{name, provider?, preset?, model_id, base_url?, api_key_env?, runner?, options?, enabled?}`, 201) / edit / remove a model (and its key); a taken name or a model in use: 409 |
| `POST /api/models/<name>/test` | `pm model test`: `{ok, status, error, key_source, model_listed, url, note}`, plus `model_ids` (the ids the provider listed, sorted, at most 500) |
| `PUT /api/models/<name>/key` / `DELETE /api/models/<name>/key` | store `{"key": "..."}` / delete the model's API key; refused (403) unless the client is on this machine |
| `PUT /api/prefs` | `{scope: "global"\|"project", project?, key, value}` sets one pref (`value: null` deletes it); returns the `GET` payload. Bad values: 400, unknown project: 404 |

Because any web page you visit can talk to localhost, the server accepts only loopback bind addresses, requires the `Host` header to name itself (against DNS rebinding), requires `Content-Type: application/json` on POST and PUT and, when an `Origin` header is present, its own origin, requires the page token on every write (below), caps request bodies at 64 KiB, and never sends CORS headers.

Every write (any method but GET under `/api/`, plugin routes included) needs the page token in an `X-PM-Token` header, else it is refused with 403 ("use the board, or the pm CLI"). The server makes a new random token each time it starts and hands it out only inside the board page it serves (`<meta name="pm-write-token">`); it is never logged, stored or put in an event. The page sends it on every write; after a restart (`pm serve --ensure`, a merge) an open page's first write is refused, and the page fetches the new token and retries it, so nothing you typed is lost. Why: text written through the board is stored as you typed it (with a warning first), while `pm` masks secrets in agent text, and the server can't tell who is calling on this machine. The token keeps agents and scripts from writing through the API by accident or by habit (a `curl` with the right `Origin` is refused), and the agent instructions say to write only through `pm`. It is not a barrier against a local program that sets out to get around it: anything on this machine can fetch the page and read the token, the same way it could open the database file. Doing that is circumventing a control, not using the API.

## Squads

A small goal runs with one PM. A large goal that splits along component boundaries gets squads, each with its own lead PM and workers, under the supervisor (see [Modes](#modes)). The skill's *Squads* section says when to split and how the supervisor and leads behave; this section covers the CLI side.

### Squads and scopes

A squad owns a set of repo-relative path globs, its scope (`pm squad add NAME --scope GLOB ...`; `pm squad update NAME --scope` with no globs clears it). Matching is `fnmatch` (`*` also crosses `/`), and a pattern without glob characters also matches everything under it as a directory. The longest matching pattern wins; two squads tied on the longest match is an error. `pm squad which PATH` tells you the owner.

- Tasks carry an optional squad (`pm task add --squad`, `pm task update --squad`, `pm squad assign`); a task in no squad is supervisor-level, shown as `(supervisor)` in the API and "No squad" on the board.
- A squad has its own `max_workers` (default 3) and `worker_model` (default `opus`). `pm squad update` also sets `--goal`, `--status idle|running|stopped`, and the lead's session and pid (`--lead-session`, `--lead-pid`, `--clear-lead`).
- `pm squad remove NAME` refuses while the squad has open tasks unless `--force`; its tasks (open and done) then become supervisor-level.
- `pm status --squads` gives one line per squad, needs-you first, with its escalations (blocked tasks with owner `pm`). It never writes, so a lead that died while marked `running` keeps `status: "running"` until `pm squad ps` marks it stopped; its row has `alive: false` and the text says `not running (was running; pm squad ps to update)`.

### Launching leads

A squad's lead PM runs as a detached headless Claude Code session (design: `docs/squads-spike.md`; a live run is in `docs/squad-live-dogfood.md`).

- **`pm squad launch NAME`** starts `claude -p "/pm squad-lead NAME: <goal>"` detached in the repo root with a new `--session-id`, stream-json output and the same `PM_DB`, and sets the squad `running` with its session and pid. The goal is `--goal` or the squad's goal; one of them is required. It refuses while the lead is alive (and, when `ps` fails, says it couldn't check and starts nothing).
- **The wrapper:** `claude` runs under `pmtool/worker_wrap.py` (as `pm worker launch` and the request assistant do), which writes the run's exit status, signal and end time to `<name>-<session>-<run>.exit.json` whoever reaps it. The squad's pid is the wrapper's, which leads the lead's process group; the argv shown and stored is still `claude`'s. Leads launched before this have no exit record and are checked as before.
- **The lead's rules:** every launch and resume (a custom `--message` too) passes `--append-system-prompt` with the rule that a headless lead starts its workers with the Agent tool in the foreground (all the parallel ones as separate Agent calls in one message, never `run_in_background`), because its `claude -p` session ends with its turn and nothing re-invokes it when a background agent finishes; the calls return when the workers finish, it reviews and merges, repeats until nothing is ready, never ends its turn while a worker is running (that kills the worker), and before finishing checks `pm squad show NAME --json` shows nothing in progress. The default and cut-off resume messages say the same.
- **`--dry-run`** prints the argv, cwd and environment changes (JSON: `env`, `env_dropped`, and a `note` that the preview's `--session-id` is not the one the real launch will use).
- **Defaults:** model = the squad's `worker_model`, `--max-turns 400`, no budget cap. `--no-budget` (or `--budget 0`, which says it means the same) clears a cap on a launch or resume; the choice is stored, so later resumes stay uncapped until a `--budget USD` sets one again. Output: `budget` (null for none) and `budget_note`; the text says `budget: $3` or `budget: none`. A negative `--budget` is an error. `--max-turns` and `--budget` (`--max-budget-usd`) are passed again to each launch and resume, so they apply to each launch or resume; `claude --help` doesn't say whether the budget also counts a resumed session's earlier spend.
- **`pm squad resume NAME`** relaunches with `--resume <session>` and the launch's flags; `--model`, `--max-turns`, `--budget`, `--trust`, `--allow` and `--dry-run` also work here and override them. The default prompt is "Continue: run pm recover --squad NAME and keep going." followed by the foreground rule and "Don't end your turn while a worker is running."; `--message TEXT` replaces it. A squad with no session yet needs `pm squad launch`.
- **`pm squad stop NAME`** sends SIGINT, then SIGTERM after 10 s (SIGKILL after 5 more), to the wrapper's process group; it refuses unless the pid's command line is the lead's wrapper (`claude` for a lead launched before the wrapper), and when `ps` fails it signals nothing and says to try again.
- **Files:** the executable is `$PM_CLAUDE_BIN` (default `claude`). Logs and launch flags live in `$PM_HOME/squads/<project>/` (default: next to the DB): `<name>-<session>.jsonl` (stdout), `.err`, `<name>-<session>-<run>.exit.json` (exit records), and `<name>.json`.

### Permission profiles

Every lead runs with `--permission-mode dontAsk` (passed explicitly, so it never inherits your default mode), `--strict-mcp-config` (no MCP servers) and `--tools Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop`. Anything not pre-approved is denied, never prompted. `--dangerously-skip-permissions` and `bypassPermissions` are never passed.

- `tight`: `--allowedTools` = `Bash(git *)`, `Bash(pm *)`, `Bash(<test_cmd>*)` if the project has a `test_cmd`, and the non-Bash tools above.
- `broad` (default, chosen by the user): tight plus `Bash(python3 *)` (the spike's list). Note that this lets the lead run arbitrary Python without asking. Use `--trust tight` for a squad you want kept to git, `pm` and the test command.
- `--allow PATTERN` adds entries to either, e.g. `--allow 'Bash(npm *)'`.

Because `Bash(pm *)` is always allowed, headless workers run their tests with `pm test <worktree>`.

### Environment

The lead gets your environment with `PM_DB` (absolute), `PM_HOME` (absolute, if set) and `PM_AGENT=1` (so it can't enable plugins) added, minus the variables a parent Claude Code or Antigravity session sets for its own process tree, so a lead launched from inside an agent session doesn't take on that session's identity, RPC tokens or messaging socket: `CLAUDECODE`, `CLAUDE_PID`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_CODE_SESSION_ATTENDED`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_EXECPATH`, `CLAUDE_CODE_SSE_PORT` and anything starting with `CLAUDE_CODE_MESSAGING_`, `CLAUDE_CODE_CHILD_`, `CLAUDE_CODE_BRIDGE_` or `ANTIGRAVITY_`. Auth and configuration (API keys, `CLAUDE_CONFIG_DIR`, model and provider settings, proxies) are kept.

### Watching leads: `ps`, totals and logs

`pm squad ps` shows each squad's status, pid (alive or dead), session, log and session totals over every `result` event in the session's log:

- `turns` and `denials` (permission denials) summed; `denied` (the distinct denied commands or tools, first 10; `denied_distinct` counts them all); `cost_usd`; `segments` (result events); `runs` (launch plus resumes); and `last`, the final `result` (subtype, turns, cost, denials).
- `stop_reason` says why the last segment ended when it wasn't a normal success: `max_turns` (result subtype `error_max_turns` or terminal reason `max_turns`), `budget` (`error_max_budget_usd` / `budget_exhausted`), `interrupted` (`aborted_tools` / `aborted_streaming`, e.g. after `pm squad stop`) or `error`; null otherwise. The text adds `last segment: stopped at the turn cap (pass a higher --max-turns)`. One more value is not read from the log: `ended_early`, a lead whose exit record says exit status 0 (no signal) while its squad still has tasks in progress, which is what a lead that started its workers in the background does; the text adds `lead: ended early: exited normally while tasks were still in progress (...)`, and the `squad_exit` event and the Inbox carry it too. These names come from Claude Code 2.1.332's result schema; no live run has hit a cap yet.
- A `running` squad whose lead has ended becomes `stopped`: its exit record exists, its pid is gone, or `ps` shows the pid running something else. A `ps` that fails or times out (a loaded machine) proves nothing: `liveness` is `unknown`, `alive` keeps the last known answer (the last check of that pid, else the squad's status), nothing is marked, and the next call checks again; the text says `pid N unknown (ps failed; kept as alive, checked again next time)`. `liveness` is otherwise `alive` or `dead`. `budget` is the stored cap (null: none); `exit_code`, `exit_signal`, `ended` and `exit` (e.g. `exit status 0 (after SIGINT) at <time>`) come from the exit record of a lead that ended. The `squad_exit` and `squad_stop` events carry the last `result`, the session totals (`turns`, `denials`, `cost_usd`, `segments`, `stop_reason`) and `exit` (`returncode`, `signal`, `signals_received`, `ended`) when there is a record.

A headless lead writes one `result` event per turn segment, and each resume appends more to the same log, so the last `result` alone undercounts. `num_turns` and `permission_denials` are per segment and `ps` sums them. `total_cost_usd` is already cumulative for the session, resumes included (checked in real logs: a resumed run's first `result` carries the previous run's total), so `cost_usd` is the last value.

`pm squad logs NAME` prints a readable summary of the stream (text, tool calls, tool output, results), or with `--raw` the raw jsonl; `--lines N` keeps the last N lines (default 40).

### Needs resume and released

- **`needs_resume`** (with `resume_reason` and `resume_cmd`; in `pm squad ps`, `pm status --squads` and `/api/squads`) is true when the lead isn't alive and the squad has ready tasks (in the active sprint, if any; not ones still waiting on integration) or `in_progress` tasks. The text adds `resume: pm squad resume NAME`, or `pm squad launch NAME` for a squad with no session yet. In-progress tasks with no live lead usually mean the lead ended its turn while a worker ran, which killed the worker: the reason says "1 in progress with no live lead: t1 (its worker was probably cut off when the lead stopped: check for uncommitted work)", and `resume_cmd` adds a `--message` telling the lead to run `pm recover --squad NAME`, check those tasks' worktrees for uncommitted work, keep it and restart their workers there (`pm recover` reports such a task as `needs_resume`, never `reset`). When the lead's last segment hit a cap or failed, or the lead ended early (`stop_reason` `max_turns`, `budget`, `error` or `ended_early`), `resume_reason` starts with it, e.g. "stopped at the turn cap (pass a higher --max-turns); 2 ready: web-nav, web-banner", so resume with a higher cap. Both commands give the same `needs_resume` for the same DB state. `/api/squads` reuses a lead's liveness check (a `ps` call) for 3 s per pid since the board polls it; the CLI always checks afresh.
- **`released`** in `pm squad integrate` lists, per squad (`(supervisor)` for no squad), the tasks this integration made ready; the text says `released: web: web-greeting (resume: pm squad resume web)`, with the hint when that squad's lead isn't running.

### Integration branches

Each squad collects its workers' work on its own branch, `squad/<name>`; the supervisor reviews and merges that branch into the base.

- **`pm merge SLUG --into squad/NAME [--no-tests]`** merges the task's branch into `squad/NAME` instead of the base. The squad branch is created from the base on first use and checked out in its own worktree, `~/projects/.pm-worktrees/<project>/_squad-NAME`, so the main checkout stays on the base. Otherwise it is like `pm merge`: it refuses on a dirty integration worktree or a conflict, tests the merge in a temporary worktree and only then fast-forwards `squad/NAME` (so it never points at an untested merge), marks the task done, and removes the worker branch and worktree. A squad branch is never pushed, even with `auto_push`.
- **`pm squad integrate NAME [--no-tests] [--no-push]`** checks `squad/NAME` against the base (commits, files, conflicts). If there is nothing new or a conflict, nothing changes. Otherwise it merges into the base as `pm merge` does: `test_cmd` runs once, on the merge built in a temporary worktree, and the base in the main checkout is fast-forwarded only when it passes (a failure leaves the base untouched). It keeps `squad/NAME` so the squad can go on using it. The base is pushed only when `auto_push` is on.
- On a conflict, merge the base into `squad/NAME` in the integration worktree, resolve it there, and run `pm squad integrate` again. The refusal (exit 2) names the files and the worktree to run `git merge <base>` in, and re-creates that worktree if `pm gc --squads` removed it; the base, the squad branch, the DB and the event log are unchanged. A dirty main checkout or one not on the base is refused the same way.
- A dependency merged into another squad's branch is met only after `pm squad integrate` (`waiting_on_integration` in `pm next --json` and `pm task show`).

### Review scope

`pm review SLUG` for a task in a squad checks the merge against `squad/NAME` once that branch exists (against the base before the squad's first merge). It warns about changed files outside the squad's scope (`out_of_scope`) and names the squad that owns each one, or says no squad does. It skips the check when the squad has no scope.

### Recovery

`pm recover --squad NAME` limits recovery to one squad's tasks (`-` for supervisor-level ones); the default `pm squad resume` prompt tells the lead to run it. See [`pm recover`](#git-review-test-merge-recover-gc) for what it reports and what `--apply` changes.

### Cleanup

`pm gc` never removes the integration worktree of a squad that still exists (it lists it as `squad`, "squad integration worktree"), even right after an integration when its branch is fully merged; once the squad is removed it is cleaned up like any other worktree.

`pm gc --squads [--apply]` also removes the integration worktree of an existing squad when `squad/NAME` has no commits the base lacks, the worktree is clean, and no task of the squad is `in_progress` or `review`; anything else is kept with a reason (`ahead of <base> by N`, `dirty`, `squad has work in progress`). It removes only the worktree: the squad, its tasks and the `squad/NAME` branch stay, and the next `pm merge SLUG --into squad/NAME` re-creates the worktree from the branch (a branch left behind the base is fine; the worker branch brings the base's commits with it).

## Workers on other models

Claude Code's Agent tool only runs Claude models (the seeded `opus`, `sonnet` and `haiku`, runner `agent`). For any other registered model, `pm worker` starts the worker itself, as a detached process in the task's worktree.

| command | does |
|---|---|
| `pm worker launch SLUG [--model NAME] [--runner claude\|codex\|command] [--brief FILE] [--max-turns N] [--note T] [--force] [--dry-run]` | make or reuse `~/projects/.pm-worktrees/<project>/<slug>` on `pm/<slug>` (from `<base>`), move the task to `in_progress` (owner `worker`), start the runner there, record a run; the brief comes from `--brief` or stdin |
| `pm worker ps` | each task's latest worker: `status` (`running`, `exited`, `failed`), pid, `exit_code`, `stop_reason`, transcript path (turns and cost for `claude`) |
| `pm worker logs SLUG [--lines N] [--raw]` | the transcript's tail (a readable summary for `claude`'s stream-json), with the model's key redacted |
| `pm worker stop SLUG` | SIGINT, then SIGTERM, then SIGKILL to the worker's process group; its run is closed as `abandoned` |

- **Where things go.** The brief, transcript and exit record are in `<state>/workers/<project>/<slug>/run-<n>/` (`brief.md`, `transcript.log`, `exit.json`; `<state>` is `$PM_HOME`, else the DB's directory), never in the worktree, so a worker can't commit them. The `run_start` event has `runner`, `pid`, `transcript`, `brief_file`, `worktree`, `format` (`stream-json` or `text`) and `argv` (with the brief shown as its path).
- **On exit.** A worker that exits 0 leaves its run open for review: `pm recover` says `needs_review` once the branch has commits, then review and `pm run finish` as for any worker. Any other end (a non-zero exit, a signal, or no exit record: `stop_reason` `error`, `interrupted`, `killed`, or `max_turns`/`budget` from `claude`'s result) closes the run once as `failed`, with a verdict such as `pm worker: exited with an error (exit 3)`; `pm worker stop` closes it as `abandoned` (`stopped`). The branch is kept either way, so its commits can still be reviewed. Exits are noticed by `pm worker ps`, `pm recover` and the next launch; there is no notification. `pm recover` reports a live worker as `running` (never reset by `--apply`) and adds `worker` to each task it has one for.
- **Runners.** The model's `runner` picks one; empty means `claude` for provider `anthropic`, `codex` for `openai` and `openai-compatible`, `command` for `command`. `--runner` overrides it (e.g. `--model sonnet --runner claude` runs a seeded model headless).
  - `claude`: `claude -p <brief> --model <model_id> --max-turns N --output-format stream-json --verbose --permission-mode dontAsk --strict-mcp-config --tools Bash,Read,Write,Edit,Glob,Grep --allowedTools 'Bash(git *)' 'Bash(pm *)' 'Bash(<test_cmd>*)' Read Write Edit Glob Grep` (plus `options.allow`). `$PM_CLAUDE_BIN` overrides the executable.
  - `codex`: `codex exec --model <model_id> --cd <worktree> --sandbox workspace-write --json --skip-git-repo-check -` with the brief on stdin. `$PM_CODEX_BIN` overrides the executable.
  - `command`: the argv list in `options.command`, run without a shell. Placeholders: `{worktree}`, `{brief_file}`, `{brief}`, `{model}` (the model id), `{base_url}`, `{max_turns}`, `{slug}`. `options.command` also replaces the `claude` or `codex` template.
  - Other options: `stdin` (`"brief"` or `"none"`), `env` (`{"api_key": NAME or [NAMES], "base_url": NAME or [NAMES]}`), `format` (`"stream-json"` or `"text"`).
- **The API key** (from `--api-key-env`'s variable, else `pm model set-key`) goes to the child **only in its environment**, never on its command line, in the brief, in a file `pm` writes, in the run record or in an event. Default variables: `OPENAI_API_KEY` for `openai`/`openai-compatible` (plus `CODEX_API_KEY` for `codex`), `ANTHROPIC_API_KEY` for `anthropic`, `PM_WORKER_API_KEY` for `command`; the base URL goes in `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL` or `PM_WORKER_BASE_URL`. With no key nothing is set (the CLI may use its own login). Every runner also gets `PM_DB`, `PM_WORKER_TASK`, `PM_WORKER_RUN`, `PM_WORKER_BRIEF` and `PM_WORKER_MODEL`, and loses the parent Claude session's variables, as squad leads do. `--dry-run` prints the argv, cwd and the *names* of the variables it would set.
- **What was tried.** No runner CLI has been run with a real provider: the tests use fake runner scripts. `claude`'s flags are the ones `pm squad launch` uses (checked against Claude Code 2.1.332's `--help`). The `codex` template follows the Codex CLI's non-interactive docs (`codex exec`, `--json`, `--sandbox`, `--skip-git-repo-check`, prompt from stdin with `-`, `CODEX_API_KEY`); `codex` was not installed here, so it is **untried**, and whether it reads `OPENAI_BASE_URL` is not documented: override the template with `options.command` if your version differs.

OpenAI, with the Codex CLI:

```sh
pm model add gpt --preset openai --model-id gpt-5-codex      # runner: codex by provider
pbpaste | pm model set-key gpt                               # or export OPENAI_API_KEY
pm worker launch add-login --model gpt --brief /tmp/add-login.md --dry-run
pm worker launch add-login --model gpt --brief /tmp/add-login.md
pm worker ps --json
```

A local Ollama server, with any agent CLI that talks to an OpenAI-compatible API (here a hypothetical `my-agent` taking a prompt file):

```sh
pm model add qwen --preset ollama --model-id qwen2.5-coder:14b --runner command \
  --option 'command=["my-agent", "--model", "{model}", "--prompt-file", "{brief_file}"]'
pm project set --worker-model qwen
pm worker launch add-login --brief /tmp/add-login.md         # OPENAI_BASE_URL=http://localhost:11434/v1
pm worker logs add-login
```

To use the Codex CLI with Ollama instead, leave `--runner` empty (it defaults to `codex`) and the base URL goes in `OPENAI_BASE_URL`; check that your Codex version honours it, or set `options.command` to its `--oss` form.
## QA at sprint end

A per-project option, off by default (the `/pm` skill turns it on for goals of more than one sprint and says so in the plan):

- **`pm project set --qa [--qa-squad NAME] [--qa-scope GLOB ...]`** turns it on. The QA squad (default `qa`) is created if missing, with a QA goal and the scope `tests/qa/**`, `docs/qa/**`, `scripts/qa/**`; an existing squad of that name is adopted as it is (`--qa-scope` replaces its globs). `--no-qa` stops creating QA tasks and keeps the squad and its history. `pm project show` and `pm orient` report `qa: {enabled, squad, scope, squad_exists}`.
- The option is stored as project prefs `qa.enabled` and `qa.squad` (no migration), so `GET`/`PUT /api/prefs` read and write it too; a squad missing when QA was turned on that way is created at the next close.
- **`pm sprint close`** then adds the task `qa-<sprint-slug>` for the QA squad (label `qa`, P1) in the next planned sprint, adding a planned sprint (`Sprint 3` after `Sprint 2`) if there is none. Its brief has the closed sprint's name and goal; each delivered task's slug, title, done definition and merge sha; the tasks carried over; and the checklist and report paths. The output gains `qa: {task, squad, sprint, launch_cmd, created, created_sprint, created_squad, delivered, reason}`; `launch_cmd` is `pm squad launch <squad>`, or `pm squad resume <squad> --message "..."` once the lead has a session. It is printed, never run. Closing again (or `pm qa plan`) never adds a second task, a sprint that delivered nothing but QA tasks gets none (`reason` says why), and QA tasks are never in the delivered list, so QA never tests QA. Bug fixes labelled `qa` + `bug` are delivered work and are tested.
- **The checklist** starts as a generic template shipped in the package (`pm qa checklist`): verify each done definition on the base branch, run `test_cmd`, use the product as a user would (a web UI in a real browser at phone, tablet and desktop widths; a CLI or library through its public commands or API), re-run earlier QA scripts, file bugs, write the report. `pm` never writes it into your checkout; the QA lead's first step is to create `docs/qa/checklist.md` from it on its own branch. This repo's copy, [`docs/qa/checklist.md`](docs/qa/checklist.md), adds the board steps (headless Chrome at 390/1024/1440 in both themes, accessibility, the CLI against a temp DB).
- **The QA lead** tests and reports, and never edits product code: each bug is a supervisor-level task labelled `qa` and `bug` with steps to reproduce (P0 when it breaks a done definition), and the report goes to `docs/qa/<sprint-slug>.md`. The QA squad is permanent: `pm gc --squads` keeps its integration worktree (`permanent QA squad`) while QA is on, and gc never removes a squad.

## Storage

All state is in one SQLite file, migrated on first use (`db.MIGRATIONS`, keyed on `PRAGMA user_version`). Migration v7 added the tables for comments, sprint updates, saved views and favourites, inbox state, preferences, the worker-model registry and requests to the PM, plus `projects.archive_after_days` (default 14). Each table has a module in `pmtool/` with documented functions that validate input and log an event for every write; [`docs/storage.md`](docs/storage.md) lists them, and features build on them without a migration of their own. Migration v12 added the [knowledge base](#knowledge-base)'s tables (`kb_entries`, `kb_attempts`, `kb_outcomes`, `kb_links`, `kb_history`; [`docs/kb/design.md`](docs/kb/design.md)).

A write that depends on what it just read (a claim, "only one may be active", a list read and written back) runs in `db.write_tx(conn)`: `BEGIN IMMEDIATE`, so no other process writes between the read and the write; a `with conn:` inside it is a savepoint, and `@db.atomic` wraps a whole function. `db.update_task(..., expect_status=S)` changes a task only while its status is still `S`, else raises `db.Conflict` with nothing written. [`docs/storage.md`](docs/storage.md), "Making a claim atomic", has the pattern and the list of paths that use it.

## Development

- **`scripts/check.sh`** compiles the package, runs the unit tests in parallel (with `scripts/run_tests.py`) and a CLI smoke test, all against a temporary `PM_DB` (never the real one). `CHECK_VERBOSE=1` gives verbose output; `CHECK_JOBS=N` sets the number of test processes, `CHECK_SERIAL=1` runs the tests in one process and `CHECK_QA=1` adds the QA squad's slow `tests/qa/` suites. It reruns a failed test class once on its own (`CHECK_RETRY=N`, `0` for none) and prints the FLAKY banner when one only passed on that retry. Run it before committing.
- **`scripts/run_tests.py [NAME ...] [--jobs N] [--serial] [--qa] [-v] [--slowest N] [--retry-failed N] [--flaky] [--flaky-clear]`** runs the tests. With no NAME it runs every `tests/test_*.py` (new files are picked up automatically), in child processes, `--jobs` (default: the core count) at a time: one per test class, a big class split into chunks and quick classes grouped, slowest first (the times are remembered in the system temp directory). Each child gets its own `TMPDIR`, `PM_DB`, `PM_HOME` and working directory, even if the caller set none. Failures are printed in full with the test id, then the 10 slowest tests and a summary line with the number of tests run; it exits 1 on any failure or error. `--serial` runs the same tests in one process. `--qa` adds the QA squad's `tests/qa/test*.py` suites (slow; the browser ones start headless Chrome), in either mode; without it neither mode runs them. A NAME runs just that module, class or test, e.g. `scripts/run_tests.py test_cli` or `scripts/run_tests.py test_cli.ProjectTest.test_set_show_list`. `--retry-failed N` reruns a failed item on its own up to N times: one that then passes doesn't fail the run but is reported as FLAKY (a banner before the summary, `FLAKY=K` in it, and an entry with a `pm triage add` line to file it in `claude-pm-flaky.log` next to the times file; inside the banner, a `FLAKY: <test id> :: <error>` line per test, which `pm merge` files in triage); `--flaky` prints that log and `--flaky-clear` empties it.
- **Changelog entries** go in `changes/<task-slug>.md` (one or more `- ` bullets), not in `CHANGELOG.md`, so parallel branches never conflict there. **`scripts/changelog.py check|preview|collect`** validates the fragments (a `scripts/check.sh` step), shows `[Unreleased]` with them, or moves them into `CHANGELOG.md` at release time. `CONTRIBUTING.md` lists where every other kind of addition goes.
- **Tests** are `unittest` files in `tests/` (`test_*.py`, by area: CLI, DB, git, server, board static files, squads, stats and so on), with recorded data in `tests/fixtures/`. They set `PM_DB` to a temp file. Run them alone with `scripts/run_tests.py` (parallel), `scripts/run_tests.py --serial` (serial; plain `python3 -m unittest discover -s tests` also picks up `tests/qa/`), or one module with `scripts/run_tests.py test_cli`. Tests must not depend on each other, on fixed ports (bind port 0 and keep the socket, or take one from `tests/test_serve_ensure.py`'s `free_port()`), on shared temp paths or on the cwd, since they run side by side. `tests/test_readme.py` checks that README.md and this file together name every `pm` subcommand, every script and every file in `docs/`, that no table cell is longer than 300 characters, that README.md stays short (no command or API tables) and links here, and that every relative link in both files resolves.
- **`scripts/logo.py --check|--write [--css PATH] [--out DIR]`** generates the four logo files in `pmtool/static/` (`favicon.svg`, `logo.svg`, `logo-light.svg`, `logo-dark.svg`) from the mark's and wordmark's shapes it holds and the `--accent`, `--accent-fg` and `--fg` tokens in `app.css`; `--check` (a `scripts/check.sh` step) exits 1 with what differs when a committed file is not its output, `--write` rewrites them.
- **`scripts/contrast_check.py [--css PATH] [--theme ID ...] [--all-rows]`** reads the colour tokens in `pmtool/static/app.css` (and any `:root` block in `pmtool/static/css/*.css`) and checks the WCAG contrast of each foreground/background pair the board uses in both modes (4.5:1 for text, 3:1 for borders and focus rings), for the default theme and every theme file in `pmtool/static/themes/`, plus the theme contract (the focus ring on every surface, text on the status fills, status colours at least `MIN_DELTA_E` apart); it exits 1 on a failure, naming the theme, mode, tokens and value. `tests/test_contrast.py` and `tests/test_themes.py` run it. Pairs come from its `PAIRS` list plus `/* contrast: fg on bg text|ui: note */` comments in the feature stylesheets.
- **`scripts/theme_check.py <id> | --all [--no-browser]`** checks one board theme against [docs/design/themes.md](docs/design/themes.md): the file's contract, the contrast check for that theme, and (with Chrome) the layout sweeps run with `PM_THEME=<id> PM_BROWSER_TESTS=1`.
- **`scripts/board_shots.py --out DIR`** screenshots the board with headless Chrome. It is not part of `scripts/check.sh`.
  - It writes `desk-light.png`, `desk-dark.png` (1440x900 CSS px at scale factor 1, so 1440x900 pixels) and `phone-light.png`, `phone-dark.png` (390x844 CSS px, mobile emulation at scale factor 2, so 780x1688 pixels).
  - It serves a throwaway DB seeded with demo data (`--tasks N`, default 40) or, with `--db PATH`, a temp copy of that DB, which it never opens or writes.
  - `--path /squads` (repeatable) adds the same four shots of another page, prefixed with its name (`squads-desk-light.png`), and `--project NAME` picks the project.
  - It needs Chrome (`$CHROME`, the standard macOS location, or `google-chrome`/`chromium` on `PATH`) and exits with code 2 without it. It uses only the standard library and cleans up Chrome, the server and its temp files even when interrupted.

## Docs

The files in `docs/` are historical records: each describes the code at the time it was written, and the code and `skills/pm/SKILL.md` win where they differ.

- `docs/squads-spike.md`: spike on running squad leads as headless `claude -p` sessions; the design behind `pm squad launch`, `stop` and `resume`.
- `docs/spike/summarize_stream.py`: the spike's throwaway helper that summarizes a `claude -p --output-format stream-json` log.
- `docs/squad-skill-dry-run.md`: a dry run of the supervisor and squad-lead modes on a two-squad toy repo, with the leads played by hand.
- `docs/squad-live-dogfood.md`: a dogfood report of real headless squad leads on a toy repo.
- `docs/board-ui-spike.md`: an audit of the local board and a prioritized task list for it; its screenshots are in `docs/board-ui-spike/`.
- `docs/db-spike.md`: spike on whether SQLite is good enough or the store should move to Postgres (decision: stay on SQLite), with the measurements and follow-up tasks.
- `scripts/spike/db_bench.py`: that spike's throwaway benchmark (store sizes, board and `pm status` query costs, write contention, claim races); it refuses the real database.
- `docs/storage.md`: the v7 tables and the module and functions each board feature uses (current, unlike the records above).
- `docs/kb/design.md`: the knowledge base (`pm kb`): what the Self-Improvement Memory paper found, the data model, provenance and masking, what is not done and how to evaluate it (current).
- `docs/plugins/`: the plugin system: `design.md` (kernel, manifest, trust model, extension points), `authoring.md` (how to write one) and `core-wiring.md` (the plugin board's core wiring).
- `docs/design/`: the board's visual direction: `direction.md` (what the design is and why, the token system, component rules) and `shots/` (before and after screenshots).
