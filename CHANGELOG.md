# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

In progress; nothing here is promised for a particular release.

- Autonomous `/pm` skill that drives work through the `pm` CLI.
- `pm merge` to merge a reviewed task branch.
- `auto_merge` setting to merge reviewed branches without asking.
- `pm gc` to clean up finished worktrees and branches.
- `scripts/check.sh` to run the checks in one step.
- `pm serve` to serve the board locally.
- Sprints: `pm sprint add|list|start|close|show`, `--sprint` on tasks, `pm next` and `pm status`, sprint retros, and a `sprints` board collection.
- `auto_push` setting: `pm merge` pushes the base branch after each merge (`--no-push` to skip one); a failed push pauses it until `pm project set --auto-push`.
- Squad boards on the local board: a `/squads` overview (a card per squad with progress, needs-you count and running work), a Squad filter and `/squad/<name>` view of one squad's lanes, backed by `GET /api/squads` and `GET /api/tasks?squad=`.
- `pm review` against `squad/NAME` counts only the worker's own commits and files: base commits the squad branch lacks no longer show up as the worker's (or as `out_of_scope`); the summary adds `base_commits` (what the merge also brings in) and `sync_merges`.
- `pm squad ps` reports session totals (turns, permission denials and the denied commands, cumulative cost) over all of a lead's `result` events, with the final one as `last`; `pm squad launch|resume` drop the parent Claude session's variables from the lead's environment, and `--dry-run` shows the environment.
- `/squads` cards show escalations (blocked tasks owned by `pm`, waiting on the supervisor PM): a count next to needs-you, a list under the running tasks that opens each task, and the total in the header summary.
- Squad CLI gaps from the skill dry run: `pm recover --squad NAME|-` scopes recovery (and the default `pm squad resume` prompt uses it), a just-started worker with no branch is `starting` and an owner-`you` task is `held` (neither touched by `--apply`); `pm status --squads` / `/api/squads` count blocked tasks with owner `pm` as `escalations`, not needs-you; a dependency merged into another squad's branch is met only after `pm squad integrate` (`waiting_on_integration` in `pm next --json` / `pm task show`); the sprint retro's rework includes tasks with more than one run, as in `pm stats`; `--trust` help says the default is `broad`.
- `pm serve --ensure` restarts a board server that runs older code than the checkout (`build` in `/api/info`, `restarted`/`reason` in its output, `stale` in `--status`); the page reloads on a new build and says when the server is out of date.
- Board "Needs you" now matches `pm status` (blocked, in review, or owned by you), badges say why ("Blocked", "Review", "Assigned to you"), and a "Needs you" strip above the lanes lists those tasks in `pm status` order.
- Board run badges: cards show "running · run N · 12m" for an open worker run, "rework N" and a red "last run failed", kept current from `GET /api/stats` (no reload); the detail sheet has a Runs table (#, model, started, duration, outcome, verdict and note) in place of raw `run_start`/`run_finish` events.
- Board lanes at scale: each lane scrolls on its own under a sticky name and count, so the page stays about one window tall (400 tasks: 12,760 px to 1,252 px at 1440 px wide); the Done lane shows the 10 most recently updated tasks with a "Show N more" button (remembered for the session); empty lanes shrink to a narrow column on wide boards; cards say "waits on X" only for unfinished dependencies (red, "(blocked)", when one is blocked), hide a `pm/<slug>` branch, clamp notes to 2 lines and use 12 px meta text.
- Board sprint strip: the header's open/done text is replaced by a strip above the needs-you list with the sprint's name, status, start or close date and goal, a stacked progress bar (done, review, in progress, blocked, with text labels and "11/15 done"), avg cycle, success and rework from `/api/stats` (project totals for "All sprints", sprint-wide on a squad board), and a closed sprint's retro.
- Board API: `GET /api/stats?project=&sprint=` (the `pm stats --json` payload), runs and a run summary in `GET /api/tasks/<project>/<slug>`, and `GET /api/sprints` with `retro` as an object, ordered active, planned, then most recently closed.
- Squad integration branches: `pm merge SLUG --into squad/NAME` merges a worker into its squad's branch (in a dedicated worktree, never pushed); `pm squad integrate NAME` reviews and tests the squad branch and merges it into the base; `pm review` flags files outside the task's squad scope.
- Board search and quick filters: a search box (title, slug, notes, detail; `/` to focus, `Esc` to clear) and P0/P1/P2 and pm/worker/you chips narrow the lanes and the needs-you strip, compose with the sprint, squad and needs-you filters, show "Showing X of Y" with a Clear button, and live in the URL (`?q=&pri=P0,P1&owner=you`) so a filtered view survives a reload and back/forward.
- Board phone layout (at most 640 px wide): a one-row header with a Filters disclosure (project, squad, sprint, search and chips; a count when any is set), a sticky lane bar with every lane's name and count (tap to jump; follows swipes), full-width snapping lanes that open on In progress (or the first non-empty lane through Done), a one-line sprint strip that expands on tap, and a needs-you strip capped at 3 rows with "Show all N"; wider screens are unchanged.
- `scripts/board_shots.py` to screenshot the board at desktop and phone widths in light and dark themes, from demo data or a copy of a DB (needs Chrome; not part of `scripts/check.sh`).
- `/pm` skill: supervisor mode (split a large goal into squads, launch and watch headless leads, route escalations, integrate squad branches) and squad-lead mode (`/pm squad-lead NAME`: the sprint loop scoped to one squad, merging into `squad/NAME`, escalating through supervisor-level tasks); `docs/squad-skill-dry-run.md` records a two-squad dry run.
- `pm merge` (with or without `--into`) refuses tasks the user is holding (owner `you`, `backlog`, `blocked`) or already done unless `--force`, and closes the task's open worker run as `ok` (`run_closed`).
- Squad merge follow-ups: `pm review` of a squad task checks the merge, conflicts and tests against `squad/<name>` once that branch exists (`summary.target`; `--against BRANCH` to override); `pm gc` keeps the integration worktree of an existing squad; `pm squad integrate` runs `test_cmd` once (after the real merge, with rollback) instead of twice.
- `pm recover` hardening: an unknown project gives an empty result (exit 0); a task with no commits but uncommitted work in its worktree is `needs_resume` (with `worktree` and `dirty`) and never reset; `needs_review` tasks report `dirty` too; `--apply` on a reset closes the open run as `abandoned`, sets owner `pm` and clears a missing branch.
- Board Activity feed: the last 50 events of the selected project as sentences with task titles ("Merged *X* into main (fe0a4bb)", "You edited *X* on the board: priority → P0"), a right rail at ≥1280 px and a header drawer below that, updated by the existing events poll; rows open the task sheet, whose Recent events use the same sentences (`static/feed.js`).
- Board detail sheet: "Depends on" and "Blocks" (reverse dependencies) list tasks as buttons with a status chip that open that task's sheet (Esc returns to the card that opened the first one); a Sprint select moves a task between sprints (`sprint` is now editable through `POST /api/tasks/<project>/<slug>`, "" = no sprint, unknown or closed -> 400); Fields drop the duplicate Status/Owner rows and show Squad; "Show older" loads more events (`GET /api/tasks/<project>/<slug>?events=<n>`, default 20, max 200, `events_more`).
- Board cards move without dragging: a "Move" button on each card opens a menu of the other lanes (arrow keys, Home/End, Esc; 40 px on phones and touch), arrow keys walk the cards, `Shift+←/→` moves the focused card, `?` lists every shortcut, and a status message confirms each move or its rollback; focus and an open menu survive the live re-render (`static/keys.js`).
- Retro and board edits tell the same story as `pm stats`: a sprint close's `cycle_time_avg_s` now uses `pm stats`' cycle time (first `in_progress` to last `done` over the task's whole history, not just events since the sprint started; stored retros are unchanged), and `board_edit` events add `changes: {field: {old, new}}` next to `fields`, so the feed reads "priority P1 → P0, sprint Sprint 6 → none".
- Board accessibility: cards are `<article>`s whose title is a real button inside an `<h3>` (a heading for screen readers; the whole card still opens on click and drags), only one card's title and Move button are in the Tab order (arrow keys move between cards), a "Skip to In progress" link comes first, lanes are regions named by their heading, borders of cards, inputs, chips and badges and the warn/live text reach 3:1 / 4.5:1 in both themes (`scripts/contrast_check.py`), close buttons, Dismiss and chips are 44 px on phones and touch screens, the sprint count is announced at most every 10 s and the filter count after 1 s without typing, and switching project no longer requests the old sprint's `/api/stats` (a 404).
- Board "Needs you" strip: shows its first 5 rows (3 on phones) then one "Show all N" / "Show fewer" button whose choice lasts the session and survives the live re-render, and its rows are a single Tab stop (↑/↓, Home/End move between them; Esc from the sheet returns to the row), so many needs-you tasks no longer push the lanes down or add a Tab stop each (`static/needs.js`).
- Board theme switch: System / Light / Dark buttons at the right of the header (in the Filters disclosure on a phone) set `data-theme` on `<html>`, remembered in `localStorage` and applied before the first paint by `static/theme.js`; each colour token is now one `light-dark()` pair in `:root` (the only copy of the dark palette), which `scripts/contrast_check.py` reads for both themes.
- Squads tell the supervisor which lead to resume: `needs_resume` / `resume_reason` / `resume_cmd` in `pm status --squads`, `pm squad ps` and `/api/squads` rows (lead not alive, and ready or in-progress work), and `released` in `pm squad integrate` (the tasks per squad it made ready); the skill's supervisor and squad-lead steps use them.
- `pm test [PATH]` runs the project's `test_cmd` in a worktree (default: cwd) and exits 0/1 on pass/fail, so headless workers can test their own worktree under `Bash(pm *)`; the skill's worker briefs and squad-lead *Headless limits* now say to use it.
- One needs-you rule (`db.needs_you`) for `pm status`, `pm status --all`, `pm status --squads`, `/api/squads` and the board: a blocked task owned by `pm` is an escalation (an "Escalation" badge on the board, `escalations` in `pm status --json`), not needs-you.
- Task notes say what happened: `pm task move --note TEXT` now sets the task's notes (shown on the board and read by squad leads) as well as logging a `note` event, `pm task update --append-notes TEXT` (and `pm task move --append-note TEXT`) adds TEXT on a new line instead of replacing the notes, and the sprint retro (`pm sprint close`/`show`) prints its average cycle time as `pm stats` does (`55s`, `2h 5m`) instead of `0.0h`.
- `pm gc --squads [--apply]` removes merged, clean integration worktrees of existing squads with no work in progress, keeping the squads, their tasks and `squad/NAME` branches; `pm gc --apply` also removes the project's worktree directory once it is empty (`removed_root`).
- Board polish: the theme switch is three icon buttons (the header is one row at 1024 px and up), nav links and squad cards keep the active search/quick filters in their hrefs (not the Squads link), a page opened at `//` path works, the Blocked lane label is red only when it has tasks, and the `?` dialog lists the Needs you keys.
- Board lanes fit: five lanes with cards fit without sideways scrolling at a 1024 px window and beside the Activity rail from 1280 px (lanes at least 170 px; below 1024 px the lane row scrolls inside the board), empty lanes collapse at every desktop width, and card titles wrap between words (in narrow lanes on their own line under the priority).
- README restructured.
- Board refreshes only what changed: a poll whose events name at most 20 tasks (task edits, moves, notes, reviews, merges, runs, adds and deletes) refetches just those tasks (`GET /api/tasks/<project>/<slug>`, about 1.5 KB instead of 188 KB at 400 tasks) and rebuilds only their cards; untouched cards, lanes, scroll positions and text selection stay put; project, sprint, squad and other events, and a 60 s safety net, still refetch everything; the open sheet refetches its events only for its own task, and the "5m ago" labels advance in place instead of a full re-render every minute.
- Board leftovers: cards drag by a grip next to Move (`static/drag.js`; shown on hover and focus, always on touch screens; hidden from screen readers, which use Move), so a card's title and notes can be selected with the mouse without opening the sheet; the sheet closes with "“X” was deleted" when its task is deleted; no 1 px sideways overflow at 390 px; the Activity rail is no taller than the lanes, so after a full page scroll no lane header sits under the top bar; running chips' elapsed time moves in place instead of rebuilding the card; the needs-you strip keeps unchanged rows (and their focus) across refreshes.
- Squad leftovers from the live run: `pm squad ps` reports `stop_reason` (`max_turns`, `budget`, `interrupted`, `error`) for a lead whose last segment didn't end normally and `resume_reason` leads with a cap ("stopped at the turn cap ..."); `squad_exit`/`squad_stop` events add the session totals; `pm status --squads` stays read-only but shows a dead `running` lead as not running (`alive: false`); a conflicting `pm squad integrate` says where to merge the base (re-creating a retired integration worktree); `/api/squads` caches lead liveness for 3 s per pid.
- Sprint burn-up graph: the board's sprint strip draws scope, started and completed over the sprint (plus an ideal pace for a closed sprint) as inline SVG with a summary sentence, a screen-reader table and a legend that tells the lines apart by dash; it folds to its summary (remembered). The series is replayed from the event log (`pmtool/burnup.py`, no migration), with the step picked from the sprint's span; `pm stats --burnup [--sprint NAME]` prints it and `GET /api/burnup?project=&sprint=` serves it.
- Board New task: `C` (not while typing or with a dialog or menu open), a `+` in the Backlog lane's heading and, on a phone, a "New task" button open a form (`static/create.js`) with title, slug (made from the title, editable, with the `pm/<slug>` branch shown), detail (its placeholder and help ask for a checkable done definition), priority, owner, sprint (the shown sprint, else the active one) and, on "All projects", the project; `Ctrl/⌘+Enter` creates, `Esc` asks before discarding typed text; the card appears at once with focus and an announcement. Backed by `POST /api/tasks` (the `db.add_task` of `pm task add`, same validation; 201; 400/409 with the `field` at fault, shown under that field), logged as `task_add` with source `local-board` ("You added *X* on the board" in the feed).
- Board hides closed sprints by default: the Sprint picker lists only active and planned sprints and "All sprints" leaves out their tasks (lanes, counts, needs-you strip, search, keyboard navigation); a "Show closed" checkbox next to the picker (kept in `localStorage`, shown only when there are closed sprints) brings back today's view, the sprint strip says "N closed sprints hidden" with a Show button, and a board whose tasks are all in closed sprints says so ("Every sprint is closed") instead of showing empty lanes. Turning it off while a closed sprint is selected goes back to the active sprint, else "All sprints". Display only (`static/closed.js`); no API change.

### Removed

- The claude.ai board page (`board/pm-board.html`) and its sync commands (`pm board export|import|snapshot`, `pmtool/board.py`). The local board served by `pm serve` is now the only board; its edits go straight into the DB.

## [0.2.0] - 2026-11-26

### Added

- SQLite task store (`pmtool.db`) for projects, tasks and their event log, with a unittest suite.
- Git helper module (`pmtool.gitops`) wrapping the git commands the CLI needs, with tests.
- The `pm` CLI (`pmtool.cli`, `bin/pm`, `python -m pmtool`) with global `-p/--project`, `--repo` and `--json` options and these commands:
  - `pm project set | show | list` for the project brief.
  - `pm task add | list | show | move | update | drop` to manage tasks.
  - `pm next` to list ready tasks.
  - `pm status` for a standup summary by column.
  - `pm log` for recent events.
  - `pm orient` for a repo snapshot plus per-project open-task counts.
  - `pm review <slug>` to review a task's branch (`--no-tests` to skip the test run).
  - `pm recover` to check `in_progress` tasks after an interruption (`--apply` to act on it).
- `pm board export` (ArtifactData batch writes that make the board match the DB) and `pm board import` (reconcile board edits into the DB) for syncing with the web board.
- `.gitignore` for Python caches, SQLite files, virtualenvs, test caches and macOS files.
- `pm --version`.

## [0.1.0] - 2026-11-25

### Added

- Initial `/pm` project-manager skill (`skills/pm/SKILL.md`).
- PM Board artifact page (`board/pm-board.html`).
- `install.sh` installer.
