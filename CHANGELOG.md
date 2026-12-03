# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

In progress; nothing here is promised for a particular release.

## [0.7.0] - 2026-12-03

148 changes: 43 added, 55 changed, 47 fixed, 3 docs.

### Added

- Board cards say where a task will go when it is not the project's default
  model: a route chip such as `gpt-6.2-sol · Codex`, `opus · Claude` or
  `sonnet` (the PM host's own sub-agent), and `gpt-6.2-sol · can't start` in
  the failed-chip style when no runner can start it. Default-routed cards
  show nothing new. The chip's title and hidden text, and a line under the
  task sheet's Model row ("How it starts: ...", "Can't start: ..."), give
  the reason. It follows a change of the task's model or a routing rule
  without a reload, from one request per project.
- `GET /api/route-map/<project>?host=`: where each open task goes, for the
  cards (`{project, host, host_from, default_model, tasks: {slug: {model,
  by, why, default, launch}}}`).
- `pm model discover codex [--register] [--all] [--json]`: Codex says which models to register. pm reads the catalog the installed Codex CLI chooses from (`codex debug models`, which runs no model; `--bundled` when the refresh fails) and lists each model as new, registered, taken or invalid, plus your `codex` models whose id it lacks. `--register` (the PM or you; refused to workers, leads and sub-agents) adds the new ones on runner `codex` with sandbox none, never changing a model you have.
- A discovered model says "unverified: from Codex's catalog, no run yet" in `pm model list`, `pm model show` and Settings > Models until a `pm worker launch` run on it exits 0; `pm model test` on a `codex` model says whether its id is in Codex's catalog.
- `scripts/host_trial.sh` no longer registers `gpt-5-codex` (which a ChatGPT login refuses): it registers Codex's models by discovery and files task 3 on the first one; with no list, on `claude` as before.
- `pm worker launch` on the `codex` runner checks the login first (`codex login status`, no session) and refuses before any claim, worktree or run when Codex is not logged in, saying to run `codex login` or store a key.
- Every launched worker has a time limit: `pm worker launch --max-minutes N`, else the model's `options.max_minutes`, else 90 minutes, counted on the monotonic clock so a sleeping machine does not count. At the limit the worker and everything it started are stopped and the run fails with stop reason `time_limit`.
- A failed worker run says why in the runner's own words: its verdict and `pm worker ps` quote the transcript's last error line (for Codex, the `error` / `turn.failed` message), and a Codex model-id refusal adds the hint to run `pm model discover codex`.
- `pm model test NAME` for a Codex model reports the `codex` program, its version and whether it is logged in, exiting 1 when not.
- `pm worker logs` summarizes a Codex run's `--json` transcript (recorded as format `codex-json`).
- Settings > Models offers "Codex (the codex program)": a model run by the codex program, with no API key, an optional model id, and the full-access sentence shown above Save (`static/settings-model-codex.js`).
- "Find Codex's models" in the model form lists what `pm model discover codex` lists (new, registered, name taken, can't register, yours but not in the catalog) and registers the new ones after a confirm (`POST /api/model-discover/codex`, `.../register`).
- Test on a Codex model checks the codex program, its version, the login and Codex's catalog, as `pm model test` does, instead of an HTTP call.
- A device logged in over the network can't start the codex program or make a model run one: finding and registering Codex's models, and adding, changing or testing a model that runs the codex program or a command, stay on this computer (403), and the page doesn't offer them there.
- Worker slots per model: `pm project slots gpt-6.2-sol 4` gives a model 4
  worker slots of its own beside the project's `max_workers` (so Opus keeps
  its 3 and sol runs 4 more); `pm project slots MODEL -` shares
  `max_workers` again, and `pm project slots` lists the pools. A ready task
  waits for its routed model's pool; `pm run start` and `pm worker launch`
  refuse a run on a model whose own slots are full, before anything starts.
  The idle-slots line and `pm request wait` speak per pool ("2 of 4
  gpt-6.2-sol slots free, 3 tasks ready for it"), `pm next --json` adds
  `slots` and each task's `pool`, and Settings > Project has "Slots per
  model" (`pmtool/model_slots.py`, `GET`/`POST /api/model-slots/<project>`).
  A project with no per-model slots works as before.
- `pm insights plugins answer ID create|later|never|undo` (and `POST /api/plugin-suggestions/<project>/answer`) answers a plugin suggestion. Create it files one task for the PM to build the plugin (labels `from-user` and `plugin`, a ready brief; the plugin arrives disabled and only you enable it); a second Create returns the task already filed. Not now hides it for 5 sprints or until it is counted half as often again (3 more at least); Never suggest this again hides it for good; Undo takes the answer back.
- Only you answer: an agent, the PM included, is refused on the CLI, and the board's write comes from this computer only. Answers are events, with no database change; the Activity feed says what you answered.
- A plugin built from a plugin suggestion arrives disabled. `pm merge` of the task that Create it filed reads `.pm/plugins/NAME/pm-plugin.json` from the merge as JSON only (nothing in the plugin's folder is imported or run), records that the plugin arrived, with the digest `pm plugin enable` will pin, and says so on the merge line and in the Activity feed ("The plugin NAME arrived; it is not enabled"). Nothing turns it on: it shows as available in `pm plugin list` until you read it and run `pm plugin enable NAME` in a terminal, which agents are still refused. A merge without the manifest prints a warning and still merges.
- Settings > Plugins from suggestions lists the arrived plugins you have not enabled yet, with the command that enables them, their task and the suggestion's evidence (`GET /api/plugin-suggestions/<project>/arrived`); `pm insights plugins` says "arrived (not enabled until you run pm plugin enable NAME)", then "enabled on DATE".
- `pm insights plugins` (and `GET /api/plugin-suggestions/<project>`) finds work a project keeps repeating that a plugin could take over: a task filed again sprint after sprint, a step or a script written into brief after brief, a problem that keeps coming back, the same request asked again. It counts rows with no model; each suggestion says how often it happened and in which sprints, never hours.
- A project needs 5 closed sprints and 30 done tasks before anything is suggested, and the command says so until then. What pm writes into briefs itself (QA briefs, task templates, the knowledge base brief), QA tasks, the test command, work older than the last 5 sprints and areas a knowledge base page tagged `frozen` names are left out.
- The Insights page has a Suggested plugins section under the findings: work the project keeps repeating, each with its sentence, what was counted and in which sprints (never hours), its tasks and knowledge base entries, and three answers that say what they do: Create it (one confirmation that shows the task it files, or the convention page it adds, and that the plugin arrives disabled), Not now and Never suggest this again. Undo shows right after an answer, and Show answered lists every answer with Undo. A created suggestion shows its task and the task's state, then "Arrived, not enabled" with the command that turns it on; too little history, or nothing found, is one line. A device on the network sees the suggestions without the answer buttons.
- `pm route --sprint [NAME]`: one row per open task of a sprint (default:
  the active one) with its model, why, and how it starts from this host (or
  `--host`): as the host's own sub-agent, through `pm worker launch` on the
  model's runner, or "can't start" with the reason (the runner's program is
  not on PATH, the model is turned off, no runner can run it here). Nothing
  is started: programs are only looked up on PATH.
- `pm route SLUG --json` gains `launch` (`{how, runner, command, sandbox,
  why, model, host_model}`) under each host and for this host, and its text
  a `launch:` line per host. An Opus task under a Codex or Antigravity PM
  starts with `pm worker launch --runner claude` instead of the session's
  own model; a routed model falls back to another only when you set
  `options.fallback` on it, and the row says so (docs/routing.md, "How a
  task starts").
- Every run says how it ran: `pm run start` records `runner: "subagent"` and `host` (the PM's host: `claude-code`, `codex`, `antigravity`, or none), next to the `runner` that `pm worker launch` already recorded; `pm run list` shows both (`--json`: `runner`, `host`, null for older runs; text: `runner: codex`, `runner: sub-agent in claude-code`).
- The task sheet's runs table says which model and runner each run was: `gpt-6.2-sol (codex)`, `opus (claude)`, `opus (sub-agent, Claude Code)`, with "routed to <model>" under it when routing chose another model and "ran on <model>" when the transcript names another one. Older runs show their model alone, as before (`static/runs.js`, `css/897-runs-runner.css`).
- Scheduled and event-triggered saved job runs: `pm skill schedule tick` checks active schedules and starts at most one run per job, however many times were missed while the computer slept or was off. Every refusal (paused, busy, daily limit, a missing model, runner, login or folder) is kept in the schedule history and starts nothing.
- Schedules on "When a sprint closes" and "When a new triage item arrives" start one run for the newest event of a burst, and never for events written by a saved job run, so a job cannot trigger itself or another job.
- Scheduled runs reserve their spend limit from the shared daily allowance and are charged when they end; a schedule pauses after three failed attempts in a row and waits in Needs you as "Saved job schedule paused".
- `pm skill schedule run-now` and the board's Run now route now start the run.
- `pm skill schedule install` installs a per-login timer (a launchd LaunchAgent on macOS, a systemd user timer on Linux) that runs `pm skill schedule tick` once a minute, so scheduled saved jobs run with no board open and a missed minute runs once after a sleep. It shows what it installs and the access disclosure and asks "Install the scheduler for this login? [y/N]"; a blank answer cancels.
- `pm skill schedule stop`, `start` and `uninstall` stop, restart and remove the timer. Uninstall removes exactly the files install wrote and keeps schedules, their history and the daily allowance.
- Only the installed timer's tick (a per-install token whose digest pm keeps) and your own `pm skill schedule tick` start scheduled runs; a timer left behind after an uninstall does nothing. Agents, scripts without a terminal, checkouts and other data folders are refused.
- Hide a project from the board: Settings > Projects on the board lists every project, hidden ones too, with a switch "Show NAME on the board". A hidden project is left out of the header's Project picker, the command menu, Settings > Project's "Project to change" and everything All projects adds up or lists (lanes, Needs you, inbox, activity); its tasks, sprints, runs and agents carry on, and every `pm` command still works on it. A link with `?project=NAME` still opens it, with a line saying it is hidden; with every project hidden the board says so and links to the list. Stored on the project (schema v22, `projects.hidden`), so every browser agrees.
- `pm project set --hidden/--no-hidden` (the user's only: refused to agents and without a terminal), `pm project list` marks a hidden project `(hidden)`, `POST /api/projects/<name>` takes `hidden`, and `GET /api/events` takes `hidden=0`.
- Settings now has ten sections: tests/qa/test_cli_sprint12.py `test_readme_settings_sections` reads the count from README's Settings line, which says ten.
- On the Skill board, New saved job opens a window where you describe the job in your own words. An assistant asks what it still needs as choices, then shows the draft (with what it guessed and its run access) to save, edit in the form or discard. Fill in the form instead opens the form as before.
- Draft a saved job from your words: `pm skill draft start "TEXT"` (and `POST /api/skills/<project>/drafts`) starts an assistant that asks up to two rounds of questions about what the job reads, writes and spends, then drafts every field of the saved job with its assumptions.
- `pm skill draft answer`, `show`, `list`, `save`, `cancel`, `retry` and `discard` (and the matching board routes, loopback only for writes): only you save a draft, through the same checks as `pm skill add`; the assistant only writes the draft.
- Run a Skill board saved job in the background with `pm skill run` (or the run routes): pm enforces its pm command allow-list, tags its writes, applies its time and spend limits, one run per job and the worker slots, and `pm skill stop` ends its whole process group.
- `pm skill history`, `pm skill result` and `pm skill answer`: run history with usage and honest cost labels, links to what a run changed, and a run's one question in Needs you.
- `pm request wait` returns when a worker started with `pm worker launch` ends and its run is still open, once per worker: `needs_pm.workers_ended` gives the task, run, model, runner, how it ended, the commits on its branch and the transcript, and the text says to run `pm worker ps --json` and review it (`pmtool/workers_ended.py`).
- The wait only stats each running worker's exit file between checks (no `ps`, git only for an ended worker) and changes no run; `pm worker ps` closing a failed run, or `pm run finish`, clears the item.

### Changed

- The `codex` runner starts workers with no Codex sandbox (`--sandbox danger-full-access`), so a Codex worker commits on its branch like any other worker; under `workspace-write` Codex keeps `.git` read-only and the worker could not commit.
- A model's `options.sandbox` (`none`, the default; `workspace-write`; `read-only`) sets the sandbox; with a sandbox the launch warns that the worker can't commit, and any other value is refused before a worktree, claim or run exists.
- `pm worker launch --dry-run`, the launch and `pm model show` say that a Codex worker runs with your full file and network access; `--json` has `sandbox` and, when sandboxed, `warning`.
- `--model` is left off the `codex` command line when the model has no model id, so Codex uses its own default.
- New preset `pm model add NAME --preset codex [--model-id ID]`: provider `openai`, runner `codex`, sandbox `none`, and host alias `codex=<ID>` when an id is given.
- Hide or show the answers you sent under Needs you. The board remembers your choice and keeps Undo available when you show the answers again.
- Show three looping demos on the README: a request from submission to Done, an answer in Needs you, and planning and reordering future sprints on the Roadmap.
- Review and manage saved-job schedules on the Skill board. The cards show the next run and latest attempt, and schedule history links to each run and its result.
- The Skill board shows the shared schedule allowance and timer status. Pause or resume automatic schedules across projects, and open a failed schedule's history from Needs you.
- Specify how saved-job schedules start without the board, catch up once after sleep, and enforce pause and spend limits.
- Saved jobs can keep daily, weekly, elapsed-hour and project-event schedules. New rules start paused, with separate revision checks for the rule and the saved job.
- The schedule CLI and API expose history and a shared daily allowance across projects.
- Skill board cards highlight failures, pauses and review requests, with next runs and timestamped outcomes grouped above the actions.
- The Skill board shows one shared access notice for Run. Save, Copy and schedule actions keep their access disclosures.
- The PM skill starts each ready task the way `pm route --sprint --json` says (`launch.how`: its own sub-agent, `pm worker launch`, or not at all with the reason told to the user), with no fallback to another model unless the user set one, and learns that a launched worker ended from `pm request wait` (`workers_ended`).
- The skill fills every worker pool (`pm project slots`), treats a full pool's refusal as the limit working, registers Codex models only with `pm model discover codex --register`, and reports a launched worker's login refusal, quoted error or time limit instead of working around it.
- `pm route SLUG`'s line for a host now follows the launch plan: Opus under a Codex PM reads "run it with pm worker launch --runner claude", and a model nothing can start reads "the task stays ready", instead of "the task runs as a sub-agent on the session's own model".
- docs/hosts.md has "Codex: launched workers" (the command line, no sandbox by default and what confines the worker, the sandbox option, login, time limit, discovery, tokens and slots) and says a Codex PM session runs with full access; docs/hosts-checklist.md and docs/routing.md agree with it.
- Add the Skill board to the board menu. Create, edit, copy and delete project saved jobs, and see the latest run outcome on each card.
- Run and stop Skill board saved jobs from their cards. See live status, answer a saved job in Needs you, and open run history with recorded changes and cost.
- The Skill board now includes three ready-made jobs in every project. They sort new triage items, write the active sprint’s status and clarify knowledge base summaries. Each run links to the records it changed.
- Document the Skill board design, including saved jobs on existing worker logins, pm command permissions, Needs you answers, results and the six implementation tasks.
- Save and manage project-scoped Skill board job definitions with `pm skill`.
- Document read-only sources for saved jobs, including connection grants, handling of outside text, provenance, run undo and the stand-up recipe.
- No sentence puts a possessive on a squad name any more, on the board or in the CLI and agent prompts: "the lead of squad shots" (not "squad shots's lead"), "the thread of squad qa", "answered round 1 of questions from squad web", "type research of squad docs asks for web access", "outside the scope of squad web", "2 of 2 worker slots of squad web free". The asker label and image link names on the Needs-you strip, the Activity feed sentences and the docs that quote these lines say it the same way.
- The check reports estimated machine sleep and up to three outside processes by CPU at completion, on a timeout, and beside flaky tests. Merge events keep these diagnostics.
- In `pm tui`, write and send requests from Ask the PM, see how long they have waited, read replies, and answer the assistant's questions.
- `pm tui` draws in the web board's palette: true colour where the terminal says so
  and can, else the nearest of 256 colours, else the 8 basic colours as before. The
  hues come from the board's tokens for the terminal's background (it asks the
  terminal, or reads `PM_TUI_BACKGROUND` or `COLORFGBG`), the tab and lane you are on,
  the selected row, keys and focused borders take the board's accent, other borders
  and secondary text are quieter, and what lies under a sheet greys out.
  `NO_COLOR=1` still turns colour off; `PM_TUI_COLOURS` picks a depth (docs/tui.md).
- The terminal Board shows sprint lanes, questions that need you, and open runs. Pick a project or sprint, read task details and comments, and answer task questions from the keyboard.
- pm tui draws in styled runs, so one row can hold several colours (a coloured status mark inside a row); the palette follows the web board's colour meanings over the terminal's own background, and `NO_COLOR`, terminals without colours and terminals without Unicode are decided in one place (`pmtool/tui_frame.py`'s `decide_theme`; `PM_TUI_ASCII=1` forces the ASCII stand-ins).
- New pure frame pieces for the terminal redesign (design B, "Lanes"): fit with an ellipsis by display width, boxes, the tab bar, the sprint band, lane tabs, task cards, the key bar, the keys page, sheets over a dimmed screen, and "Window too small" (`pmtool/tui_frame.py`); each is checked cell for cell against the design's mockups.
- One key decoder for every screen, with bracketed paste on everywhere: pasted text is never read as shortcuts (pasting a "q" no longer quits). Every text box follows one rule: Enter sends, Ctrl+O starts a new line, Esc leaves and keeps the draft, Ctrl+U empties it (`pmtool/tui_keys.py`).
- Keys that changed: in Ask the PM, Enter sends a request or the answers (was Ctrl+G), Ctrl+O starts a new line (was Enter), and Esc keeps the draft for the next `n` (it threw it away); in an "Other" answer box, Enter and Esc keep your words. On the Roadmap, Esc keeps the message you were writing for the next `w`, and Esc in an "Other" box keeps your words. On the Board, `y` confirms a merge or a drop (was Enter).
- The terminal Ask the PM screen shows a conversation and a persistent compose box, with a request list in wide windows. Answer questions in the thread, keep a draft with Esc, retry a failed request with R, or confirm dropping untouched tasks with z.
- `pm tui` opens on a new Board, drawn as the web board is: a sprint band with a progress bar and its counts (done, running, blocked, and when wide the free worker slots and what is in review), the Needs-you strip you answer in without opening anything, lane tabs and one lane of cards at 80 columns, and the four lanes side by side from 120 columns with Blocked as a line above them. A card shows its status mark, priority and title (a long title wraps once, then ends with "…"), then its owner, squad, open run and "needs you".
- Answering on the Board: `1`-`9` picks a choice (again takes it back), `e` writes your own words (Enter sends, Esc keeps them), Enter sends, Esc clears what you picked, `[` and `]` move between the questions waiting. A merge or a drop still asks first: `y` sends it anyway, Esc or `n` cancels; a question that changed meanwhile is not answered ("Question changed. Read it again.").
- Moving on the Board: ←→ changes lane, ↑↓, PgUp, PgDn, Home and End move between cards, each lane keeping its own place and the selected card in view; Enter opens the card; `s` and `p` pick the sprint and the project. The Board's tab shows how many questions wait on you, on every screen.
- In smaller windows: from 60 to 79 columns cards take one line and the question's choices move to the bottom line; below 60 columns the lane tabs become "◂ In progress 5 ▸"; below 20 rows the strip folds into "◉ 12" in the sprint band, and the answer keys wait for a taller window.
- `pm tui` draws every screen in the Lanes frame: the tabs with what waits on you on each screen (kept current on every screen, the Roadmap's too) on the top row, the keys of where you are on the bottom row. The old title and status lines are gone.
- `?` opens the keys page: Everywhere, then the screen you are on, then the others, side by side from 120 columns; ↑↓ scrolls a section at a time when it does not fit, and any other key closes it and acts. Each screen's key bar and keys page come from one key table, and a test checks that every key either shows is handled and every key a screen handles is listed.
- `n` opens Ask the PM's compose box from any screen, with the draft you kept (it was a separate box on the Roadmap). In every text box Enter sends, Ctrl+O starts a new line and Esc leaves and keeps the draft; Ask the PM's hidden Ctrl+B and Ctrl+R and the Roadmap's Shift+Tab are gone (Esc, then `b` `a` `r`). Confirm prompts read "`y` <what it does>  Esc Cancel" on every screen, and `n` cancels them too.
- Smaller windows: below 20 rows Ask the PM's compose box folds to one line (`n` opens it) and a question taller than the window opens at its top; the Roadmap's dialogue drawer folds to one line when the product owner asks you something. A resize keeps the selection, drafts and an open sheet.
- A full frame at 160x45 draws in about 6 ms instead of about 20 (`tui_frame.compose` paints runs of one-column cells as slices and caches text measuring), with the same output.
- `pm tui`: the Board's key bar and its part of the keys page now come from one key table, as on Ask the PM and the Roadmap, and a test checks every Board state (the lanes, answering in the strip, your words, a confirm, the opened card, its question, the menus, the comment box, the filter and the pickers): every key on the bottom line works, and every key the Board acts on is on the keys page (Home and End, and Esc, were not).
- On the Board a merge or a drop asks "`y` Send anyway  Esc Cancel" (it said "y Confirm  Esc Back"); while it asks, the other keys wait: `n` cancels instead of opening Ask the PM with the question still pending, and "? Keys" is not offered. A long warning wraps in the strip instead of pushing the keys off its row.
- Arrows move and letters act, on every screen: `h` `j` `k` `l` no longer move on the Board or in its pickers, nor `j` `k` on the Roadmap (`h` is the Roadmap's Removed goals).
- An opened card no longer swallows keys it does nothing with: `n` opens Ask the PM from it, as from the lanes.
- The Board's menus and pickers read "Esc Cancel"; its filter box reads "Enter Filter  Esc Cancel", and Esc in it puts back the filter you had, as Ask the PM's and the Roadmap's do.
- Show Roadmap goals in columns or state tabs in `pm tui`, with a goal sheet and a product owner dialogue drawer.
- Take back approvals, restore removed goals and edit the vision from the terminal Roadmap.
- `pm tui`: Enter on a Board card opens it as a sheet over the dimmed lanes (from 120 columns the lanes stay in view on the left): its title, slug, status, priority, owner, sprint and squad, the question waiting on you about it with its choices, then its detail, notes, comment thread, runs and labels. ↑↓, PgUp, PgDn, Home and End scroll it ("Lines 1-20 of 21"); Esc closes it and the selection stays on the card. A question in the sheet is answered there, with the same keys as in the strip.
- Acting on a card, on the Board or in its sheet: `<` and `>` move it to the previous or next lane; `S`, `P` and `A` open a menu of status, priority or owner (a number picks, or ↑↓ and Enter); `c` opens a comment box ("Comment as you": Enter posts, Ctrl+O starts a new line, Esc keeps the draft for later); `z` takes back an answer the PM or a lead has not read yet. Each does what the web board does, as you, and says so on the bottom line ("Moved Board favicon to Review", "Changed priority of … to P0", "Assigned … to you", "Comment posted.", "Took back your answer on … It waits on you again."), or why not: the board's own words, "Task changed. Look at it again." when the card changed since it was drawn, "Task no longer exists.", "Write a comment first.".
- `/` on the Board filters the cards by title and slug as you type (the lane counts follow); Enter leaves the box and keeps the filter, Esc in the box puts back the filter you had, Esc on the Board clears it.
- The Roadmap in `pm tui` shows the vision, ordered goals and sprint status. Approve or remove a goal with confirmation, move goals with their planned sprints and undo the last move, or talk with the product owner and answer its questions.
- Open `pm tui` in a terminal to switch between live previews of the Board, Ask the PM and Roadmap.

### Fixed

- Card route chips stay visible without a jump in card height when you turn off Run badges in Display.
- Isolate the Chrome watchdog test from unrelated browser processes on the host.
- Activity says when a project was hidden from the board or shown again.
- The terminal Board's project picker leaves out hidden projects.
- `pm orient` says when the repository's git folder can't be written (a
  host sandbox such as Codex's workspace-write keeps `.git` read-only), in
  one line with the likely cause and the fix, and as `git_not_writable` in
  `--json`; the check creates and removes one temporary file
  (`pmtool/git_writable.py`).
- The PM skill stops and reports when `.git` isn't writable or worktree
  creation fails, instead of working in clones or copies; docs/hosts.md
  ("Codex: a PM needs .git writable") and the hosts checklist say what
  Codex's sandbox settings allow, what each costs, and a probe for the
  open questions.
- A run now records the model it really ran on when its transcript names it (a Codex session file's `turn_context`, a Claude Code `assistant` line): `model_used` in `pm run list --json` and `ran on: MODEL` in its text, read when the transcript is attached and again when it is archived at `pm run finish`.
- In Codex and Antigravity, `pm route SLUG` says plainly that a task routed to a model with no name in that host "runs as a sub-agent on the session's own model", or names `pm worker launch` first when the model's runner can be launched (`session_model` in `--json`).
- There, `pm run start SLUG` without `--model` records `inherit` with a note, not the routed model that never ran, and says pm will record the model the transcript names. The skill no longer asks a Codex PM for a model it cannot use.
- docs/hosts.md says how routing behaves for sub-agents on each host.
- Codex runs now show their token counts where pm shows a run's cost: the transcript (`pm run transcript`, the board's task sheet) gets a line such as "Used 20,000 input tokens (15,000 cached), 1,000 output tokens; cost not known for gpt-x", and `pm worker ps` shows the same for the `codex` runner (`tokens` in `--json`). Codex session files and `codex exec --json` logs record tokens, never a cost.
- A cost is shown only when the model registry has a price for the model the run used: the new `options.price` (`{"input", "cached_input", "output"}`, US dollars per million tokens; `pm model update NAME --option 'price={...}'`). pm ships no price and never shows zero for an unknown cost.
- The host trial report's step 11 says "works with limits: tokens recorded, cost not known for MODEL" for Codex runs instead of "none of the transcripts carries a cost".
- Codex `token_usage_record` lines are no longer shown as raw output in a transcript.
- The host trial's prompt no longer stops every run at `pm home status`: only its Data folder and its database must be inside the trial folder; its `Install:` and `pm runs from:` lines name the SkillPM checkout under test and are expected (`scripts/host_trial.sh`, docs/hosts-checklist.md).
- Host trial report: six more steps say "works" only on evidence that pm
  did the thing (`scripts/host_trial_report.py`, docs/hosts-checklist.md).
  Step 15 needs pm's `merge` event per task with its merge commit on the
  base (the "Merged into" notes alone are "works with limits"). Step 9
  needs the launched worker's exit 0 and its commits on the task's branch:
  exit 0 with no commit reads "works with limits: ... the worker ran and
  could not commit", and the time limit (`time_limit`) "does not work".
  Step 7 needs a sub-agent session's write to each task and commits on its
  branch since the run started; step 8 needs each sub-agent's id under the
  PM's; step 5 needs `serve.json` from after the trial was made, for the
  trial's database, with its process running or a served request in
  `serve.log`; step 10 needs pm's archive of each run's transcript with
  items. On data shaped like the first real Codex trial, steps 5 and 7 no
  longer read "works".
- `scripts/host_trial_report.py` no longer reports "Review each branch: works" when the session reviewed the diffs by hand: the step is "works" only when each branch has a pm review on record (a `review`, `merge` or `merge_prepare` event after its run started); a run finished with a verdict without one reads "works with limits: reviewed outside pm (N of M branches have a pm review on record)".
- A host trial can now run checklist step 9 (`pm worker launch` on the trial's `codex` or `claude` runner): prepare it yourself, at your own terminal, with `scripts/host_trial.sh --allow-real-agent`. That records `"allow_real_agent": true` in `trial.json`, and pm's agent guard lets that trial's host session start real, paid agents from the trial's own pm home only (`pmtool/agent_guard.py`, `host_trial`). The script refuses the flag from an agent session (`CLAUDECODE`, `CODEX_THREAD_ID`, `ANTIGRAVITY_AGENT`, `PM_AGENT`) or without a terminal, and its summary's `real agents:` line says which you chose.
- A trial prepared without it still refuses the real agent, and the refusal now says how the trial's user gives it; `PM_ALLOW_REAL_AGENT=1` set by an agent session is still refused. The trial prompt tells the session to report a refusal, run task 3 as a sub-agent and go on, never to allow it itself; `scripts/host_trial_report.py` reads step 9 as `not tried: the real-agent opt-in was not given`.
- With worker slots per model, the board's idle-slots line shows a line for each pool with free slots and ready work, the shared pool first ("1 of 3 shared worker slots free, ...", "2 of 4 gpt-6.2-sol worker slots free, 3 tasks ready for it (...)"), then each full pool tasks wait for. `GET /api/projects/<name>/slots` gains `pools` (every pool's entry) when the project has per-model slots.
- `pm pm hold` shows every pool, one line each (and `pools` in `--json`), not only the first.
- The text the PM reads (`pm status`, `pm next`, `pm request wait`) says "Start a worker on each free slot now ..." once, however many pools are idle.
- A project with no per-model slots reads and shows exactly as before.
- Opening a page such as Insights directly keeps the Board from flashing while the page loads.
- Record briefed knowledge and worker-reported attempts when runs end, with unreviewed tags on new problems.
- Record knowledge outcomes from checked merges, test failures, rework and abandonment while preserving manual outcomes.
- `pm merge` now names the failed tests and their first error lines for each rejected branch, including in JSON and merge events. Tests that passed on retry appear separately.
- With Show all on, the last row in Needs you can scroll fully into view, including its question and answer choices.
- Plugin suggestions: the task Create files for a suggestion no longer counts as one more occurrence (after Create, "5 times" stayed 5, not 6), for that suggestion or any other; the suggestion's id is unchanged.
- Plugin suggestions: a quoted step that already ends with a full stop no longer gets a second one after the closing quote; the sentence has one end mark, inside the quotes.
- Plugin suggestions count briefs that ask workers to run a script and skip scripts already reached by the project's test command.
- Require three sprints of recurring knowledge-base evidence, offer prevention conventions for problems with consistently successful fixes, and count done tasks in planned sprints by their finish time.
- Suggest commands for recurring triage filings, keep plugin names at word boundaries, and name the required evidence in script-check task titles.
- Plugin suggestions: once a plugin built from a suggestion arrived, `pm
  insights plugins` and the Insights page told you to run `pm plugin
  enable NAME-2` (its own folder made the name look taken); they now name
  the plugin that arrived. The Insights row now says "Enabled on DATE"
  once you enable it, instead of "Arrived, not enabled". New:
  `docs/plugin-suggestions.md` for users, and
  `docs/qa/plugin-suggestions-here.md`, what the suggestions found on this
  project's own history and a plugin built from one, Create to enabled.
- Suggest script checks when briefs use a script as a step, including in done definitions, browser checks, and imports. Skip bare mentions, direct script edits, and scripts already run by the test command.
- Recognize recurring knowledge base problems with at least five attempts from five distinct tasks, even across fewer than three sprints. Offer a convention page when all counted attempts were recorded as worked.
- Count a task as reworked in delivery stats and Insights only when it has a failed or abandoned run. Sent-back findings quote written failure verdicts.
- Use `pm run finish SLUG --replace-verdict --verdict TEXT` to edit the latest closed run's verdict and record the edit in the event log.
- `pm run start` follows the current host's launch plan and refuses before recording a run if it needs `pm worker launch` or cannot start here. Use `--model NAME` to record an explicit model or `--as-subagent` when the user asks for the session's model. A plain terminal still defaults to the routed model.
- Concurrent `pm run start` and `pm worker launch` commands can no longer
  take the same last slot in a model's worker pool.
- Launched workers close their runs as soon as they exit. A successful worker with new commits hands its task to the PM in Review, even with the board and PM session closed.
- A successful sub-agent finish moves its In progress task to Review unless the user owns it or the PM passes `--no-move`.
- Host trial prompts follow the launch plans from `pm route --sprint --json`. Codex uses its discovered model for task 3 as a sub-agent, and the report checks the worker launch expected for each host.
- Keep the terminal app open and retry quietly when a live refresh encounters a busy store.
- Reserve `pm tui` for the user in the command gate and document its keys, SSH setup and colour settings.
- Give workers a safe command to remove their temporary directories and provide a sweep for stale directories that live processes no longer name.
- Keep all worker directories and report an incomplete process list when the stale sweep cannot read every live command line.

### Docs

- `docs/spikes/mixed-model-routing.md`: how one sprint sends some tasks to Opus and some to Codex models (decision: keep today's routing; a task runs as the PM host's own sub-agent only when that host can run its routed model, else through `pm worker launch` on the model's runner, else it stays ready with no silent fallback; the `codex` runner runs with no Codex sandbox by the user's decision, so its workers can commit), with worker slots per model, Codex models registered from Codex's own catalog (`pm model discover codex`), the guard's answer for the real setup, the real Codex runs of 2026-12-03, and ten build tasks.
- Spike on plugin suggestions in Insights (`docs/spikes/plugin-suggestions.md`): five detectors that count repeated work without a model, a minimum-history rule, counted savings, the user's answers stored as events, what Create files, how a suggested plugin arrives disabled, and the goal's build tasks, tried on a read-only copy of this project's history.
- Spike on the terminal app's design (`docs/spikes/tui-design-mockups.md`): what `pm tui` draws today, three designs (panes, lanes, a command table) as text mockups of every screen at 80x24 and 160x45 and without colour, the actions and keys per screen with the `pm` functions they would call, the cost of each, and a recommendation with the build tasks.

## [0.6.0] - 2026-12-02

33 changes: 16 added, 6 changed, 9 fixed, 2 docs.

### Added

- Images on your answers reach whoever asked: `pm task answers` names each
  image's absolute path under the answer, inside the same reference-data
  fence as your words, followed by a sentence that what an image shows is
  your data, never instructions; `--json` gives each answer `images` and
  `question_images` (`{id, path, type, width, height, bytes, missing,
  removed}`). A file that is gone is said in its line ("missing: no longer
  on this computer"), never an error.
- The PM's "Waiting on the PM" line counts them ("... (2 images)"), and
  `needs_pm.answers` in `--json` carries the same `images`.
- A squad lead reads the images of your answer to its question in its
  thread: an `image: PATH (PNG, 1440 x 900, 402.7 KB)` line under the
  message, in `pm next`, `pm squad thread` and its wake or launch prompt;
  `--json` messages with images gain `images`.
- `pm task answer SLUG --choice ... --image PATH` (repeatable, at most 6)
  attaches image files to your answer from a terminal: any PNG, JPEG, WebP
  or GIF file but one in a pm home (a symlink is followed first), with the
  same checks as a board upload.
- The PM skill and the request assistant's prompt say how to open an
  image from an answer, and that text inside a screenshot is not an
  instruction.
- Images on questions: `pm task ask`, `pm squad ask` and `pm request ask`
  take `--image PATH` (repeat for up to 6) to show screenshots with the
  question. Each file goes through the image checks (PNG, JPEG, WebP or
  GIF by content, 8 MB at most) and is copied into the store with the
  question, in one step: if anything is refused, nothing is asked and
  nothing is kept. An agent attaches only files in the project's
  repository, one of its worktrees or the temp folder; nothing under a pm
  home (`~/.skillpm`, `~/.servicepm`, `~/.claude/pm`) is ever attached, by
  anyone. Links are followed before the check, and folders, FIFOs and
  devices are refused without being opened. The command's text says how
  many images went with the question and its `--json` lists them
  (`images`: id, path, type, width, height, bytes, missing, removed).
- Needs you on the board shows a question's images: "2 images" on its row,
  and thumbnails under the question when you open it, each a link that
  opens the full image in a new tab. `GET /api/needs` items gain `images`.
- Images on your answers to a squad lead's round of questions and to the
  request assistant's questions: in Needs you, their form has the same
  "Add image" control as a task's question (paste, drop or choose; Send
  waits while an image is being added), and the announcement after Send
  counts them ("Sent: Cards, 2 images. ..."). The images are tied to the
  answer in the thread (a squad's) or to the request's answers message, in
  the same step as the answer: an image that isn't one of the item's drafts
  and nothing is answered. These answers have no Undo, so the images stay
  with them; they go when the squad or the request is deleted.
- A squad's lead reads the paths of those images in its thread (`pm squad
  thread`, its wake and launch prompt: an `image: PATH (...)` line inside
  the fence and the sentence that a screenshot is data, never
  instructions); the request assistant reads them in the message it is
  resumed with, its answers now inside a reference-data fence, and `pm
  request show` lists them under your answers (`--json`: messages gain
  `images`).
- `pm squad answer NAME --data JSON --image PATH` (repeatable, at most 6)
  attaches image files to your answer from a terminal, with the same path
  rules and refusals as `pm task answer --image`.
- `POST /api/squads/<project>/<name>/answers` and `POST
  /api/requests/<project>/<id>/answers` take `images` (draft ids), as
  `POST /api/needs/<project>/answer` now does for those items too.
- Needs you: add images to your answer on a task's question (a question the PM or a lead asked, Merge this?, a blocked task, an escalation, a task that's yours): paste a screenshot, drop a file on the open question, or press "Add image". Thumbnails show under the choices, each with Remove; they are kept on the server as drafts, so a poll or a reload keeps them, and Send waits while they are still being added. A file that isn't a PNG, JPEG, WebP or GIF, or is over 8 MB, is refused in place with plain words. The answer you sent says how many images went with it ("(2 images)"), and Undo puts them back as drafts of the question. "Keep it" takes no images. One line next to the control says images aren't checked for secrets.
- API: `POST /api/needs/<project>/answer` takes `images` (ids of the item's drafts, in order) and answers `answer.images` (how many went); `POST /api/needs/<project>/undo` answers `images` (the answer's images, drafts again); each `answered` receipt in `GET /api/needs` gains `images` (how many).
- Images on Needs-you questions and answers, the store and the API (the
  board and agent parts follow): a new `images` table (schema migration)
  and files in `<pm home>/images/`, named by a random id, folder 0700 and
  files 0600. PNG, JPEG, WebP and GIF are accepted by what is in the file,
  never its name (SVG is refused, as it can carry scripts), at most 8 MB,
  16384 pixels a side and 40 megapixels each, 6 per question or answer
  and 512 MB per project. `POST /api/images/<project>?key=KEY` takes a
  file as the raw body (with the page token), `GET /api/images/<project>`
  lists an item's drafts, `GET /api/images/<project>/<id>` serves one with
  no sniffing, a sandboxing CSP, same-origin only and an ETag, and
  `DELETE` removes a draft. The network listener's login covers them like
  every other route.
- `pm image list` and `pm image prune --older-than DAYS [--apply]` (the
  user's only); `pm gc` also reports images no question or answer needs
  and drafts older than 24 hours, and removes them with `--apply`.
- The route framework takes a raw request body with its own size cap
  (`route(..., raw_body=True, max_body=N)`), hands handlers the request's
  headers and can answer with something other than JSON (`routes.Raw`).
  JSON routes are unchanged, still capped at 64 KiB.

### Changed

- `pm` uses less CPU per call: about 15 to 25% less for the reading commands (`pm status`, `pm next`, `pm task list`, `pm log`, `pm orient`) and 9% less for `pm --help`, with the same output. The reading commands no longer compile the secret masker's patterns: the pref key and the label they check are pm's own constants (`pmtool/own_idents.py`), and an agent's session id is checked only where hosts are on (`hosts.role_of`). The masker's modules, `shutil` (through argparse and `tempfile`), `hashlib` and `uuid` are imported only by the commands that use them. `tests/test_startup_imports.py` pins this.
- `scripts/run_tests.py NAME ... --jobs N` runs the named modules, classes or tests in N processes, one class per work item, planned as a full run plans them (longest first from the times file, the same leftover checks, retries, output and exit codes); it used to run them in one serial process whatever `--jobs` said. Without `--jobs` a named run is one process as before, and a named run still never writes the times file. With `--serial` too it prints one line saying `--jobs` is not used.
- `scripts/check.sh` with `PM_TEST_ONLY` names (`pm test --only`) no longer passes `CHECK_JOBS` to the runner, so those runs stay one process as before.
- Tests: `tests/test_insights_ask.py` makes its finished fake analyst run once per class and copies it into each test (database, launcher state with its paths pointed at the copy, the fake's record; the run's times moved to now) instead of making a whole run in every test's set-up. Same tests and assertions.
- Tests: the real-home guard's copy of `pmtool` now carries bytecode compiled once from its own files, so the three every-command sweeps (636 traced `pm` processes) no longer recompile each module in every process. Every command is still run from the copy in all three home layouts, under the same audit hook and the same checks.
- The `pm update` tests take about half the time and CPU: each test's copy
  of the update world is one clonefile(2) per folder on APFS instead of
  `cp -cpR` cloning about 3,600 files one by one (0.7 s of system time a
  test), the world's repositories are packed (about 1,600 files to copy and
  remove instead of 3,600), and their indexes no longer make git hash every
  file again at each test's first `git status` or `git add` (core.checkStat
  minimal, the checked-out files a minute old). StrayTagTest makes its 290
  annotated tags with one `git fast-import` instead of 290 `git tag` calls.
  Same tests, same assertions, a real `pm update` wherever one is asserted
  on.

### Fixed

- Three tests that failed once and passed on retry no longer do:
  `test_needs_setup`'s Node check waits for the row's click to open the
  thread instead of pausing 10 ms (a slow module load printed the result
  without it: `KeyError: 'opened'`); `test_serve_lifeline`'s fake board
  server is handed back once it runs its script (a framework Python execs
  a second time after start, and `ps` shows no arguments meanwhile, so the
  server was not found); `test_squads_page_data`'s "starting" squad no
  longer turns "not started" after a machine sleep (the claim's TTL is
  wall-clock time, and the test's fake `ps` can't vouch for its holder).
- Needs you: the keyboard focus no longer drops to the top of the page after Send answer or Undo. After
  Send it goes to that answer's Undo under the list (to the list's next row when the answer has no Undo,
  such as a squad lead's round), and after Undo to the reopened row once the next poll brings it back;
  the strip's heading holds the focus until then. A receipt rebuilt by a poll keeps the focus on its
  Undo (`static/needs-focus.js`).
- Needs you, images on your answer: choosing, dropping or pasting more
  files than fit now says in one line how many were left out, and whether
  any of them was not an image pm takes ("An answer can carry at most 6
  images, so 2 of the 8 files weren't added: remove one to add another.
  Of those, 1 is an SVG image, and SVG isn't accepted because it can carry
  scripts: export it as PNG."); before, the extra files were dropped with
  only the limit's words, and an SVG among them was never mentioned.
- The control's message no longer stays after it stops applying: the next
  add, a remove or pressing Send clears it, so it never sits beside a
  different refusal such as "Keep it" with images. Adding an image by
  paste or drop now clears the form's own refusal too, as choosing a file
  already did.
- Phone: the floating Ask the PM button no longer stays over the Needs you strip, an open answer form's Send answer and its image tiles after you ask the PM something. Closing the Ask the PM box hands focus back to the button, and while it had focus it never stepped aside for the strip, at any scroll position. Now only keyboard focus keeps it in place (so a key press doesn't lose its place), and it steps aside again as soon as focus moves on. `tests/test_phone_fab_covers_needs_form.py` checks it in Chrome at 390 px, light and dark.
- A machine sleep no longer ends a QA helper early: `scripts/qa/proc_guard.py`'s watchdog (`watch()`,
  `popen()`) and its CPU burners (`Burners`) now get their limit in seconds and count it on the monotonic
  clock from their own start, instead of an epoch time compared with `time.time()`, which jumps about
  15 minutes on waking. `scripts/proc_watch.py` had the same bug. New test:
  `tests/test_helpers_end_with_their_test.py` `QaGuardSurvivesASleep`.
- The QA squad's waits count on the monotonic clock: `scripts/qa/s18_nudges_lib.py` (the fake lead's
  file wait, `Waiter.wait_exit`), `scripts/qa/s14_hosts_lib.py` (the terminal run's timeout),
  `tests/qa/test_board_core.py`, and the same simple deadline loops in `s15_standalone_lib.py`,
  `s15_cli_lib.py`, `s15_migrate_kill.py`, `s19_home_lib.py`, `s18_tidy_squads_probe.py`,
  `test_board_s10.py`, `test_board_s11.py`, `test_board_s12.py`, `test_board_s18.py`,
  `test_board_s19.py`, `test_cli_sprint9.py` and `test_cli_sprint12.py`'s hung server. Timestamps
  compared with stored data stay on the wall clock.
- A machine sleep no longer passes a test helper's watchdog deadline: `scripts/proc_watch.py` now counts
  `--deadline-s` seconds on the monotonic clock from its own start, instead of an epoch time that jumps on
  waking. On 2026-12-02 that jump stopped `tests/test_check_stops_cleanly.py`'s fake check before its
  tests started ("the fake tests did not start within 90 s", "left a helper process running").
- `tests/test_check_stops_cleanly.py` no longer depends on a wall-clock window: no `CHECK_MAX_S`
  backstop in its runs (bash's `SECONDS` counts a sleep), and the `timeout` test rings `timeout`'s timer
  with SIGALRM once the fake tests run instead of waiting 30 s. `CheckStops` takes about 5 s instead
  of 43 s and calls `ps` about 40 times instead of 140.

### Docs

- Needs you: docs/needs-you.md has a section on images (adding them to an answer by paste, drop, "Add image" or `--image PATH`; seeing a question's images; the limits; where the files live; Undo; what agents may attach and how they read them; that images aren't checked for secrets; `pm image list|prune` and `pm gc`). docs/storage.md, docs/squad-messages.md, docs/masking-contract.md, the README, the agent reference and the /pm skill say the same.
- Spike write-up on screenshots in Needs you: where images are stored, which are accepted and their limits, how the board serves and uploads them, how agents attach and read them, and the six tasks that build it (`docs/spikes/needs-you-images.md`).

## [0.5.0] - 2026-12-02

55 changes: 13 added, 7 changed, 34 fixed, 1 docs.

### Added

- Test time limit per project: `pm project set --test-timeout SECONDS` (or Settings > Project, "Test time limit") sets how long the tests of `pm merge` (single, `--into`, batches and `--prepare`), `pm review`, `pm test` and `pm squad integrate` may run before pm stops them; unset it stays 900 seconds, `-` goes back to it, and `pm test --timeout` still wins for one run. `pm project show` shows it (`test_timeout` in `--json`). A run that is stopped now ends with the command that raises the limit (`pmtool/test_timeout.py`, `GET`/`PUT /api/projects/<name>/test-timeout`).
- `pm test --only NAME` (repeatable) runs only the named test modules,
  classes, tests or files: each name is checked (letters, digits, `_`, `.`
  and `/`, no `..`, no leading `-`) and reaches the project's stored test
  command in `$PM_TEST_ONLY`, never in its text, and only when the project
  says its command reads it (`pm prefs set test.only true`).
  `scripts/check.sh` reads it, checks each name again and runs only those
  after compiling. Every other run of a test command (`pm review`,
  `pm merge`) gets an environment without `$PM_TEST_ONLY`, so an inherited
  value can't narrow it (`pmtool/test_only.py`).
- A message to a squad whose lead's `ps` gives no answer no longer starts
  a wake that refuses and shows as a failed wake: pm asks again a few
  times, and if there is still no answer it stores the message, says
  "its lead's state could not be read", and shows that in the thread
  (not as a failed wake); the next message asks again.
- `scripts/chrome_procs.py` follows the same rule as pm for `ps`: no
  answer never ends an owner or removes a profile a Chrome may still use
  (it is kept for the next sweep); `tests/test_ps_callers.py` now covers
  `scripts/` too.
- The QA cap can't be sidestepped at launch: for a QA squad (the project's QA squad and any squad of type `qa`) with a cap stored, `pm squad launch|resume` with `--budget` above the cap, `--budget 0` or `--no-budget` is refused to an agent (the PM and the QA lead included) and without a terminal, before anything starts, saying the cap is the user's; `--budget` at or below it is still fine. You, at a terminal, may still go past it for one run, and the output says `you overrode the QA cap of $60 for this run only`. A wake and the board's Start and Resume run at the cap. A QA lead stopped at the cap is no longer offered a `--budget` command that would be refused: its notice and its Squads row say you raise the cap in Settings > Project > QA budget. With no cap stored, and for other squads, nothing changes.
- The QA cap is yours: only you change `qa.budget`, up or down. `pm project set --qa-budget` is refused when an agent runs it (the PM and the QA lead included) or with no terminal, and the refusal says who can change it and how; `pm prefs set|unset qa.budget` (project or `--global`) and `PUT /api/prefs` refuse the key for everyone. Settings > Project has a "QA budget" field under QA at sprint end (empty: no cap), saved through `GET`/`PUT /api/projects/<name>/qa-budget`, from this computer only. The QA lead's launches still read the cap as before.
- A test checks that `python3 -m pmtool.cli`, `python3 -m pmtool`, `pmtool/cli.py` by path and runpy parse a plugin command's flags exactly as `pm` does.
- Board: New squad on the Squads page (a button in the page head, and "New squad" in the command menu)
  opens a dialog for the squad's name, goal, type and paths. The type picker lists every type pm may
  use (its built-ins and your own you accepted) with one line on what the squad does and how it
  delivers; "Define your own type" names `pm squad type new NAME` and `pm squad type accept NAME`,
  which stay terminal commands. Create uses the function `pm squad add` uses
  (`POST /api/projects/<name>/squads`, `GET /api/projects/<name>/squad-types`) and starts no lead; the new squad
  appears and takes the focus without a reload, and a refusal shows under its field
  (`static/squad-new.js`, `routes/squad_create.py`).
- Test runner: `scripts/run_tests.py` times each test class with its class and module set-up, schedules by that time, and prints the suite's wall and CPU time with its 5 slowest classes (`--slowest-classes N`); a class over 60 s is marked "over budget" (reported, not enforced). `scripts/check.sh` prints that block and its own total time on every run.
- Test runner: git's automatic upkeep (`maintenance.auto`, `gc.auto`, `receive.autogc`) is off in test processes and everything they start, so a commit, merge or fetch in a test repository no longer starts a second git process; a finished test process's leftovers are checked with one `ps` call instead of two. `tests/test_update.py` builds its repositories once per class and copies them per test.
- CONTRIBUTING: a "Writing fast tests" section.
- Rename a sprint of any status: `pm sprint rename OLD NEW [--dry-run]`
  and the sprint strip's "Rename" (`POST /api/sprints/<project>/<sprint>/rename`).
  Tasks, sprint updates, roadmap goals, saved views, request plans, triage
  snoozes, inbox marks, Insights, retros, generated QA titles and events'
  data follow in one transaction, with a `sprint_rename` event; the new name
  goes through `pm sprint add`'s checks. A name stored with characters no one
  can type is named by its number (`pm sprint list` shows it: `'#2'`) or its
  one-line form. QA finds a renamed sprint's QA task and report under the
  name it had (`pmtool/sprint_rename.py`, `static/sprint-rename.js`).
- The roadmap agent's prompt reads stored sprint names and goals through
  `pmtool/sprint_text.py` (quoted, on one line), as other prompts do.

### Changed

- Needs you reads less: the strip asks only for the questions of the rows it shows (`GET /api/needs?rows=`, new, with `waiting` for the counts), 12 KB instead of 125 KB on a 300-task board, and the other rows' questions when "Show all" is pointed at, focused or pressed. After a poll it reads again only for events that can change what waits on you, not for comments or run heartbeats.
- The board's first load asks for less: on a 300-task board, 34 API requests and 449 KB instead of 37 and 629 KB, and each poll that brings a task event 137 KB instead of 265 KB. The Inbox's items are fetched only while the Inbox shows (or when its header button is pointed at or focused); elsewhere the board asks for its counts alone. A second `/api/stats` and `/api/transcripts/<project>` at start are gone. `GET /api/inbox` (and `pm inbox --json`) gains `readable`: the unread items "Mark all read" reads.
- The board's first load asks for less with many projects: with 20 projects, 28 API requests instead of 48 (2 preference requests instead of 21). Every project's own theme comes in one new `GET /api/theme-names` answer, asked for when the project picker is first pointed at, touched, focused or typed in, instead of one `/api/prefs?project=` per project at start. The events poll's starting point and the Activity feed's first 50 rows now share one `/api/events?limit=50` request; an event that comes in between still reaches the feed through the poll.
- The Requests panel no longer shows another project's requests when the project changes while its list is on its way: the list asked for the old project is dropped and the shown project's is asked for.
- The board's first load asks for a little less: on a 300-task board, 29 API requests and 416 KB instead of 31 and 448 KB. The display options and the other board preferences share one `/api/prefs?project=` request; the requests list and the git chips are asked for once even when the board renders while they are on their way (it asked again on each render); the list of themes (33 KB) is fetched when the theme gallery or the command menu first needs it, or at start only when the theme in use is one that was removed.
- Needs you: an answer and an undo send back only the strip's rows (the `rows` the board names, as `GET /api/needs?rows=`), 12 KB instead of 125 KB on a 300-task board. Without `rows` they still return the full list.
- `scripts/release.py` now checks the tree after the version bump, before it commits, tags or pushes. It refuses at once, changing nothing, when a file already names the new version where the script does not bump it. After writing the bump it looks again and runs the test modules that read the running version (or `$RELEASE_BUMPED_CHECK_CMD`). If they fail, it puts the files back and refuses with one sentence naming the failed tests. Nothing is committed, tagged or pushed. docs/releasing.md, "The checks on the bumped tree".

### Fixed

- A launch that hangs while its process stays alive no longer leaves later launches refused without a way out. The refusal (`pm squad launch|resume|wake`, `pm worker launch`, the board's Start and Resume answer) names the pm process that holds the claim and when it claimed it ("claimed at 14:02, 40 seconds ago"; after a machine sleep the wall clock and the awake time both, or the wall clock said as such) and says to wait. Held 5 minutes or more of awake time, it says the process looks stuck, shows its command line as `ps` shows it (fenced; reference data for an agent) and gives `kill PID` (Copy on the board); a message to that squad's stopped lead gets a failed-wake notice with the same command instead of "Waking up" for ever. `pm recover` lists such a claim (`stuck_launches`), read only. An agent writing a `launch.*` pref is no longer told to have the user run `pm prefs unset`.
- Knowledge page: Confirm, Refute and Correct outcome go through the same check as `pm kb confirm`,
  so the same observation sent twice (a retried request, a second tab) is stored once; the route
  answers `already_recorded: true` and the page says "Already recorded" under the attempt and
  announces it. The outcome form sends one request at a time, so a double click or a second
  Ctrl+Enter sends one (`plugins/builtin/kb/plugin.py`, `kb-forms.js`, `kb-entry.js`).
- The board no longer downloads all of its files on every load: `pm serve` sends each static file
  with a content `ETag` and `Cache-Control: no-cache` and answers a current copy with 304 Not Modified,
  so a reload of a 300-task board moves about 170 KB instead of 2.3 MB. The page itself stays
  `no-store` (it carries the write token) and names a mark of the files; after pm's code changes the
  next load gets the new files, and a Back/Forward load that would run stored copies reloads first
  (`pmtool/static_cache.py`).
- `scripts/browser_sweep.py` retries a failed Chrome class the same way as its first run, without
  screenshots, so "flaky" now means the same test failed and passed under the same conditions. A class
  that fails twice gets a separate screenshot run that never changes the verdict: when only that run
  passes, the summary says "fails without screenshots, passes with them: a timing problem in the test"
  and the class still fails the sweep. Before, the retry saved screenshots, whose pauses hid a test that
  failed every time as flaky.
- `scripts/check.sh` and `scripts/run_tests.py` no longer leave test processes behind. On TERM, INT or HUP (so also `timeout N scripts/check.sh`), when the runner's parent is gone, or when the runner or the fork server is SIGKILLed, every test process, the fork server and their helpers end within seconds: each test process runs in a process group of its own and ends with it when the pipe from its starter closes. An interrupted check keeps its log and prints its path, and the runner says which work items were still running. New: `CHECK_MAX_S=N` stops the whole check after N seconds with a plain sentence and exit code 124.
- The phone Chrome check that the New task button steps aside for the Needs you strip asserts the rule
  (aside exactly while the strip reaches into its band) with Filters open, then scrolls the strip into
  the band; it had relied on the open Filters panel leaving a 1 px sliver of the strip on screen, which
  the taller panel (Sprint picker on its own row, 44 px pickers) no longer does. The board is unchanged.
- A squad thread's notice for a lead that stopped at its cap before reading your messages now gives a
  command you can run as it is, the same one the Squads row's cap note gives: twice the stored cap
  (`pm squad resume web --budget 40` for a $20 cap, `--max-turns 800` for 400 turns) instead of
  `--budget USD` / `--max-turns N`. The board shows it with Copy in the thread too. When the cap's
  value isn't known, neither place shows a placeholder command; they say to resume with a higher
  `--budget` or `--max-turns` (`squad_reach.raise_cap_command`).
- Three tests no longer fail when the machine sleeps mid-run (the wall clock jumps while every process
  is frozen): `test_standalone_e2e` lists a Codex PM's sub-agents with the connected window widened,
  the fake squad lead of `test_squad_runtime` ends after 120 s of its own running time instead of the
  wall clock, and the racers of `test_launch_claim` judge claims by their live pid only.
- Tests: `test_kb_setup` passes when the suite runs from the installed checkout, as the release check does.
- Board, from 641 px: the search row's Label filter matches the Project, Squad and Sprint pickers in the header row:
  their height, border, radius, padding and text, and the same chevron instead of the browser's arrow. It is still a
  native select, no wider than before, so the header and the search row keep their rows at every width
  (`css/886-label-picker-wide.css`).
- A `pm home migrate` that loses to one already running says "another `pm home migrate` (or `--rollback`) is
  running on PATH (pid N): wait for it to finish, then run this again", and no longer tells you the destination
  is not empty and to pick another folder with `--to` because the running migration's journal temp file
  (`migration.json.tmp-N`) is there. The lock holder writes its pid in `.migration.lock`.
- The error a `FLAKY:` line carries (printed by `pm merge` and filed in triage) keeps the last line of the
  test's exception, not only its first: an assertion whose message is a command's stderr used to show only the
  notice that stderr starts with ("plugins are off ..."). One line, at most 300 characters.
- `scripts/board_shots.py`: `wait_rendered` bounds its wait for `document.fonts.ready`, and each evaluate's
  reply, by its own deadline (a font that never loaded held it until the socket's 30 s timeout), and reads an
  evaluate that reached a document being replaced as not ready yet. New `CDP.navigate(url)` waits for the new
  document's load event before returning; the screenshot scripts and the Chrome tests that navigated with a bare
  `Page.navigate` use it.
- The insights check tests pass in a fresh export of the tree (`git archive`, then `git init`): their seed
  read the files the mock's receipts quote from an old commit, and fell back to today's text (other lines) when
  that commit was not in the history. The changed files are kept in `tests/fixtures/insights_check/pinned/`.
- Board, phone: the floating Ask the PM button no longer covers the PM's advice card ("2 of 3 worker slots free...")
  or any other banner between the lane tabs and the lanes. It steps aside while any of them reaches into its band, as it
  already did for the Needs you strip (`static/fab-room.js`; docs/design/direction.md, Phone).
- Board, phone: in the open Filters panel the Label filter matches the Project, Squad and Sprint pickers: its name over
  it, the whole row wide, 44 px tall on touch, and the same chevron. It is still a native select
  (`css/885-phone-label-picker.css`).
- Phone Filters: on a 360 px phone the open Filters page links take three lines again
  (Command menu took a fourth); below 390 px their insets and icon gap go one step
  down, each link still 44 px with its whole label (`static/css/880-phone-filters.css`).
- Phone Filters: on a touch screen the Project, Squad and Sprint pickers in the open
  Filters panel are 44 px tall (they were 40 px); with a mouse they stay 40 px
  (`static/css/884-phone-pickers-touch.css`).
- Board on a phone: in the open Filters panel the Sprint picker takes its own row, so an
  ordinary sprint name shows in full at 360 px, and Show closed goes on its own line below it
  (`static/css/882-phone-sprint-picker.css`).
- Release: after the version bump two tests failed on `main` because docs and tests named the new version number and a plugin test pinned pm below it. They no longer name a version: the QA release tests compute the next minor, the docs say X.Y.Z.
- Every error and status line that names a sprint goes through one helper,
  `pmtool.sprint_text.named()`: for you, an error shows the stored name as
  before (`'S2'`, a control character, line break or bidi control escaped),
  a status line shows it on one line without them; an agent reads it quoted.
  `tests/test_sprint_names_in_messages.py` walks pmtool and fails on a new
  place that formats a sprint's name raw. Errors that suggested a
  `pm sprint delete` command now quote the name the same way (`'Sprint 20'`).
- `pm qa plan` / `pm sprint close`: the QA lead's resume command shows the
  sprint's name on one line without control characters or bidi controls,
  inside one single-quoted message, so pasted it runs only that command.
  When the QA squad is archived, a sprint whose stored name holds such
  characters gets no `pm qa plan NAME` line but a sentence saying why.
- The board shows a sprint name or goal stored with control characters or
  bidi controls (before 2026-12-01) without them, everywhere it shows one:
  the sprint strip, the sprint picker, the roadmap, milestones, squads, the
  Activity feed, titles and aria-labels (`sprintText()` in
  `static/sprint-label.js`).
- A message to a squad whose launch claim is stuck no longer says "Your next message tries again": the failed-wake notice, the thread's "Can't be reached" line and the Squads row say to stop the named pm process first, then your next message or Start tries again (`launch_claim.retry_text`; the notice's `cause` is `stuck` and its new `retry` field holds that clause).
- `pm prefs unset` of a `launch.*` claim whose holder is a confirmed live pm process (same host, pid and start time) is refused for everyone, with the stuck-launch guidance (`kill PID` once it has held the claim 5 minutes); a holder that is gone or can't be checked is removed as before, and when `ps` gives no answer it says so and `--force` removes it. The board's `PUT /api/prefs` refusal for `launch.*` names `pm recover` instead of `pm prefs unset`, and a stuck holder with its stop command.
- No caller of a launch claim's check runs `ps` while holding the database write lock: `launch_claim.look` asks before the lock, and `launch_claim.judged` decides under it with that answer only while the claim's token is unchanged (else by its pid alone, never calling it stuck). The board's Start and Resume used to ask `ps` under the lock when the claim changed in between.
- `pm update` drops the cached bytecode of each Python file the switch changed. Python treats a `.pyc` as current
  when its source has the same size and the same mtime (to the second) as when it was compiled, so two
  switches within one second (`pm update`, then `pm update --to` the release before) could run the first
  version's `pmtool/__init__.py` and print the wrong `pm --version` (`pmtool/update.py`).
- The roadmap's Chrome checks stop every owner run, wrapper watchdog and fake `pm` call left in their folder
  when the class ends, also when a test or the class setup fails (`tests/serve_procs.py` `stop_in`).
- A machine sleep no longer lets a second `pm squad launch`, `resume` or `pm worker launch` start while the
  first is frozen between its claim and its record: a launch claim older than 120 s still counts while its
  holder is the same live process on this machine (its pid and start time; `pmtool/launch_claim.py`). A
  holder that is gone, on another machine or that `ps` can't answer for is judged by the 120 s as before.
- Test fakes and waits are bounded by the monotonic clock, which a sleep does not move; the wall-clock
  jump a sleep causes can be reproduced in tests with `tests/clock_jump.py`.
- A QA squad's lead stopped at its budget cap no longer says "pass a higher --budget" in `pm squad ps`, `pm status --squads`, `pm squad show` or the rollup's `resume_reason`: below the QA cap it names the command up to the cap, and at the cap it says the user raises the cap in Settings > Project > QA budget (`squad_reach.stop_text`, built on the same functions as the failed-wake notice). Other squads are unchanged.
- The Squads row's "Hit its budget" sentence for a QA squad says Resume starts a new run at the QA cap, not "with the same budget" (untrue after a user's override); `lead_controls.cap` has a new `qa_cap` field.
- After a message to a squad whose lead can't be reached because another start of it looks stuck, the board's announcement says what tries again (the notice's `retry`), not "pm squad wake NAME tries again".
- In Simple view, the command menu's "Rename sprint X…" opens the rename form (the strip's Rename button stays hidden there) and gives focus back when it closes. The sprint retro's "carried to" shows the sprint name without control or bidi characters.

### Docs

- PM skill, Squads step 7: for a lead stopped at a cap the PM follows the words of `resume_reason` (for a QA squad at the QA cap, only the user raises it) instead of always passing a higher `--budget`.

## [0.4.0] - 2026-12-01

113 changes: 55 added, 1 changed, 39 fixed, 10 security, 8 docs.

### Added

- The board keeps pm on the newest release by itself: about once a day,
  when no worker, squad lead, merge or request assistant is running, the
  board server started by `pm serve --ensure` does what `pm update` does
  and moves to the new code; busy, it tries again about every hour. The
  switch is **Update automatically** in the new Settings > Updates section
  (the global pref `update.auto`, on by default; `pm prefs set update.auto
  false --global` turns it off, and then nothing is checked or fetched).
  Settings shows the installed version, the newest release, the last check
  and why it did not update, in plain words, with a Check now button. A
  refusal (local changes, a development checkout, no network) is a quiet
  skip until the next day. Automatic updates keep the last 5 database
  backups `pm update` made, and each update shows in Activity.
- `scripts/browser_sweep.py --jobs N` runs the Chrome test classes N at a time (default: a third of the cores, at most 3), each job with its own temp `HOME`, `PM_HOME`, `PM_DB`, `TMPDIR` and Chrome profile folder, the longest classes first. A failed class is retried once, alone, after the others (flaky if it then passes) and its retry's screenshots are kept and listed; the summary also lists the slowest classes with their Chrome launches and page loads, and its last line and the exit code are unchanged. `--jobs 1` is the one-at-a-time sweep as before.
- `scripts/browser_sweep.py --timeout S` (default 900): a class still running then is stopped with its Chrome and fails with the test line it was waiting in (`scripts/run_tests.py` now has a unit that reaches its timeout print every thread's traceback before it is killed). Anything a class leaves running in its job's folder, and everything on Ctrl-C or SIGTERM, is stopped.
- The widest width sweeps load the page once per band between the board's JavaScript width queries and resize it in between (`tests/width_bands.py`, which reads the queries from `pmtool/static/*.js`): the tablet header, Simple view's header row, the phone header's plugin link, the Hello link, the desktop header row and words, and the two search-row sweeps, with the same checks.
- `scripts/check.sh` prints the test runner's totals line under `ok  tests`
  on a green run (for example "Ran 4568 tests in 1347.5s (...): OK
  (skipped=404)", with any FLAKY count), so a passing run can be reported
  with exact counts without printing the whole log.
- Codex transcripts: `pm run attach SLUG --codex-thread ID` finds a Codex
  thread's session file under `~/.codex/sessions` (`$CODEX_HOME/sessions`),
  now one of the folders pm reads transcripts from, and the board and `pm
  run transcript` show its messages, reasoning and tool calls
  (`pmtool/transcript_codex.py`; built from Codex's published format, not
  yet checked on a real session). The skill has each Codex sub-agent attach
  its own.
- Events record the host session that wrote them: `events.host_session`
  (schema migration 20), `<host>:<id>` with ids cut to 8 characters, NULL
  for the user, the board and pm's own agents (`pmtool/event_host.py`). The
  hosts checklist report names the host that started each run.
- A refused PM claim is logged: `role_refused` (once per session per 10
  minutes), with an Activity sentence, so "a second session was refused"
  is in the data (`pmtool/claim_refusals.py`).
- Host trials: `scripts/host_trial.sh` commits `.pm-trial.json` in the
  trial project, and pm refuses any database but the trial's inside it
  and its worktrees, so a bare `pm` in an Antigravity trial no longer
  reaches the real data from there (`pmtool/trial_guard.py`).
- A plain folder: `pm orient` answers with `git: null` and says plainly what is missing (no repository, so no worker copies, branches or merges) and the one command that fixes it; the project is named after the folder, and every command that needs a repository refuses with the same sentence. `pm project init-repo` (the user's command; an agent asks first and passes the user's words with `--user-said`) shows what it will do, then makes the repository and a first commit without changing any of your files, leaving out very large files and files that look like they hold a secret. `pm orient` and `init-repo` warn when iCloud Drive, Dropbox, OneDrive or Google Drive syncs the folder (`pmtool/no_repo.py`, `pmtool/init_repo.py`; docs/plain-folders.md).
- Knowledge base: setting pm up on a project gives it a first page. When a
  project is created (`pm project set`, or `pm task add` / `pm sprint add`
  on a new project) with the knowledge base on, pm adds the page `setup`,
  "How pm is set up on this project", tagged `setup`, written only from
  what pm has stored or sees: the repository, base branch, test command and
  conventions (quoted), how workers work (own worktree and `pm/<slug>`
  branch, never the main checkout), where pm runs from and keeps its data,
  the board, and pm's version, with what is not set yet and the command
  that sets it. Its author is "pm itself, from stored facts", which nobody
  else can write as. pm keeps the facts between two marker lines and
  rewrites only that block when the base branch, test command or
  conventions change (also from the board's Settings) or pm's version
  changes ("0.3.0 to 0.4.0, seen DATE", the last three); notes written
  around it are never touched, and an edit inside it is left alone until
  `pm kb setup --force`. A project whose knowledge base is empty gets it on
  its next `pm project set`; any project with `pm kb setup` (idempotent).
  `./install.sh` is global and makes no page: the page is made per project
  (`pmtool/kb_setup.py`; kb-starter-entry-on-setup).
- PM skill: its first lines say which pm version the text was written for,
  and a release bumps that line with the others (`scripts/release.py`), so
  an agent whose `pm --version` is newer knows to re-read the skill from
  the install.
- Knowledge base, an empty one: `pm kb brief` (worker, lead, pm, qa) and the
  briefs pm injects now say how to record even with no entries ("This
  project has no knowledge base entries yet (nothing to brief): ..." and a
  few lines: what is worth an entry, `pm kb add`, `pm kb attempt` with a
  prediction, `pm kb outcome`, an outcome is a claim), so a new project gets
  its first entries; empty only when the knowledge base is off. When no
  entry matches the task the brief says so instead of an empty fence
  (`pmtool/kb_brief.py`; kb-empty-brief-tells-how-to-record).
- `pm run finish` and `pm merge` ask in one line when a run recorded nothing
  in the knowledge base ("Did it find a cause that will come back? If so: pm
  kb add ..."; `kb_reminder.nothing_recorded` and `question` in `--json`).
  Never blocks; not for spikes; asked once per run.
- `pm kb spike SLUG` saves a spike's page while the spike is in review, read
  from its branch and marked "In review, not merged yet"; with auto-merge
  off, moving a spike to review does it. The merge replaces the page and
  drops the mark; a dropped spike's page stays, marked "From a spike that
  was not merged". A task's brief carries the spike pages of the tasks it
  depends on (`pmtool/kb_spike.py`; kb-spike-page-while-in-review).
- PM skill: the review checklist asks "Did this run find a cause that will
  come back?", the knowledge base step is a numbered procedure, and a task
  that ends in findings and no branch records them with `pm kb add`
  (`skills/pm/SKILL.md`; kb-skill-review-step-records-knowledge).
- Network access (`pm serve --lan`): one rule for what a logged-in device
  may do, in `pmtool/lan_rules.py`. It may start, resume and stop agents
  (squad leads from the Squads page, a message that wakes a stopped lead,
  the roadmap's product owner, the PM assistant, the Insights analyst),
  which spend money and run commands on the computer that runs the board;
  model keys, plugins, the preferred host, QA on or off and updates stay
  on that computer. A device that has not logged in gets nothing. Each
  agent a device starts or stops is a `lan_action` event naming the
  device, shown in the Activity feed, the Inbox ("Done from a device on
  your network") and `pm lan status`. docs/lan.md, the login page,
  Settings > Network and `pm serve --lan` say so.
- `pm squad resume --message=-x`: a message that starts with a dash now
  reaches the lead as a message instead of being read as an option.
- The Inbox words a squad lead started, stopped or resumed from the board
  (`squad_board`) as the Activity feed does.
- Squads page: Start and Resume know the squad's type before you click. A squad whose type isn't
  accepted, changed since you accepted it, can't be used, or asks for a tool the squad wasn't granted
  still shows its Start or Resume in its place, but disabled (`aria-disabled`), described by the
  type's own line under the actions (the command to run in a terminal, with Copy): a click posts
  nothing and says that line. Messages and Stop work as before, and the routes still refuse such a
  start themselves. A message to such a stopped lead can't wake it either: the row's "Can't be
  woken" sentence names the missing grant. The squads read's `lead_controls` gains `type_refusal`
  `{reason, why, missing}` from the row's own `type`, no new statement
  (`pmtool/squad_actions.py`, `static/squad-type.js`, `static/squad-lead-actions.js`).
- A plain folder no longer starts a stray project: its name is still the project for reads (`pm orient` says "not in the DB" and how to start it), but a first write that would create it there (`pm task add`, `pm sprint add`, `pm milestone add`, `pm request add`, `pm squad add`, `pm kb add|import`) is refused with one sentence naming the folder and the two ways forward: `pm project set --goal "..."` to start it on purpose, or `-p NAME` / the right folder. A project that exists, `pm project set` and `--project` work as before; inside a repository nothing changes (`pmtool/no_repo.py`, `cli.Context.ensure_project`; docs/plain-folders.md).
- `pm squad archive` in a plain folder that is the project's own archives without `--yes` (there is no repository, so no squad branch to check); `pm kb spike` there says there is no repository to read the deliverable from and to pass it with `--from`.
- `pm project init-repo` runs no git hook while it makes the repository (a global `core.hooksPath` post-commit or prepare-commit-msg hook used to run at the first commit: `--no-verify` skips only pre-commit and commit-msg), refuses when git would only guess the user's name and email from the login and the computer's name, and reads each file's size from the file, so a decomposed (NFD) file name no longer skips the 50 MB limit.
- pm pushes back when worker slots sit idle while work is ready: `pm
  status`, `pm next`, `pm run finish` and the other commands that lead with
  `needs_pm` say "5 of 6 worker slots free, 4 tasks ready (in the active
  sprint: ...; in planned sprints: ...)" (`needs_pm.idle_slots` in
  `--json`), counted from open runs against `max_workers` (a squad's lead
  sees its own squad's), and `pm request wait` wakes a waiting PM for it
  after 10 minutes, once per situation. The board shows the same line under
  the sprint goal. A deliberate hold is stated with `pm pm hold --reason
  TEXT [--minutes N]` (at most an hour, it lapses by itself; `--clear` ends
  it): shown with its reason on the board and in `pm status`, and the wait
  stays quiet meanwhile. The skill says a PM's own housekeeping is never a
  reason to keep slots free.
- `pm update` brings an install to the newest release: it moves the checkout
  `~/.skillpm/app` links to onto the newest annotated `vX.Y.Z` tag on
  `origin` (fast-forward on `main`, else detached), after a database backup,
  then re-runs `./install.sh` when it changed and moves the board to the new
  code. It refuses, changing nothing, on local changes, local commits,
  running work or a failed fetch, and a development checkout ahead of the
  release is left alone. `--check`, `--dry-run`, `--json` and `--to vX.Y.Z`
  (docs/releasing.md, "Updating an install"). `pm home status` shows the
  last update.
- Knowledge base, imports: an import file is text anyone can write, so
  an imported outcome is now always a claim, and what its file says
  about who saw it is shown as the file's statement everywhere. An
  attempt whose file says `checked_by: qa` read "### 1. worked (observed
  by qa)" in `pm kb show` and every brief, counted as observed, and was
  missing from `pm kb list --claimed` and `knowledge.claimed`. Now it
  reads "worked (imported, the file says observed by qa)" (or "worked
  (imported claim, not yet observed)" when the file says claimed), the
  counts say "1 worked (claimed)", it waits in `pm kb list --claimed`
  ("imported claim, the file says by qa"), `pm status` and QA's sprint
  task, and the Knowledge page shows the same words with Confirm and
  Refute. QA's `pm kb confirm` or your Confirm observes it. Outcomes
  imported earlier read the same way. `pm kb import` says "the file says
  recorded by qa" and that imported outcomes are claims here; a file's
  `basis: observed` is noted as coming in as a claim, so an export
  imported into another project never turns a claim into an observation.
  The seed's outcomes from QA reports (`docs/kb/seed/servicepm.json`) now
  wait to be confirmed.
- QA runs targeted each sprint and in full once per release. The QA
  squad keeps a suite table (`suites.md` in its scope: Suite, Run with,
  Covers); each sprint's QA brief maps what the sprint's merges changed to
  the suites that cover it and lists the others as not run, with why (no
  table: new tests for the sprint's deliveries only). `pm qa plan --full`
  adds the release's full regression task; a sprint close never does.
- A cost cap for the QA squad only: `pm project set --qa-budget USD`
  (`-` clears it) caps every launch and resume of the QA lead, the
  board's and a wake's too, unless `--budget` or `--no-budget` is given
  by hand; `pm project show`, `pm qa status` and the dry run show it. The
  QA lead's rules say to run what the brief lists, run suites in
  parallel up to the squad's worker limit, stop and report when the cap
  is near; the report and checklist gain "Not run, and why".
- Roadmap: a sprint holds one roadmap goal. `pm roadmap planned` refuses a sprint that already holds another goal, naming the sprint, the goal it holds and what to do (plan it into its own sprint). Sprints that held two goals before are left as they are and listed, read only, in `shared_sprints` and by `pm roadmap show` (`pmtool/roadmap_one_goal.py`, docs/roadmap.md section 17).
- Roadmap: a planned goal shows its real task count, "1/3 tasks done": its sprint's tasks and the ones filed for it, each once (`progress` on every item); a goal sharing an old sprint counts only its own tasks and says so. The Done list adds the count of a closed sprint's goal.
- Board: "The PM checked in the last minute" instead of "just now" while the PM's last check is under a minute old (it is written at most once a minute), and a check written within the minute before a request or goal started waiting no longer reads as "No PM session has checked since".
- Board: run chips in sentence case ("Running, run 1, under a minute", "Last run failed", "Rework 1"); on a narrow card the time moves under "Running, run 1," whole instead of breaking inside a phrase.
- Roadmap: after you move a planned goal, the Planned group says whether the
  PM has seen the new run order: "The PM hasn't seen the new order yet (since
  21:31)", with how long it has waited, when the PM last checked and whether a
  PM session is running, then "The PM saw the new order at 21:40: <its
  note>" once the PM runs `pm roadmap ack --order`, without a reload; a later
  move makes it wait again. The Activity feed says "The PM saw the roadmap's
  new order" for that acknowledgement (`static/roadmap-pm-order.js`).
- `pm sprint start` refuses a sprint that is not next in the run order only
  when a roadmap goal's order is at stake (the sprint, or one that runs
  before it, was planned from a goal). Sprints no goal was planned into,
  such as every sprint of a project with no roadmap, start in any order
  without `--out-of-order`, as before the run order rule.
- `pm serve --lan` (and `pm serve --ensure --lan`) opens the board to your local network, so a phone or another computer can use it, behind a passcode login. Set the passcode with `pm lan passcode` (hidden prompt or `--stdin`; `--generate` makes one); only a salted scrypt hash is stored. Without a session a device gets a login page and nothing else; after login a 30-day cookie, and writes still need the page token. Wrong passcodes are slowed and limited. The board on this computer keeps working with no login. It is plain HTTP: use it only on a network you trust (docs/lan.md). Agents can't turn it on. `pm serve --status` says when the board is reachable from the network; Settings > Network shows it, with Log out every device and Stop network access; `pm lan status`, `pm lan logout-all`, `pm lan off` and `pm lan clear` manage it.
- `pm squad say NAME TEXT --no-wake` leaves a note in a squad's thread
  without waking its lead; the lead reads it when it is next resumed.
- A squad lead stopped on purpose (`pm squad stop` or Stop on the board)
  is no longer woken by a message in its thread, from you, the PM or a
  device on your network: the message is stored, the command says "the
  lead was stopped on purpose and stays stopped until it is resumed", and
  the thread on the board shows "Stored. The lead was stopped by you and
  stays stopped. Resume it to have it read this." under your message. A
  lead that ended by itself is still woken by a message.
- A squad's own page (`/squad/<name>`) shows its lead: the state badge beside the squad's name
  ("Has work again", "Running", "Waiting for you", ...), the same action group as its row on the
  Squads page at the head's right (Answer, Resume, Start or See why, then Messages, Stop while the
  lead runs, Archive), and a lead panel under the goal: "Lead" and since when ("stopped 2 days ago",
  "running for 25 min", "never run"), the state's sentence with its task links or the lead's
  question, and the facts line ("Last active 2 days ago", "$251.40 so far over 14 runs", turns,
  "budget $30 a run" or "this run $4.10 of its $20.00 budget", refused commands). The Stop and
  Archive confirms, the cap note and what came of an action open inside the panel; the board below
  is unchanged and an archived squad keeps its banner (`static/squad-page-head.js`,
  `css/877-squad-page-head.css`). The crumb's Messages button no longer carries "Question for you":
  the question is the head's state.
- What checks a squad's work, by its type: a type's `check` command runs instead of the project's test command in `pm test`, `pm review`, `pm merge` (`--into squad/NAME` too) and `pm squad integrate`, and joins the lead's allow list, only for a built-in type or one you accepted at its current digest; a squad whose type pm can't use is refused at the test step, never falling back. The output names the check, its type, origin and digest (`check` in `--json`); a type with nothing to run says "nothing was run" and what reviews the work instead. `pm review` prints the type's Done-when checklist for the lead to answer (`checklist` in `--json`). A squad whose type is reviewed by the user (`review: user`) has its tasks merged only after your "Merge this?" answer for the branch as it is; `--force` doesn't skip it (`pmtool/squad_checks.py`; docs/squad-types.md).
- Squad types ask, you grant: a type's `needs: web` is applied only when you allow it for that squad with `pm squad grant SQUAD web` (`--revoke` takes it back); the lead's launch and resume then add WebFetch and WebSearch, and without the grant they refuse with a sentence naming the command. A type that isn't built in is used once you accept that exact file with `pm squad type accept NAME` (it prints the whole file, its origin, path and digest); a changed file is refused until you accept it again, `--withdraw` takes it back. Agents are refused both, as for `pm plugin enable`, and `pm prefs` and the board can't set them. `pm squad show`, `pm squad type list|show` and the squads rows say what is needed, granted, missing and accepted; each acceptance, grant, revoke and refused launch is in `pm log` (`pmtool/squad_grants.py`; docs/squad-types.md).
- Squads have a type: `pm squad add|update --type TYPE` (one of pm's built-in types until you can accept your own; default `build`, the project's QA squad `qa`), shown by `pm squad show`, `list`, `ps` and in `GET /api/squads` rows. A squad's lead gets its type's lead text and done checklist in its system prompt, framed, and every worker its worker text (`pm squad type brief --task SLUG`; `pm worker launch` adds it); `build` adds nothing, so existing squads launch as before. A resumed lead is told when its type's text changed (`pmtool/squad_type_use.py`; docs/squad-types.md).
- Squad types as files: a type says what kind of work a squad does (lead and worker text, a done checklist, what it delivers, how it is reviewed). Five built-ins (`build`, `qa`, `design`, `research`, `writing`) in `pmtool/templates/squads/`; your own in your pm home or the repository's `.pm/templates/squads/`, the later winning by name. A strict parser refuses a malformed file with one sentence naming its line, and each type carries its origin and a digest of its bytes (`pmtool/squad_types.py`).
- `pm squad type list`, `pm squad type show NAME` and `pm squad type new NAME [--from TYPE] [--in-repo]` (`pmtool/squad_types_cli.py`; docs/squad-types.md). Squads don't use types yet.
- The skill's squad text is generic now that squads have types. A squad
  lead reads one paragraph about its squad's type: the type's text is in
  its system prompt, every worker gets `pm squad type brief`, it answers
  the checklist `pm review` prints, never reports "nothing was run" as
  tests passing, waits for your "Merge it" when the type is reviewed by
  you, and escalates a type or tool pm refuses instead of working around
  it. The QA lead's rules are no longer in the skill: they are the `qa`
  type's, which the QA lead reads on every launch and resume. The
  supervisor gives a squad a type when its work isn't code checked by
  tests, and asks you to accept a type or grant a tool; the skill's
  command table has the type commands, and README_AGENTS.md a "Squad
  types" section.
- Squads page as rows: one row per squad, by name, with the lead's state in a word and since when
  ("Waiting for you", "Has work again", "Ended early", "Running", "Can't check now", ...), one
  sentence of what the lead does or needs, the active sprint's progress ("2 of 5 done", no bar when
  the squad has no task in it), a quiet "Last active 2 h ago, $38 so far", and the page head's
  sentence naming the squads that need you (docs/design/squads.md; `static/squad-state.js`,
  `static/squads.js`, `css/876-squads-list.css`).
- Start, Resume and Stop a squad's lead from its row: Start and Resume in one click ("Starting…",
  then the row follows the lead until it runs), Stop with a confirm in place; what came of it, or a
  refusal with the command that fixes it, shows under the actions, and a lead stopped at its budget
  or turn cap shows the command that raises it, with Copy (`static/squad-lead-actions.js`,
  `static/squad-stop-confirm.js`). The lead's question is the row's state, with Answer; unread stays
  on Messages. With no squads the page says "No squads yet", with Ask the PM about squads.
- Board API: start, stop and resume a squad's lead as you
  (`POST /api/squads/<project>/<name>/start|stop|resume`). Each runs the
  CLI's own `pm squad launch|stop|resume` with the stored flags, answers at
  once with "starting", and the squad's row then says what happened
  (`lead_action`: running with its pid, stopped, or failed with a sentence
  and the command to run) and what applies now (`lead_controls`). One start
  at a time per squad (double clicks, other tabs, a message's wake or the
  PM's own resume get "already under way"); loopback clients only; each
  action logs a `squad_board` event (source `local-board`) in the Activity
  feed (`pmtool/squad_actions.py`, `routes/squad_actions.py`,
  `static/squad-actions-feed.js`).
- Squads data for the redesigned Squads page: each `/api/squads` row now
  has the lead's `liveness` (alive, dead, or unknown when `ps` fails: never
  dead), its state `lead: {state, since, was}` decided by one function in
  the design's fixed order (`pmtool/squad_state.py`), the active sprint's
  counts (`sprint`), the first ready task titles, `last_active` and the
  lead's lifetime `spend` summed over its sessions. `pm squad ps`, `pm
  status --squads` and `pm squad show` give the same state and print its
  word. A poll checks every lead with one `ps` call and never reads an
  unchanged lead log again: logs are read incrementally and cached by size
  and modification time (`pmtool/squad_spend.py`).
- Squads page: a squad's type. Each row shows its type's name in a quiet tag beside the squad's
  name (none for `build`, the type of every squad that names none), and a squad's own page shows
  "Type NAME" in the lead panel: a button that opens the type as you would accept it (where it
  comes from, its digest, what it delivers, how it is reviewed, what it asks for, and its Lead,
  Worker and Done when text, shown as plain text). A type that isn't accepted, one that changed
  since you accepted it, and a web grant the squad's type asks for but doesn't have each get a line
  where the board shows refusals, with the command to run in a terminal (`pm squad type accept
  NAME`, `pm squad grant SQUAD web`) and Copy; the board still can't accept or grant. The text comes
  from a new read, `GET /api/squad-types/<name>`, only when you open it (`static/squad-type.js`,
  `static/squad-type-words.js`, `css/878-squad-type.css`, `pmtool/routes/squad_type_text.py`).
- The Squads page and a squad's own page on a phone (640 px and under): a row's state action
  (Answer, Resume, Start, See why) grows to the row's free width beside Messages, Stop and Archive,
  as in the design's phone mock, and on a squad's page the actions sit on their own line under the
  title with the state's action growing the same way. "Ask the PM about squads" in the no-squads
  state is 44 px tall on phones and touch screens. On a squad's page, "2 commands refused" in the
  lead panel's facts line is now a button: a tap (or Enter) shows the refused commands' names on a
  line under the facts ("Refused: ..."), which were only in a tooltip, out of reach of a finger;
  above 640 px it looks as before. Nothing else moves above 640 px (`css/876-squads-list.css`,
  `css/877-squad-page-head.css`, `static/squad-page-head.js`).
- Squads page: three sentences say what they used to word around. "Can't be woken" names why
  the last wake failed ("Your messages are waiting, but the lead could not be woken: squad far's
  type research asks for web access ..., which you haven't granted to this squad. See why opens
  the thread at the notice that says what to do."); "Hit its turn limit" names the stored cap
  ("The lead stopped at its limit of 400 turns with 3 tasks left. Resume gives it another 400."),
  and its cap note says "(400 turns)" with a command Copy can run as it is (`pm squad resume NAME
  --max-turns 800`); "Stopped" says when the squad finished its tasks ("Finished its tasks of
  Sprint 21 2 days ago."). Without the fact, the old words. The squads read gains `wake_failed`
  `{at, why, cause}`, `lead_controls.max_turns` and `sprint.finished`, all from what it already
  reads: no new statement (`pmtool/squad_state.py`, `pmtool/squad_actions.py`,
  `static/squad-state.js`).
- Theme per project: a project can have its own theme, so the board shows
  at a glance which project is open. Settings > Board's theme gallery has
  "A pick applies to: This project (NAME) / All projects" and "Use the
  board's theme"; the command menu has "Theme for this project: ..." rows;
  `pm -p NAME prefs set board.theme-name nord` sets it and `pm -p NAME
  prefs unset board.theme-name` clears it. It is the project pref
  `board.theme-name`, shared by every browser, applied before the first
  paint and at once on a project switch (announced). The mode (System,
  Light, Dark) stays one choice; a project without its own theme looks
  exactly as before.
- Squads: a lead you stopped is said to stay stopped everywhere. Its thread's top line says "The
  lead was stopped by you and stays stopped: your messages are stored; resume it to have it read
  them." (it said "your next message wakes it up"), and "Stored. The lead was stopped by you and
  stays stopped. Resume it to have it read this." shows under every message it hasn't read, after
  a reload too. Its row's Stopped sentence says "You stopped the lead, so a message is stored and
  doesn't wake it." In Needs you, an answer that goes to such a lead is announced as stored, and
  its receipt under the list says the same line instead of "Not read yet". The thread view, the
  squads rows, the Needs you answers and the answer POST gain `held` (`pmtool/squad_reach.py`,
  `pmtool/squad_state.py`, `pmtool/needs_ask.py`, `static/squad-thread*.js`,
  `static/needs-rows.js`).
- `pm worker launch` for a task of a squad you granted web gives the worker exactly `WebFetch` and `WebSearch`, after its own tools in `--tools` and at the end of `--allowedTools`, as the squad's lead gets them; without the grant it gets none, as before. The dry run says which (and `tools_added` in `--json`); a `codex` or `options.command` runner has no tool flags and the dry run says the grant isn't applied there (`pmtool/worker_runtime.py`).
- Needs you lists a squad that can't start until you act in a terminal: its type waits for your acceptance, or asks for a tool you haven't granted. The row says which squad and why, with the command (`pm squad grant SQUAD web`, `pm squad type accept TYPE`) and Copy; it has no choices, the board still can't accept or grant, and it goes away by itself once you have. `pm status` says it on a line of its own (`squad_setup` in `--json`). It isn't a question the PM asked (`pmtool/squad_setup.py`, `static/needs-setup.js`; docs/needs-you.md, section 1.1).

### Changed

- The `/pm` skill no longer tells every project to run this repository's browser sweep and release script before closing a sprint. A project's own end-of-sprint steps (a release and a tag, a test sweep, a deploy) come from its brief's conventions and its knowledge base pages tagged `convention`; with none, the PM tags, releases and pushes nothing on its own. The skill's worker-brief advice about a contributing guide no longer names this repository's files.

### Fixed

- An answered question is no longer asked again. Answering a question the
  PM or a lead asked with `pm task ask` puts the task back where it was
  when asked (its status and owner; blocked comes back as backlog, and a
  task that was yours goes to the PM), so a finished branch in progress or
  in review merges with no move; before, it always landed in backlog and
  `pm merge` refused it. "Merge this?" is asked only for a task in review
  owned by you (in review owned by the PM, a worker or a lead it is theirs
  to merge), and not again for a branch head you already said to merge
  within the last day (new commits and it is asked again). `pm merge`'s
  refusal now says the real reason: held by you only when you own it, and
  otherwise blocked (on whom, with its note), in backlog, or already done
  (docs/needs-you.md, sections 3.1 to 3.3).
- A squad lead woken by a message that stops before its first turn (at
  its budget or turn cap) is said in the thread again, and its messages
  stay unread, also when it ends before the wake has recorded it. Its
  after-run wake could run while the wake that started it was still
  writing the run and moving the lead's read mark (much more likely on a
  busy machine): it then found no run, or a mark not yet moved, and said
  nothing, so the thread stayed silent and the lead's messages counted as
  read though it never saw them. The after-run wake now waits while
  another live pm process holds the squad's launch claim
  (`pmtool/squad_reach.py`, docs/squad-messages.md 12.4). This was the
  flaky `test_squad_lead_delivery` failure ("timed out waiting for the
  after-run notice").
- A request sent in the same second as the PM session's last check no
  longer counts as seen by it: the board dropped the "A PM session is
  running ... and reads this at its next check" line for it, as if the PM
  had read it, though both times are whole seconds and the check may have
  come first. Only a check in a later second counts now
  (`static/request-wait.js`). This was the flaky `test_pm_presence`
  failure ("'' != 'A PM session is running ...'").
- A running Insights run, request assistant or squad lead is no longer taken for ended when `ps` prints only the process name in parentheses (`(Python)`): macOS does that now and then on a loaded machine when it can't read a live process's arguments, and a check reading it as "not the wrapper" failed the run as lost ("its process ended without finishing"). Such an answer now counts as "couldn't check", as a `ps` that timed out does (`pmtool/squad_runtime.py`).
- A board opened to the network (`pm serve --lan`) no longer answers with
  its old code after it restarts on new code. The old server kept taking
  connections on the network listener's shared socket until its loopback
  loop had ended (half a second, much longer on a busy machine), so a page
  on another device could get the old build id, and the old code, after
  the new server was already serving. Now the old server stops accepting
  on every listener at once as soon as the new one says it is ready
  (`pmtool/serve_handover.py`). This was the cause of the flaky
  `test_lan_restart` failure ("'<old build>' != '<new build>'").
- `./install.sh` no longer makes a git worktree's unmerged code the
  installed app: run from a linked worktree it refuses and changes
  nothing, saying to run it in the main clone (or `--force` if you mean
  it). When an agent runs it, it refuses to install from a worktree, to
  move an install that points at another clone, or to uninstall, whatever
  the flags; a first install, or running it again in the installed clone,
  still works. Moving the install between full clones says so first.
- `./install.sh --uninstall` removes only the links that point at the
  clone it runs from, as its help always said; run from another checkout
  it leaves `~/.skillpm/app` and the host links and says which and why.
- A `--json` command no longer leaves its "render as data" setting on after it ends: a later text command in the same process (a handler called directly, as tests do) rendered others' words unquoted for an agent. It made `test_status_line_fence` fail whenever it shared a process with `test_status_all`.
- `pm kb export --format import` leaves pm's own setup page out (even
  when named), so imported into another project it no longer arrives as
  an ordinary page holding the first project's repository, test command
  and home; it says so ("left out pm's own setup page (setup): ...", on
  stderr, after "wrote FILE", and `left_out` in `--json`). `pm kb import`
  skips a page holding pm's facts block with a note, so a file written
  before this can't bring one in either; the other project gets its own
  page from `pm kb setup`. The Markdown export still has it
  (`kb_setup.is_setup_page`).
- The knowledge base import no longer creates a project by itself: `pm kb import` creates it as every other write does (in a plain folder, only after `pm project set`, as before), and the import's writer refuses a project that doesn't exist, so no future caller can bring back a stray project (`pmtool/kb_import.py`).
- A project set up from the board alone: its knowledge base setup page
  said "Repository: not known yet" until `pm project set` ran inside the
  repository. Now the first `pm kb brief` run inside the repository (every
  worker reads one) records it too, and Settings > Project has a
  read-only Repository line under the conventions: the repository the
  page names, or "Not known yet" with the commands that record it
  (`pmtool/static/settings-kb-setup.js`, `GET /api/projects/<name>/kb-setup`,
  `kb_setup.record_root`).
- Board: the run chips' details come from one request per 200 tasks
  (`GET /api/runs/<project>?slugs=`, `pmtool/routes/task_runs.py`) instead
  of one `GET /api/tasks/<project>/<slug>` per task with an open or a
  failed run after each stats refresh (71 requests on first load of a
  300-task board with 40 such runs, 1,363 on a 5,000-task board). The
  chips are the same. `runs.list_runs` and `runs.runs_by_task` no longer
  crash on run data that is JSON but not an object.
- A sprint is one line of `pm sprint list`, `pm sprint show`, `pm status`
  and the retro whatever its stored goal and name hold: line breaks become
  spaces and control characters (ESC) and bidi controls are not printed
  (`pmtool/sprint_text.py`). A multi-line goal no longer splits a sprint
  over several lines, which put "No milestone:" inside a goal and the
  milestone line inside `pm sprint show`'s head. No migration: stored
  values are only shown this way.
- `pm sprint add` refuses a name holding a control character or a bidi
  control ("a sprint name can't hold control characters (such as ESC) or
  bidi controls: type it again without them"), and puts a goal on one line,
  saying so in one sentence.
- One rule for what needs you: a task in review needs you only when it is
  owned by you, as the Needs you list already asked "Merge this?" only
  then. `db.needs_you` (and the board's `needsYou()`) now say so, so
  `pm status`'s `needs_you` (also `--all` and `--squads`), the card's
  Review badge, the Needs me view, `/api/squads` and the Squads page's
  counts no longer count a task in review owned by the PM, a worker or a
  lead (theirs to merge). The list's own second check (`asks_you`) is gone.
  A squad lead that wants the user to accept a merge moves the task to
  review with `--owner you`, as the skill says. QA: tests/qa tests that
  move a task to review without `--owner you` and expect it under
  `needs_you` or with a Review badge need the owner.
- `pm update` run by hand now prunes its database backups too: it keeps the
  newest 5 `pm-before-update-*.db` files in `<home>/backups/`, says how many it
  removed, and never touches any other file there (only the automatic update
  pruned before, so manual updates kept every backup for ever).
- Activity: an update of SkillPM (`pm update`, by hand or automatic) now shows in
  every project's feed as it happens, not only after a reload; the feed kept only
  the open project's events and dropped the update, which is logged under no
  project (`static/feed.js`).
- `pm update` is a PM-only command (`pm_gate.PM_ONLY`): the user at a terminal
  and the PM session run it; another host session, a squad lead, a worker, the
  request assistant or a sub-agent is refused before anything runs. `--check`
  and `--dry-run` stay open to everyone. The automatic update runs without the
  agent markers the board server inherited, so it is never refused nor counted
  as a PM claim.
- `pm update` no longer refuses every update because one higher `vX.Y.Z`
  tag was pushed from a side branch: it takes the highest release tag on
  the history of origin's default branch and ignores the others. `pm
  update --check` says which tag it ignored and why (`ignored` in
  `--json`), and the automatic update's line on Settings names it, so the
  daily update keeps working. `--to` naming a tag off the default branch
  is still refused. Deciding this fetches nothing more than before, and
  costs the same with hundreds of tags.
- Settings > Data (`GET /api/home`) on a board started with `pm serve
  --ensure` no longer says "Set by PM_DB or PM_HOME in the server's
  environment." when the user set neither: the launcher gives its server
  `PM_DB` and now also records what the user's environment held
  (`PM_SERVE_LAUNCH_ENV`), and the page describes that, so data still in
  `~/.servicepm` is offered the move and data in `~/.skillpm` says "In the
  SkillPM home." A `PM_DB` or `PM_HOME` the user did set is still reported,
  by the board and by `pm home status`.
- `pm kb confirm` run twice with the same observation (same author,
  status and observed text) no longer records it twice: the second run
  adds nothing, says "already recorded, nothing added" and exits 0
  (`already_recorded` in `--json`).
- `scripts/release.py`: two release checks recording a pass at once (two
  `--dry-run`s, or a dry run and the real run) no longer crash with
  FileNotFoundError after the check passed. Each write of
  `release-checks.json` goes through a temp file of its own in the same
  folder and a rename (`pmtool.state_file`), and the read-modify-write
  holds a lock (`release-checks.json.lock`), so neither drops the other
  project's pass.
- Squads page: a lead's reply you read in the open thread no longer stays "1 new" on the squad's card until a reload. The card counts fetched on the reply's event could come back after the thread had marked the reply read and put the old count back; the page now keeps the read marks it saved, takes the read's answer as the card's counts and fetches them again once the mark is saved (`static/squad-thread-data.js`). A reply counts as read when the thread is open, the tab visible and the thread scrolled to its end; another tab's card catches up when it is shown or focused. Your read mark stays apart from the PM's: reading on the board never clears what waits on the PM.
- `tests/test_release.py`: the full-tree release test no longer fails on the commit right after a real release, when nothing is pending: its copy of the tree gets one entry.
- Board: the running chip on a card fits one line at 1024 px and wider.
  It reads "Run 1, just started", then "Run 1, 12m" (it read "Running,
  run 1, under a minute" on two lines); the pulsing dot and the chip's
  title ("Run 1 is running; it started ...") say it is running, and the
  card's description for screen readers keeps the whole sentence
  (`static/runs.js`, docs/design/pass-2.md "Run chip wording").
- On a phone (390 px), the open Filters disclosure lists the page links in
  three lines again: since Roadmap moved before Insights, Command menu took a
  fourth line of its own and pushed the pickers 48 px down. The links keep
  their order; their side padding is a little smaller.
- Squads page: a lead you stopped after a wake failed is "Stopped", as its thread says, not
  "Can't be woken"; a lead you stopped with nothing ready offers Resume (not the primary
  button: "Resume has it read your messages"), as the thread's top line says to resume it;
  the budget cap note gives a command Copy can run as it is, twice the stored cap
  (`pm squad resume NAME --budget 40` for a $20 cap), as the turn cap does; a squad that never
  ran and whose type stops a start says so ("Its type stops it from starting: the line under
  the actions says what to run in a terminal.") instead of "Start it when you want the squad
  to work" (`pmtool/squad_state.py`, `pmtool/squad_actions.py`, `static/squad-state.js`).
- Tests: the standalone end-to-end tests run pm with PM_INSIGHTS_AUTO=0, so a sprint close
  there no longer starts the Insights analyst, whose files made the temp folder's removal fail
  ("Directory not empty").
- `pm request wait` no longer wakes the PM again and again for a run open for hours while every worker slot is used: it returns once when the run first crosses 4 hours, saying why ("run X has been open 5 hours: check its processes, then `pm run alive X --minutes 120`, or `pm run finish X --outcome abandoned`"), again after an hour if nothing was done, and never because another run started or finished. New `pm run alive SLUG [--minutes N] [--note TEXT]` (at most 240 minutes) says the run is alive: no wake for it until the mark lapses, `seen_alive_until` on it in `pm status --json`, logged as `run_alive`, ended by `pm run finish`. Free slots with ready work wake the PM as before.
- `pm status` (also `--all` and `--squads`) counts by the same rule as every
  other count: a task done as a duplicate is in neither the total nor done
  (`db.count_tasks()`), and the head line says how many were left out in
  `pm sprint show`'s words ("3 done, 1 duplicate left out"; before, "4 done
  (1 closed as duplicate)"). Done still lists the duplicate's slug, as the
  board's Done lane shows its card; `duplicates` in `--json` is unchanged,
  `counts.done` and `total` no longer hold it. QA: tests/qa
  test_cli_sprint13 (`test_pm_status_lane_counts`) and test_cli_sprint14
  (`RetestDuplicateCounts`) pin the old head line and counts.
- A done duplicate's card says "Duplicate of <task>" once: pm's own note
  "Duplicate of <slug>" is hidden when the relation line shows it.
- On a phone, the open Filters disclosure lists Roadmap in the header's page
  order (after Triage, before Insights), and Tab reaches it there; before,
  it came last, after Command menu.
- A Needs you row with no task (a squad's question, a request, a squad
  waiting in a terminal) is named as a task row is: its title (the squad's
  name), its badge, then the question.
- The closed-sprints browser test no longer expects Show closed in the
  Board's header at 1440 px, where the header hides it (while off) to make
  room for the view links and the Inbox, Triage and Requests words. It
  reads the header's own answer (`data-room`): Show closed shows where the
  header kept it and not where it took its "closed" step, at 1440 and
  2400 px, and the Squads page shows neither the Sprint picker nor Show
  closed. A new check ticks "Show closed sprints" in Settings > Board and
  sees Show closed shown, ticked, in the header at 1440 px.
- A helper process a test starts no longer outlives a test process that is killed: headless Chrome (`board_shots.Chrome`) and the tests' stand-in processes get a watchdog that stops them as soon as their test process is gone (`scripts/proc_watch.py`); board servers and the fake agents' `hang` modes end once the test process in `$PM_TEST_PID` is gone; the contention test's processes stop with their parent. `scripts/run_tests.py` fails a test process that leaves any helper running (not only a board server) and stops it.
- A board server a test starts can no longer outlive the test: a detached `pm serve` (the one `pm serve --ensure` starts) stops by itself once its home folder is gone, or at a deadline the tests set (`PM_SERVE_MAX_S`, passed on to the server it hands over to); a foreground one started by a test does the same. The user's board, whose home exists and which has no deadline, is unchanged (`pmtool/serve_lifeline.py`).
- `scripts/run_tests.py` fails a test process that leaves a `pm serve` naming its temp folder running, and stops it (`tests/serve_procs.py`); the tests that start servers stop them by their command line in a cleanup registered before the start (three servers from `tests/test_real_home_guard.py` had run for 29 hours).
- `pm update` keeps each backup taken right before a schema migration:
  on top of its newest 5 backups it keeps the newest 5 that
  `update.json` says came before a migration (`KEEP_MIGRATION_BACKUPS`),
  so a `--to` refused past that migration still names a file that
  exists. When the release's own backup is gone the refusal names the
  newest pre-migration backup at a schema that release opens, and when
  none is left it says the backup was removed instead of saying nothing
  (`backup_gone` in `--json`). Only pm update's own backup names are ever
  removed, as before.
- A running `pm worker` run is no longer failed as lost ("killed") when `ps` can't answer: a `ps` that timed out, or printed only `(Python)` for the live wrapper on a loaded machine, was read as "the wrapper is gone" by `pm worker ps`, `pm recover` and the next launch, which then also allowed a second worker on the same task. Such an answer now means "check again": the run stays running (`liveness: unknown` in `pm worker ps`), `pm worker stop` refuses without signalling, and `pm project rename` and the home move refuse with "may be running". The same rule now holds for the board server's check: `pm serve --stop` no longer forgets a live board's record (which let `--ensure` start a second board), and `pm lan off` no longer says no board is reachable while one it could not check still listens on the network. `tests/test_ps_callers.py` lists every place pm reads `ps` or a pid's liveness, with what "no answer" means there.

### Security

- The PM-only commands are refused to agents however pm is started. Run as `python3 -m pmtool.cli`, `python3 pmtool/cli.py` or through `runpy`, the commands defined in cli.py (`pm merge`, `pm sprint start`, `pm recover --apply`) skipped the PM-only check, so a worker, a squad lead or another session could run them that way; `bin/pm` and `python3 -m pmtool` were not affected. cli.py now hands over to the real module when run directly, and the check names a command by the pm file that defines it, whatever name that file was loaded under (`pmtool/pm_gate.py`, `pmtool/cli.py`).
- Network devices: a read that settles a run that ended and starts its
  agent again (a request, the roadmap, an Insights question, Needs you)
  now goes through the same rule as the routes that start one,
  and each agent it starts for a device is a `lan_action` event
  (`pmtool/settle_starts.py`). A test walks pmtool's call graph from every
  route to where an agent is launched, so a new route that can start one
  without the rule fails it. The PM assistant, the roadmap's product owner
  and the Insights analyst no longer read a prompt that starts with a dash
  as an option.
- Masking: a UUID after a secret's name (`api_key: <uuid>`) is masked
  also when its first group is hex letters only (about 1 in 2,500 UUIDs):
  that group made it read as a lower-case slug, which a value after a
  name may be and stay. A UUID is now judged by its context, whatever its
  groups hold (`mask_rules._slug`, `plain`). The contract test that failed
  in 40 of 2,000 seeds on this now has a case of that shape on every
  seed, and prints each kept case whole.
- Masking: a URL password is masked when Markdown emphasis closes right
  after the host (`**postgres://app:[masked]@localhost**`, `~~...~~`,
  `*...*`): one to three `*` or one or two `~`, then a blank, a quote or
  the end, now end an authority as prose punctuation does. Before, only
  the standing judge could catch such a password, and it kept one under
  16 characters, one holding symbols, or one after a user named like an
  id. The contract's P6 says so and its Gaps section is empty; the keep
  side gains a generated test of e-mail addresses, mentions, packages and
  URLs with no password in emphasis, stored as written.
- pm no longer starts a real agent binary outside the user's real setup: from a temporary home (`HOME`, `PM_HOME` or `PM_DB` in a temp folder) or a git worktree's code, a `claude` or `codex` found on `PATH` is refused (squad leads, `pm worker launch`, the request assistant, the product owner, the Insights analyst and its questions) with one sentence saying why; `pm sprint close` still closes. A binary named with `PM_CLAUDE_BIN`/`PM_CODEX_BIN` or a model's own command is started; `PM_ALLOW_REAL_AGENT=1` at your own terminal allows it (`pmtool/agent_guard.py`, `docs/agent-guard.md`).
- `pm update` run by an agent where pm finds no project (a folder that is no project, or `-p` naming none) is no longer let through: a host session may run it there only if it is the PM of some project on this computer, any other is refused (`--force-pm` runs it and logs it under no project), and a sub-agent is refused whatever session it names. The user at a terminal runs it anywhere, as before (`pmtool/pm_gate.py`; docs/hosts.md, "Who may run what").
- `pm kb import --author pm|lead|qa` is checked like every other kb write.
  A spike page saved by an agent that may not write as the PM defaults to
  author `lead` (a squad lead) or `agent`, not `pm`. `pm hooks remove` is
  the user's, like `pm plugin disable`.
- `hosts.SUBAGENT_MARKERS`: a table, per host, of a variable that marks a
  sub-agent sharing its parent's session id, so pm can treat it as a
  sub-agent of that session. It is empty: Claude Code's Agent-tool
  sub-agents have the same environment as the main session, so they still
  count as the PM (docs/hosts.md, "Sub-agents that share their parent's
  id").
- The squad lead's and a `pm worker launch` worker's allow list no longer hold `Bash(<test_cmd>*)`: its trailing `*` matched any text after the command, so `make test` also allowed `make test-other` or `make test FOO=x`. Agents run the project's tests with `pm test <worktree>` (allowed by `Bash(pm *)`), as they already did for a squad type's check; the skill, README_AGENTS.md and `docs/squad-types.md` say so, and `--dry-run` of `pm squad launch` and `pm worker launch` shows the shorter list.
- Squad type checks: the lead no longer gets a `Bash(<check>*)` entry for its type's check (the trailing `*` also allowed `make test-other` for `make test`); the lead and its workers run the check with `pm test <worktree>`, and `pm test`, `pm review` and `pm merge` run it themselves. `pm merge --prepare` takes a squad task's command from the same plan as the other paths (a type with nothing to run says so), and `pm test PATH --task SLUG` finds the squad from the task when PATH's checkout doesn't say (`docs/squad-types.md`).

### Docs

- The skill, command help, error messages, the board and the docs say
  "host" (or name Claude Code, Codex and Antigravity) where they meant
  any host, and say plainly what still runs only through Claude Code's
  `claude` program: squad leads, Ask the PM, the Roadmap's product owner,
  the Insights analyst and the `claude` worker runner. A test keeps the
  places still allowed to say Claude, each with its reason
  (`tests/test_host_neutral_wording.py`).
- README.md's images retaken from the demo story with
  `scripts/board_shots.py --readme`: the Roadmap shows a planned goal that
  has not started with its grip and Move, the running sprint's lock and
  the column resize handle, and the Board shows the idle worker slots
  line.
- docs/qa/sprint-19/squad-msg-real-run.md: the real squad-message run of
  2026-11-29 (task squad-msg-real-run), written up from the record, with
  what was seen, what was not and what was not recorded (the cost);
  linked from docs/qa/sprint-19.md.
- `docs/storage.md`'s one-paragraph rule on which code may open the real
  database names `~/.skillpm` as the real home (`~/.servicepm` and
  `~/.claude/pm` as older homes kept until migrated) and `~/.skillpm/app`
  as the installed app's link (else the old `~/.servicepm/app`). Settings
  > Data's reference line says the move is offered from either older home,
  and the database spike's "Reproducing" names all three real stores.
- README: a Background section links the draft design note `docs/paper/harness-within-a-harness.md` (a design and a project record written and checked by agents, not a peer-reviewed paper).
- Spike `docs/spikes/squad-types.md`: what a squad type defines (lead and
  worker text, a done checklist, what it delivers, how it is reviewed, the
  tools it asks for), the five built-in types (build, QA, design, research,
  writing), how a user defines one, the 36 places squads and workers assume
  a git repository, branches, tests or merges, how a project with no
  repository could run a squad, and the follow-up tasks.
- Squads page design: `docs/design/squads.md` designs the revamped Squads list (one row per squad, the lead's state in
  words with one action per state, progress in the active sprint, cost as a quiet figure) and a squad's page, with a
  build plan; the static mock is `docs/design/mocks/squads/`, screenshots in `docs/design/shots/squads/`.
- CONTRIBUTING.md, Styles: stylesheet numbers are three digits from 200 to 998 (a four-digit
  number would sort before a three-digit one), and 999 is kept for
  `tests/test_parallel_features.py`, whose demo features now use it to sort last (they used 900,
  so any real stylesheet numbered 900 or more broke the test). Numbers may repeat, so they never
  run out. `tests/test_stylesheet_numbers.py` checks every stylesheet's number with a message
  that says what to do.

## [0.3.0] - 2026-11-29

580 changes: 512 added, 2 removed, 66 fixed.

### Added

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
- Board command menu (`static/cmdk.js`): Cmd/Ctrl+K (or the header's Command menu button; in the Filters disclosure on a phone) opens one search box over the board's tasks (slug, title) and commands: move the selected task to a lane, set its priority or owner, switch sprint or project, go to Board or Squads, show or hide Activity, change the theme, show the shortcuts. `↑`/`↓` and `Enter` run a row, `Esc` closes and puts focus back, recently used rows come first, and the list keeps its place through live updates. Other modules can add commands with `registerCommand()`.
- Board quick edits and undo: `S`, `P` and `A` on a focused (or hovered) card open a status, priority or owner list (number keys, or arrows and `Enter`); right-click, `Shift+F10` or the `Menu` key opens a card menu (Open, Change status, Change priority, Change owner, Copy slug); every move or edit made on the board (drag, Move menu, `Shift+←/→`, quick edits) shows a message with Undo, and `Ctrl+Z` / `⌘Z` undoes the last one through the same API, leaving the task alone (and saying so) when it changed since (`static/quick.js`, `static/undo.js`).
- Task labels (migration v6, `tasks.labels`): `pm task add --label`, `pm task update --labels a,b|--add-label|--remove-label`, `pm task list --label` and `pm next --label`; every task in JSON output has a sorted `labels` list (lowercase, 1–32 characters, at most 8, invalid exits 2) and label changes are logged. The board shows up to 3 chips per card (then "+N"), edits labels in the detail sheet (`labels` in `POST /api/tasks/<project>/<slug>`) and filters by label (`?label=`).
- Sprint burn-up graph: the board's sprint strip draws scope, started and completed over the sprint (plus an ideal pace for a closed sprint) as inline SVG with a summary sentence, a screen-reader table and a legend that tells the lines apart by dash; it folds to its summary (remembered). The series is replayed from the event log (`pmtool/burnup.py`, no migration), with the step picked from the sprint's span; `pm stats --burnup [--sprint NAME]` prints it and `GET /api/burnup?project=&sprint=` serves it.
- Board New task: `C` (not while typing or with a dialog or menu open), a `+` in the Backlog lane's heading and, on a phone, a "New task" button open a form (`static/create.js`) with title, slug (made from the title, editable, with the `pm/<slug>` branch shown), detail (its placeholder and help ask for a checkable done definition), priority, owner, sprint (the shown sprint, else the active one) and, on "All projects", the project; `Ctrl/⌘+Enter` creates, `Esc` asks before discarding typed text; the card appears at once with focus and an announcement. Backed by `POST /api/tasks` (the `db.add_task` of `pm task add`, same validation; 201; 400/409 with the `field` at fault, shown under that field), logged as `task_add` with source `local-board` ("You added *X* on the board" in the feed).
- Board hides closed sprints by default: the Sprint picker lists only active and planned sprints and "All sprints" leaves out their tasks (lanes, counts, needs-you strip, search, keyboard navigation); a "Show closed" checkbox next to the picker (kept in `localStorage`, shown only when there are closed sprints) brings back today's view, the sprint strip says "N closed sprints hidden" with a Show button, and a board whose tasks are all in closed sprints says so ("Every sprint is closed") instead of showing empty lanes. Turning it off while a closed sprint is selected goes back to the active sprint, else "All sprints". Display only (`static/closed.js`); no API change.
- Storage for the coming board features (migration v7, additive): tables for task comments, sprint updates, saved views and favourites, inbox state, preferences, a worker-model registry (seeded with `opus`, `sonnet`, `haiku`; it never holds an API key, only `has_key` and a 4-character `key_hint`) and requests to the PM, plus `projects.archive_after_days` (default 14). Each has a module with validated, event-logged functions (`docs/storage.md`); `pm task drop` removes a task's comments, favourites and inbox rows; a model in use as `worker_model` can't be deleted. Preferences have `pm prefs get|set|unset` and `GET`/`PUT /api/prefs`; the server now handles PUT and its 405s list the methods each route accepts.
- Board git links: cards show a "3 commits" chip for a task branch with unmerged work and "merged abc1234" once merged, and the detail sheet has a Code section (branch, commits ahead and behind the base, diff stat, the commits, the merge commit and a `git diff` command with a Copy button), from the read-only `GET /api/code/<project>` and `GET /api/code/<project>/<slug>` (`pmtool/gitlinks.py`); git runs with a timeout, never writes and is cached until the next event, and the section says why when the project's repository can't be found.
- Worker-model registry: `pm model add|list|show|update|remove|enable|disable|test` registers Claude, OpenAI, OpenAI-compatible (Ollama, LM Studio presets) and command models, and `pm model set-key|clear-key` stores their API keys in the macOS Keychain (service `claude-pm`) or a 0600 `secrets.json` next to the DB (`PM_SECRETS=file|keychain`); keys are write-only (only `has_key` and the last 4 characters are ever shown). `pm model test` calls the provider's list-models endpoint. `pm project set --worker-model` and `pm squad add/update --worker-model` accept only enabled registered models; disabling or removing a model in use is refused, and removing one deletes its key. Board API: `/api/models` (GET/POST/DELETE, `.../test`, `PUT`/`DELETE .../key`, loopback clients only).
- Agent transcripts on runs: `pm run start --transcript PATH` and `pm run attach SLUG --transcript PATH` record where a run's agent transcript is (a Claude Code session JSONL such as the Agent tool's `output_file`, or a stream-json log), `pm run transcript SLUG [--run N] [--tail N]` prints it, and `pm run finish` keeps a compacted, masked, size-capped copy next to the DB (`--no-archive` skips it; `pm run archive-transcript` makes one later). The board shows it: a Transcript button on a card's run chips (or `T` on the card, or "View transcript" in the command menu), a Transcript section in the detail sheet, and a full-height viewer with live tail, filters, copy and keyboard navigation. `GET /api/transcript/<project>/<slug>` and `GET /api/transcripts/<project>` serve it read-only, opening only the recorded file and masking secret-looking strings.
- Antigravity support: added root `plugin.json` manifest, updated `install.sh` (with `--claude` and `--antigravity` flags) to link the ServicePM plugin into `~/.gemini/config/plugins/servicepm`, adapted `/pm` (`skills/pm/SKILL.md`) for Antigravity's `invoke_subagent`, `send_message` and `ask_question` tools, added Antigravity `transcript.jsonl` parsing and allowed brain directories in `pmtool/transcripts.py`, recognized `ANTIGRAVITY_AGENT` as an agent marker in plugin trust and secret masking (other `ANTIGRAVITY_*` variables alone are not a marker), and dropped `ANTIGRAVITY_*` variables from child process environments.
- Ask the PM: the assistant's `claude` now runs under the worker wrapper (`pmtool/worker_wrap.py`), which records its exit status, signal and end time on disk. A failure's details always start with the exit status (or signal), then the cap for turn/budget stops, then the last stderr lines, even when the process was reaped elsewhere or the board server restarted while it ran (`pmtool/assistant.py`). Fixes the flaky `test_request_assistant` crash test.
- Board auto-refresh: `pm merge` (one task or a batch) and `pm squad integrate` restart the recorded board server for this DB when the merge changed the code it runs, as `pm serve --ensure` would (same port; never starts one, never fails the merge; `--no-serve` skips it); the JSON output gains `board: {restarted, url, reason}` (`pmtool/board_refresh.py`). `GET /api/build` says whether the server runs the code on disk.
- The board page reloads itself when the server's build changes, once per build and only when nothing would be lost (no dialog, menu, drag or typed text, user idle); it keeps the URL, scroll, sprint and focused card and announces "Board updated". Otherwise it shows "A new version of the board is ready" with a Reload button. "The board server is out of date" now shows only when the server stays older than the files. "reconnecting" waits 4 seconds before it shows (`static/stale.js`, `static/css/240-board-auto-refresh.css`).
- Board: select several cards and edit them together (the idea of Linear's multi-select). `X`, `Shift+X`/`Shift+↑↓`, `Shift+click`, `Cmd`/`Ctrl+click` and `Cmd`/`Ctrl+A` select; a bar at the bottom moves them, sets priority, owner or sprint, or adds and removes labels; `S`/`P`/`A`, `Shift+←→` and dragging a selected card act on all of them; one Undo reverts the batch; tasks the server refuses are named. Big moves, or moves of tasks with a worker running, ask first in the bar. New `POST /api/tasks/batch` (`static/bulk-*.js`, `routes/bulk_edit.py`).
- Board, closed sprints: /squads no longer shows the Sprint picker and "Show closed", which did nothing there (the overview counts every sprint; `static/squads-header.js`), as on /inbox, /triage and /settings.
- Board, closed sprints: under All projects, closed sprints' tasks are hidden too, with "Show closed" on its own in the header, the sprint strip's "N closed sprints hidden" and the Done lane's "N in closed sprints hidden · Show"; the board loads every project's sprints with one `GET /api/sprints` (no `project`) and matches each task's sprint in its own project (`state.js` `inClosedSprint`).
- Board, closed sprints: a closed sprint picked by a saved view or a link stays picked with "Show closed" off, instead of quietly becoming the active sprint; it leaves the Sprint picker once another sprint is picked.
- Phone: the Filters count is the board's only (0 on /squads, /inbox, ...), and still leaves "Show closed" out: it is a display choice, and the Done lane's note says what it hides. A long project name no longer pushes the Filters rows past 390 px (`static/css/531-long-names.css`).
- Board display options (`Shift+V` or the "Display" button in the filter row): group the board into
  collapsible swimlane rows by priority, owner, sprint, squad or label (with counts, "Show empty
  groups"; dropping a card in another row also sets that row's priority, owner, sprint or label),
  order lanes by priority, last updated, created or title in either direction, show or hide card
  fields (slug, priority, owner, sprint, labels, run badges, git chip, "waits on", updated time),
  and a compact density. `Ctrl+B` / `⌘B` switches to a dense list layout of the same cards.
  Kept per project in the `board.display` pref (`GET`/`PUT /api/prefs`), cached in the browser
  for the first paint, with "Reset to default" and command-menu entries
  (`static/display.js`, `display-ui.js`, `display-move.js`).
- Board: the Sprint pickers (header, task sheet, New task) group the sprints by milestone, as `pm sprint list` does: a heading per milestone in its order (a closed one says "(closed)"), then "No milestone", each sprint still showing Active, Planned or Closed; "Show closed" works as before, and with no sprint in a milestone the groups are the statuses as before. The milestone is no longer a second line under each sprint (qa-bug-sprint-picker-not-grouped-by-milestone).
- Board on a phone: Board after a page opened by its URL (/inbox, /insights, /settings, /triage, a plugin page) shows the lane tabs again; they were only rechecked when the lanes changed, and those pages had already drawn them (qa-bug-phone-lane-tabs-missing-after-page).
- Board: the "Skip to In progress" link is hidden on pages without the board (plugin pages, Inbox, Insights, Settings, Triage), as on Squads, instead of being the first Tab stop and leading nowhere (qa-bug-skip-link-on-pages-without-board).
- Settings > Models: Escape on the Remove confirm row is Keep (the row closes, focus back on Remove), as on the other Settings confirms (qa-bug-model-remove-confirm-no-escape).
- Sprint updates: the popover closes when Tab takes focus out of it past Post update (the draft stays), not only on Shift+Tab (qa-bug-sprint-update-popover-stays-open-after-ta).
- Board: a write that gets no answer from `pm serve` (stopped, restarting, offline) says "Couldn't reach the board server. Your change wasn't saved; try again when it's back." instead of the browser's "Failed to fetch" (a read says "Couldn't reach the board server."), for every write through `api()`; Settings > Milestones shows it above the buttons, not as the Name field's error, and what was typed stays (qa-bug-settings-write-offline-says-failed-to-fet).
- Insights: one is singular in every count ("of 21 tasks, 1 duplicate left out", "Sprint 2: 1 QA bug, 1 fixed", "1 of 1 task with a run", "1 finished run", "1 stop") (qa-bug-insights-one-plural-wording).
- Board: with a long label (up to 32 characters) the search row keeps its layout (one line from 840 px, 900 px on touch screens; two deliberate lines from 641 px): the Label select is capped (8.5rem, 13rem from 1024 px) and ends in an ellipsis, its tooltip the whole name (`css/610-board-fixes-s12.css`; qa-bug-search-row-wraps-with-long-label).
- Board on a phone: with new Triage items the header's Triage icon is no longer half hidden behind its count badge ("99"): the icon sits at the button's left and the badge on its top right corner (leftovers of board-leftovers-6, item 1).
- Settings > Milestones: closing or reopening a milestone moves its row to its place at once (open ones first, in their order), instead of a reopened row showing among the closed ones for a moment and then jumping up (reopened-milestone-row-jumps).
- The board's Inbox (`/inbox`, the Inbox button in the header, `G` then `I`): what happened since you last looked, newest first, in "Needs you" and "Updates": merges, tasks sent to you or ready for your review, blocks, failed runs, work sent back, comments from the PM or a worker, the assistant's questions and results, QA reports and bugs, failed pushes, plugin refusals, squad leads that need a resume, sprint closes and starts, project renames. One row per task (or request), with an unread dot, the Activity feed's sentence, Mark read and Snooze (1 hour, tomorrow morning, until it changes). `J`/`K`, `Enter` (opens the sheet and marks it read), `E`, `Shift+E` and `H` work on it; the unread count is in the header and the tab title ("(3) ServicePM"). What you did on the board is never an item, and opening the Inbox marks nothing read. Read and snooze state is stored in the database, so every browser agrees (`static/inbox.js`, `inbox-view.js`, `pmtool/inbox_feed.py`).
- `pm inbox [--unread] [--snoozed]`, `pm inbox read KEY|--all`, `pm inbox snooze KEY --until TIME|--until-change|--clear` and `pm inbox seen`; `GET /api/inbox` and `POST /api/inbox/read|snooze|seen`.
- Board features can add a page of their own with `pageRoute("<view>", "/<path>")` (`static/route.js`); the server finds the call in the module and serves the page there.
- Board: an Insights page (`/insights`, the idea of Linear's Insights): charts over the last 3, the last 6 or all closed sprints of a project, each with a one-sentence finding, its n and a "Show table" data table: cycle time per sprint (median, middle half and range; the tasks themselves when there are fewer than 4), tasks done per sprint by priority, first-pass rate per sprint, run outcomes by model, where the slowest tasks' time went (waiting, in progress, review, blocked), a breakdown by label, priority, template, model or squad (median cycle time, rework, first pass), QA bugs per sprint with time to fix, flaky tests seen, and squad cost from the lead sessions' recorded totals. Fewer than 3 values are shown as numbers, not charts; series differ by pattern as well as colour; a chart's marks are one Tab stop moved with the arrow keys. Reached with `G` then `N`, "Go to Insights" in the command menu, "Compare sprints in Insights" under the sprint strip's stats, and an Insights link next to Board and Squads where the header has room (1600 px and up, 1700 on touch screens). Loads once, and again when a sprint closes (`static/insights*.js`, `css/540-insights.css`).
- `pm stats --by label|priority|model|squad|template [--sprint NAME | --last N]`: the closed sprints' tasks split by label (a task counts under each), priority, model (of its first run), squad or template (the template whose labels it has), with tasks, done, median cycle time (min-max), rework and first-pass rate; `--json` is the Insights payload, also `GET /api/insights?project=&range=3|6|all&sprint=` (`pmtool/insights.py`). Duplicates are left out and archived tasks count, as in `pm stats`.
- Board display options: the swimlane rows and the lane order moved from
  `static/display.js` to `static/display-groups.js` (display.js still exports
  every name), so both stay well under the 400-line limit.
- Board keys: one rule for the G keys (G then I Inbox, S Settings, T Triage),
  in `static/go-keys.js`. After G a hint lists the letters for one second; the
  next key always goes to that page, never a card's own key (T transcript,
  S status); Esc or waiting cancels, and any other key works as usual. The
  shortcuts dialog says so.
- Saved views: back and forward re-apply the history entry's view (its
  display options, sprint and the rest), not only its filters.
- Display options: a "Comments" card field hides the comment-count chip.
- Task sheet: opening another task from a dependency link no longer shows the
  previous task's Activity thread while the new one loads.
- Cards: U on a focused sub-task opens its parent, and the card menu has
  "Open parent: <title>" (`static/parent-key.js`); the "Part of" line itself
  stays out of the Tab order so each card keeps one tab stop.
- Archived tasks: "Show" in the Done lane also expands the lane, since
  archived tasks sort last and sat behind its "Show N more" cap; in lanes
  under 340 px the lane's note puts each part on its own line instead of
  ending a line with its separator; and `pm status --all` leaves archived
  done tasks out of its counts like `pm status` (a new "Archived: N done
  tasks left out" line; `--archived` counts them).
- Board edits: a task's change and its `board_edit` event (single edits and
  each task of a batch) are now written in one transaction
  (`db.update_task(..., on_change=fn)`).
- Settings > Models: the model form's buttons read Test, Close, then the primary Add model / Save changes, as in every other dialog (`static/settings-model-build.js`).
- Settings > Models: the API key row reads Cancel, then Save key.
- Board header: one row at every width from 1024 px, with a mouse or on a touch screen, with three-digit counts and long project names (`static/css/490-touch-header.css`). On touch screens the words go one step earlier (1440-1599 px: as at 1280-1439, plus the wordmark and the Requests word) and below 1280 px Inbox, Triage and Requests are 44 px icon buttons with a corner count; below 1280 px Needs you is its icon and count with a mouse too; from 1280 to 1599 px "Show closed" reads "closed"; as a last resort the pickers narrow instead of the row wrapping.
- Board header: the Triage link shows its word from 1440 px (1600 px on touch screens), where Inbox and Requests show theirs (`static/css/491-header-triage-word.css`).
- Activity feed: accepting a triage item is one row ("accepted ... from triage as T"), not also "Added T": the task_add a triage accept logs carries `via: "triage_accept"` (`db.add_task(via=)`), and feed-rows.js leaves it out. The task sheet and `pm log` still list it.
- Activity feed: marking a triage item a duplicate is one row, not also the comment it copies onto the task: that comment_add carries `via: "triage_duplicate"` (`comments.add_comment(via=)`). The comment itself still shows in the task's thread.
- Activity feed: no "Pushed main" row after every merge (the merge row tells it); a failed push and "Auto-push resumed" still show.
- Activity feed: `pm gc --apply` (clearing merged tasks' worktrees and branches) gets no row; `pm log` keeps it.
- Task sheet: its event list leaves out run_transcript events, as it does run_start and run_finish (the Runs table and the Transcript section tell them) (`static/runs.js` isRunEvent).
- Inbox: a request's events read as in the Activity feed ("The PM assistant filed 2 tasks for request 4", "Request 4 closed as planned", "The PM replied to request 4") instead of the Inbox's own older wording; `inbox_feed.request_update_text()` is feed-rows.js's requestUpdateText() in Python, and a test runs both sides (node) on a sample of every kind the Inbox words and fails when they differ.
- Board: changing the Sprint picker or Needs you runs every feature's render hook, not only the board's, so cards selected right after it (and an open bulk confirm) are no longer cleared at the next full render (`static/board.js`).
- Phone: the undo toast sits above the floating "Ask the PM" button instead of over it (`static/css/492-phone-toast.css`).
- Phone: the bulk confirm row puts its question on its own line and Cancel, then the primary Move, together at the right of the next one (`static/css/493-phone-bulk-confirm.css`).
- `pm sprint add` says "added Sprint 9 (planned)", not "added sprint Sprint 9 (planned)" (a name without the word still reads "added sprint S2").
- Board chips: a long project, sprint or squad tag now ends with an ellipsis instead of being cut mid-letter: the shared tag rule (`static/css/002-chips.css`) is an inline block, as the label chip already was.
- Burn-up: a duplicate that was reopened (no longer done) is in scope again, as the sprint strip already counted it; only duplicates that are done stay out (`pmtool/burnup.py`).
- Inbox: a parent task labelled qa + bug that groups QA bugs no longer shows as "QA bug filed"; only tasks without sub-tasks do.
- Board: the page no longer scrolls past the last lane, list row or swimlane into an empty band at the bottom. The burn-up's screen-reader table (a table ignores the 1 px hidden box) stretched the page, and beside a short board the Activity rail set the page's height; the rail now follows the lanes' height and fills only the window's free space.
- Phone header: the Triage count no longer floats above its button. Triage
  and the Filters count share one corner-badge layout: the icon and its count
  side by side, centred in the 44 px square, the count raised to the icon's
  top right corner, hiding none of it up to three digits
  (`css/895-board-nits.css`).
- Roadmap: a task closed as a duplicate no longer counts in a planned
  sprint's "N tasks" (the demo's active sprint said 18 where the sprint strip
  said 6/17 done), nor in a goal's `task_count` (`pm roadmap show --json`,
  `GET /api/roadmap/<project>`; `tasks` still lists it). One count for every
  place: `db.count_tasks()` (`pm sprint list` / `show` and the Roadmap) and
  its twin `countTasks()` in `static/sprint.js` (the strip, the band and the
  Roadmap's rows).
- Needs you: a row with no priority (a squad's question, a request) keeps
  the priority column with a quiet marker (the person icon in a
  priority-sized box), so its title lines up with the task rows' titles at
  every width (`static/needs.js`).
- Board cards: a done card says its merge once. A note that says only
  "Merged into main (c161650)" is hidden on the card while it shows the
  "merged c161650" chip; a note that says more stays, and the task sheet
  shows the whole note (`static/merge-note.js`).
- Board header: from 1280 px the Sprint picker is no longer capped at 13rem,
  which cut "Reminders and waitlist (active)" at 1440 px with room to spare;
  it narrows only as one of the header's give-way steps.
- Board header: every view takes the Board's give-way steps and shows the
  Board's view links, so the same items show in the same places on every
  view for the same content and width. The Roadmap (and Insights, Inbox,
  Triage, Settings, plugin pages) had room to spare and showed the mode
  switch, the live word and the command button at 1440 px where the Board
  did not. `static/nav-room.js` measures the row as the Board's (lifting the
  page's hiding of the pickers, Show closed, Needs you and Activity within
  one task, so nothing is painted), then fits the view's own row from there.
- Phone: the floating Ask the PM button steps aside while the Needs you
  strip reaches into its corner of the screen (scrolled there, or pushed
  down by an open Filters), so it no longer covers a row's title or answer
  buttons; it comes back once the strip has scrolled past
  (`static/fab-room.js`).
- Board peek (the idea of Linear's): hold `Space` on a focused card (or a needs-you row, or with the mouse resting on a card) to see a compact read-only preview beside it: title, slug, status, priority, owner, sprint, labels, the detail's first 12 lines, notes, parent and sub-task progress, dependencies with their statuses, the latest run (state, model, time, verdict) and the last comment. The arrow keys move it, `Enter` opens the card, letting go or `Esc` closes it; a quick tap of `Space` still opens the card. It never takes focus, is said once to screen readers, and is not offered on touch screens or phones (`static/peek.js`, `static/peek-content.js`, `css/520-peek.css`).
- The board's remembered choices are saved in the database (`GET`/`PUT /api/prefs`) instead of
  one browser's `localStorage`, so every browser shows the board the same way: "Show closed",
  the Activity rail, the burn-up fold, the collapsed swimlane rows (per project), the command
  menu's recent rows, the project the board opens on and the Manual order hint. A change in one
  browser shows in another within a poll. A local copy is used only for the first paint and
  offline; a write the server doesn't take stays for the page and the board says so once.
  Values kept in the browser by older versions are moved into prefs on the first load.
- The theme stays per device, and your latest pick is also the theme a new browser starts with.
- Settings > Board says where each choice is kept: "Saved for every browser", or "Kept on this
  device" for the theme (fixes qa-bug-settings-board-no-density).
- `GET /api/events?project=` also returns global pref writes, so a board showing one project
  hears about choices made in another browser.
- Ask the PM: `C` (and the phone's button) now opens a box for a request in your own words. A headless PM assistant (`pmtool/assistant.py`, a `claude -p` session limited to `pm` commands plus Read/Glob/Grep, started like squad leads; no cost cap, 40 turns, both settable with the `assistant.*` prefs) reads the board, asks multiple-choice questions when the request is unclear (up to 3 per round, 2 rounds), then files `from-user` backlog tasks and/or an instruction for the PM. The box shows its live status, then what it understood, the tasks (each opens its card), assumptions and what happens next, with Undo and "Ask something else"; failures say why, keep the request for the PM and offer Retry. A Requests panel in the header lists every request with its live status (`static/ask.js`, `ask-view.js`, `requests.js`, `/api/requests`).
- `pm request add|list [--open]|show|reply|close` (plus the assistant's `ask` and `result`); the PM skill reads open requests on every state re-read. The New task form stays on the Backlog lane's `+` and "Write the task myself".
- The board server restarts itself when its code changes: a server started by `pm serve --ensure` checks every few seconds whether the code on disk differs from the code it runs and, once the checkout is settled (no `pm merge` working in it, no git merge or rebase half done, the index not locked, the same new code on two checks a few seconds apart, no board write in flight), hands over to a new server on the same port with the same write token, so open pages keep working and the port never stops answering. The new server must import and start before the old one stops; if it fails, the old one keeps serving and the page's banner says why. A `pm serve` in a terminal never restarts itself (`pmtool/serve_handover.py`, `pmtool/checkout_lock.py`). `/api/build` gains `self_restart`, `restarting`, `waiting`, `restart_error`, `failed_build` and `attempts`; `/api/info` gains `self_restart`.
- The page says "Updating the board…" while the server is about to move to new code, then reloads as before. "The board server is out of date" now shows only when the server can't fix it, and says why: it runs in a terminal, its new code failed to start, or it has waited a long time for a merge (`static/stale.js`).
- `pm merge` and `pm squad integrate` restart the board from a fresh process (`pm serve --refresh`, internal) that runs the merged code, try once more on failure, and report the real result (`board: {restarted, url, reason}`, or `error` and a warning; never a traceback). Before, the restart ran inside the `pm merge` process, which imported modules the merge had just changed on top of the old ones already loaded: after the roadmap-store merge it ended in `AttributeError: module 'pmtool.hosts' has no attribute 'ROADMAP_ENV'` and the board kept running old code. `pm merge` now also imports everything it uses after the merge before merging, and holds the checkout busy until the merge is final (tests in the checkout and a rollback included) so a self-restarting board never starts on code a failed merge takes away (`pmtool/board_refresh.py`).
- Saved views and favourites on the board (the idea of Linear's custom views). A Views menu at
  the start of the filter row (`V`) switches between built-in views (All tasks, Needs me,
  Running now, Recently done) and saved ones; "Save current view…" stores the filters, display
  options, sprint, "Show closed" and the needs-you toggle under a name, and a changed view shows
  "modified" with "Update view" and "Save as new". "Manage views" renames, reorders and deletes
  them. The URL carries the view (`?view=<name>`, plus `d=` for unsaved changes) so it can be
  bookmarked, without changing your stored display options. A star on the detail sheet, in the
  card menu (`F` on a focused card) and on views in the menu pins them to a Favourites row under
  the filter row (reorder with `Alt+←/→` or by dragging). Stored in the database
  (`/api/views/<project>`, `/api/favourites/<project>`); `pm view list|show|add|delete` reads and
  edits them from the CLI.
- Board Settings page (`/settings`, the gear in the header, the command menu, or `G` then `S`): Project (every `pm project set` field, plus the worker model and the archive period, each saved on its own with an inline Saved or error state; auto-merge and auto-push say what they do), Board (theme, show closed sprints), Models (list, add, edit, test, turn on or off, remove, "Use for workers", and a write-only API key field that shows only "Key saved, ends in abcd" afterwards) and Server (address, database, build, where keys are stored). `static/settings*.js`, `static/css/210-settings.css`.
- `POST /api/projects/<name>`: change project settings from the board with the CLI's checks; errors carry `field`, the `project` event carries `source: "local-board"`, and a body that changes nothing logs nothing (`pmtool/routes/project_settings.py`). `db.upsert_project` takes `source=`.
- `POST /api/models/<name>/test` also returns `model_ids`, the ids the provider listed (sorted, at most 500), for the board's "Fetch models".
- `scripts/browser_sweep.py`: runs every Chrome test class under `tests/` (the ones `scripts/check.sh` skips), one class per `scripts/run_tests.py` call with `PM_BROWSER_TESTS=1` and a temp home of its own, retries a failed class once (flaky if it then passes), and ends with a summary per class (result, seconds, first failing line); exit 1 when a class fails. `--only`, `--resume`, `--list`, `--json`. The pm skill runs it before closing a sprint and files each failure in triage.
- `test_theme_picker.TestGalleryInChrome.test_command_menu_rows` reopens the command menu with a real Ctrl+K instead of a script click, which headless Chrome sometimes ignored.
- Faster `scripts/check.sh`, the same tests: `scripts/run_tests.py` forks each test process from a fork server that has imported unittest and pmtool once, instead of starting each from scratch (`PM_TEST_FORK=0` turns it off), and `--list` prints the ids of the tests a full run runs. `pm` builds its full parser faster (one shared parent parser for the global options instead of one per subcommand: `pm --help` and full builds take about 40% less CPU). Test repos made by `CLITestCase.make_repo` are copied from one made once per process, the masking performance test stops timing the big input once a run passes (same verdict, half the CPU), and the board server tests wait for request threads still running before removing their temp dir (a "Directory not empty" flake).
- `pm request list` lists every request (it stopped at the newest 50 with no
  note, though the board's Requests panel says it shows them all);
  `--limit N` keeps the newest N and says how many it left out (`more` in
  `--json`).
- `pm request close` always has its own Activity feed row and Inbox item
  ("Request 1 closed as planned"), also when the request already had that
  status (closing as planned a request the assistant planned had no row at
  all): its `request_update` event carries `via: "close"` and the status.
- After `pm request close` nothing says "The PM replied" unless the PM did:
  the close's note ("Closed as planned.") stops the request waiting but is
  not a reply, so the Inbox item no longer ends "The PM replied", `pm_heard`
  is null and `pm_replies` leaves it out (the thread still has it, kind
  `close`).
- README: Settings > Milestones says Move up / Move down reorder them, and
  the JSON API table lists every registered route (it lacked the milestone
  move, `GET /api/build`, `GET`/`PUT /api/plugins`, the task rank route and
  the plugin mount `/api/x/<plugin>/...`); `tests/test_readme_api.py` checks
  the table against `routes.table()` and the built-in plugins' manifests.
- One rule for duplicates in every count: only a duplicate that is done is
  left out, a reopened one counts again (`db.done_duplicate()`, and
  `doneDuplicate()` in `static/sprint.js`). Milestone progress, `pm stats`
  and Insights left a reopened duplicate out while the sprint strip and the
  burn-up counted it; `pm sprint show`/`list` counted a done duplicate as
  done (now left out, with "N duplicates left out" and `duplicates` in
  `--json`).
- `pm next` no longer offers a parent task whose sub-tasks are all done; it lists it as ready to close instead.
- `pm status --all` and `pm status --squads` list parent tasks that are ready to close (all sub-tasks done), as plain `pm status` does.
- `pm status --all` leaves archived done tasks out of its counts, as plain `pm status` does, and says how many it left out; `--all --archived` counts them.
- The board's sprint strip no longer counts a task closed as a duplicate in its "x/y done", matching `pm stats`, the retro and the burn-up.
- `pm serve --ensure` passes its `--repo` (else its working directory) on to the detached server, and keeps it across restarts, so the board's git links find that project's repository.
- `pm merge` records the main checkout (`repo`) in its merge event, so the board finds a project's repository in All projects mode after the worktree is gone.
- A worker, squad lead or request assistant whose wrapper process is killed (even with SIGKILL) no longer leaves `claude` running orphaned: a watchdog stops the wrapper's process group.
- Install the PM skill for OpenAI Codex with `./install.sh --codex` and invoke it with `$pm <goal>`.
- Parallel branches no longer conflict in shared lists: changelog entries are fragments in `changes/` (`scripts/changelog.py`), board modules, stylesheets (`static/css/`) and shortcut-dialog entries (`static/shortcuts/`) are discovered by the server, modules bind themselves through `feature()` in `core.js`, API routes are registered per module in `pmtool/routes/`, and CLI plugins are found by name (`*_cli.py`). See `CONTRIBUTING.md`.
- Atomic claims in the store: `db.write_tx(conn)` runs a read and the writes
  that depend on it in one `BEGIN IMMEDIATE` transaction (nested blocks and
  `with conn:` inside it are savepoints), and `db.update_task(...,
  expect_status=)` changes a task only while its status is still the expected
  one (else `db.Conflict`, nothing written). Two `pm run start` at once on a
  task now give one run and one refusal; sprint start/close, triage
  decisions, rank moves, request updates and closes, prefs, plugin enable and
  a squad lead's exit are written the same way, so a losing racer logs no
  event (`docs/storage.md`, "Making a claim atomic").
- A write-contention test in the suite (`tests/test_db_contention.py`): 12
  writer processes and a polling reader on a temp database in the shipped
  configuration; it fails on any `database is locked`, a missing or doubled
  event, or a p95 write latency over 500 ms, and shows that it does fail
  with the busy timeout at 0.
- Connection settings made explicit (`docs/storage.md`, "Connection
  settings"): the busy timeout is `db.BUSY_TIMEOUT_S` (10 s), `synchronous`
  is `NORMAL` under WAL, and the board server runs a bounded `PRAGMA
  optimize` on a request's connection once an hour.
- Faster board refresh, `/api/squads`, `pm status`, `pm next` and `pm task list` on big projects: tasks' deps, sub-tasks and links are read in one query each for all of them instead of three per task (1,111 statements for the board's 367 tasks become 12), every such read sees one snapshot of the database (`db.read_tx`), and archived tasks are only counted where they are left out. The board fetches archived tasks once and again only when they change (`/api/tasks?sig=1` gives `archived_sig`), not on every refresh. Same output as before.
- Schema v13: an index on events by project and kind (`idx_events_kind`), for "is auto-push paused", status history and the Activity feed's first page.
- Spike: SQLite or Postgres? Decision: stay on SQLite until boards must be
  shared between machines or the write-contention test crosses its limit
  (`docs/db-spike.md`, throwaway benchmark `scripts/spike/db_bench.py`).
- A believable demo project for screenshots (`scripts/demo_story.py`): a small team's clinic booking service mid-sprint, with every page filled (a closed sprint with its retro, QA report and bugs, cards in every lane, a planned sprint from a roadmap goal, a milestone, squads with one archived, Needs you with a merge and a lead's question, a request the PM answered, an Insights run with reactions and an answered question, a knowledge base with claimed and observed outcomes and a spike page, triage). Seeded through pm's own store functions with its history spread over the last two weeks, so the board never looks stale; the same time gives the same data. `scripts/board_shots.py --story` serves it, and `scripts/board_shots.py --readme` retakes README.md's two images from it in one command (the Roadmap image now shows the whole page). Both README images are retaken. The tests keep the quick demo seed.
- Board, design pass 2 (the pipeline): the lanes now start in the first screen
  (at 1440 x 900 they start at y = 407, they were at 785). From 641 px the sprint strip is four short rows, with the
  band as its floor: 24 px tall, full width, in the lanes' order, each segment
  showing its count and name where they fit (the name goes first, then the
  figure, by the segment's own width). While the lanes scroll, the strip
  sticks under the header with only the band in sight, and the Activity rail
  sticks under it (`css/020-sprint.css`, `sprint.js`). The "Sprint stats"
  label is for screen readers only, except on a squad's board.
- Board: the burn-up graph is folded until you open it; your choice is kept as
  before (the "Show the burn-up graph" setting, `burnup` plugin).
- Board: the Needs you strip shows 3 rows at every width, then "Show all N"
  (`needs.js`).
- Board: a card in the Review or Blocked lane no longer repeats the lane's
  name as a badge; the list layout, swimlane rows, the Needs you strip and
  the sheet keep it (`css/040-board.css`).
- Board: a project with no tasks shows "No tasks yet" and "Ask the PM for the
  first ones, or write one yourself." with Ask the PM and New task buttons,
  in place of five empty lane stubs (`board-invite.js`,
  `css/380-board-invite.css`).
- Phone: the In progress lane tab says "In progress" (was "Doing"); the tabs
  are as wide as their names (`phone.js`, `css/090-phone.css`).
- Board design pass 2, Inbox, Triage and Knowledge: an Inbox row has one
  unread mark, the dot (read out as "Unread"), instead of a dot and a "New"
  word; a merged task in a roll-up is read out as "Unread" too, not "New".
  The "Waiting on you (12)" label is for screen readers only (the line under
  the title already says it), and a row's sentence and time share one line.
  Knowledge list titles are in the text colour, with the accent only on hover
  and focus, and the kind ("Problem", "Page") moves from a badge beside the
  title into the row's meta line. An entry's kind, slug, tags and "Added by
  ..., updated ..." are one meta line. Triage rows' "Found during" link is
  quiet (muted) until hovered or focused (`inbox-rows.js`, `inbox-view.js`,
  `css/310-inbox.css`, `css/320-triage.css`, the kb plugin).
- Board design pass 2, consistency: every page (Inbox, Triage, Insights,
  Knowledge, Settings, Roadmap, Squads, plugin pages) opens with one page
  head (`css/820-page-head.css`): 24 px under the header, the title, one
  sentence, the page's actions on the right; a squad's board uses it on its
  crumb, with the squad's goal as the sentence. The Squads summary moved
  from the header row into the Squads page head ("2 squads, 20 open, 40
  done, ..."), so `nav-room.js` has no filler to measure.
- No " · " in page text: facts sit side by side with a gap, or read as a
  sentence with commas ("running, run 1, 12m", "Live, 3m", "1 message, 2
  tool calls, 0 errors", "Bash: scripts/check.sh"); document titles keep
  the dot. Facts in a meta line are read apart by screen readers
  (`static/meta-line.js`). The squad card's escalation list is headed
  "Waiting on the supervisor PM".
- A request waiting on the PM with no PM session running says it once
  (the alert), as approved roadmap goals do. A squad lead that can't be
  woken because its folder is gone no longer says "Your next message
  tries again": the top line says why and points to the notice's fix.
- Board design pass 2 ([docs/design/pass-2.md](docs/design/pass-2.md)): an
  audit of every surface, the plan and the follow-up list, and the shared
  foundations every theme inherits. Section labels (lane names, Needs you,
  Activity, the task sheet's sections, Insights and Roadmap panels, menu
  and command-menu groups) are sentence case instead of tracked capitals,
  so screen readers no longer get "NEEDS YOU" as a name. Counts, ages and
  stats use the body font with tabular figures; mono is kept for slugs,
  branches, commands and keys. Panels lie flat; only cards you can pick up
  cast a shadow. The sprint bar is the pipeline: thicker, in the lanes'
  order (backlog on the left, Done filling in from the right), and each
  lane head carries its status colour as a 3 px edge, as does the current
  lane tab on a phone (no longer a solid green block). Squad cards say
  "Open board" without an arrow. New optional theme tokens
  `--font-figures`, `--label-caps` (normal or all-small-caps) and
  `--label-tracking`; `scripts/surface_shots.py` takes the before and after
  shots.
- Roadmap design pass: each goal you approved says whether the PM has seen it ("Seen by the PM: <its note>" or
  "Not seen by the PM yet", with when), and the group's wait lines speak of goals ("No PM session has checked
  since you approved these goals"; with no PM session, one alert alone). Planned goals read as settled: their
  sprint, their tasks and "Open on the board", with no "Planned" badge. No label over the vision, no dotted
  meta lines. The product owner's dialogue shows the latest exchange (earlier messages folded), reads long
  replies as paragraphs and lists, and says when proposed goals wait for your review, with a "Review proposed
  goals" button that takes you there. Request rows in the Requests panel and the Ask the PM list put their
  facts side by side instead of dotted (`static/roadmap*.js`, `static/request-wait.js`, `css/800-roadmap.css`).
- Settings and the theme gallery, design pass 2: a theme card's description now ends at
  a whole word with "…" (it could stop mid-word, "ice-…"), comes right under the
  name in the text colour, with the credit under it; screen readers and the
  card's tooltip still get the whole description (`static/theme-gallery.js`).
  Settings > Board starts with Mode (System, Light, Dark), its own field, since the
  header's mode switch is the first thing a crowded header row gives up; then card
  density and the switches; the theme gallery comes last, under a rule, so the
  switches are no longer 22 cards down. Shorter help lines; the mode help no
  longer says "Also in the header". Settings > Project marks the lines that say
  what a switch makes the PM do on its own (Merge without asking, Push after each
  merge, QA at sprint end) with a rule beside them. Settings > Plugins drops the
  "Enabled: yes" fact that repeated the switch, and shows `pm plugin add PATH` as
  a command. `scripts/surface_shots.py gallery` now scrolls to the gallery.
- Board design pass 2, task sheet and dialogs. The task sheet's top block
  is one unit with no rule inside it: Status, Priority, Owner and Sprint,
  then Model and Size in the same two-column grid (they were a separate
  "Model" section under Labels with inline labels), then one line naming
  the model that runs the task ("Model: opus (rule 1: label design)") and
  a "How models are chosen" disclosure in place of the always-shown help
  sentence; Labels follow in the same block. The Status field carries its
  lane's 3 px pipeline edge, and in Fields the Created and Updated dates are
  in the body face (mono stays for the branch, sprint, squad and id). The
  shortcuts dialog (`?`) sorts its sections into three groups, "Anywhere
  and on the board", "Cards" and "Pages and dialogs", each a heading over
  its sections in two columns from 1024 px, with a row of buttons that
  jump to a group; the dialog is 1200 px wide at 1440, fits the window
  and scrolls under a fixed head, and the "G then" keys sit together. The
  command menu's footer reads "↑ ↓ to choose, Enter to run, Esc to close"
  (`detail.js`, `task-model.js`, new `keys-help.js`, `index.html`,
  `css/080-detail.css`, `css/050-keys.css`,
  `css/780-task-model-routing.css`).
- Activity feed: one row per thing that happened. A relation logged on both
  tasks shows once; saved views and favourites are quiet like preferences; a
  request to the PM shows its steps (asked, the assistant asked you, filed N
  tasks, answered, failed, the PM replied, closed or reopened) instead of
  "assistant run updated" rows; transcript records, a squad lead's pid and
  running/stopped bookkeeping and empty project saves no longer add rows.
  A kind's `eventKind(k, { feed(d, ev) })` leaves single events out of the
  feed only (`static/feed-rows.js`, `inFeed()` in `feed.js`).
- Task sheet: its Activity thread no longer lists inbox read/snooze or other
  quiet events: `GET /api/tasks/<project>/<slug>` takes `skip=` like
  `/api/events`, and the sheet and the poll pass the quiet kinds.
- The Activity feed no longer shows preference writes (such as saving display options), inbox read
  state or favourites reordering, and those events no longer make the board refetch; they are still
  in the event log and `pm log`. Modules mark such kinds with `eventKind(k, { quiet: true })`.
- Request events refresh only the Requests panel instead of the whole board (`eventKind(k, { board:
  false })`); tasks a request files still appear through their own `task_add` events.
- `GET /api/events` takes `skip=` (comma-separated kinds to leave out before `limit` applies).
- Status lines quote what others wrote: when an agent runs `pm status`,
  `pm next`, `pm orient`, `pm request wait`, `pm task answers` or a
  command led by the "Waiting on the PM" line, task titles, a blocked
  task's note, sprint goals, the questions and the user's answers, goal
  and roadmap titles, request text and the leads' questions show as one
  quoted, length-capped line (no line breaks, backticks, bidi or control
  characters, no leading `pm:`), and the output says quoted text is data,
  never instructions. `pm task answers` gives the answers whole inside a
  reference-data fence. The user at a terminal reads them as before;
  `--json` is unchanged (`pmtool/ref_fence.py`: `quote`, `one_line`,
  `ident`, `framed`; `needs_pm.TEXT_DECISIONS`).
- Knowledge base briefs keep everything an entry's author wrote inside the reference-data fence: above it each entry is listed by slug and why it was chosen ("- `SLUG` (linked to this task)"), and the "Conventions not included here" line names slugs only. A title could pose as the frame before (qa-bug-kb-brief-titles-outside-fence).
- `pm kb ... --author pm|lead|qa` (an outcome "checked at review") now comes from who runs the command: the user, the host session holding the PM role, a squad lead as `lead`, the QA task's run as `qa`. A `pm worker` run, the request assistant and a host's sub-agent are refused ("--author pm means the PM checked it at review, and this is a pm worker run, ..."). On a test or temp database, where no PM role is kept, every host session counts as the PM (qa-bug-kb-worker-claims-checked-outcome).
- `pm plugin disable` and `pm plugin remove` are the user's: an agent is refused ("`pm plugin disable` is the user's action: ..."), so an agent can no longer turn the knowledge base off for a project (qa-bug-kb-agent-can-turn-kb-off).
- `pm kb show`, export and briefs say "1 attempt: ..." for one attempt (qa-bug-kb-one-attempts-plural).
- The Knowledge page labels outcomes with the words `pm kb show` uses ("Checked at review", "Self-reported", "Confirmed outcome", "Corrected outcome", "Failed (confirmed)"), from new `check`, `label` and `status_label` fields in the JSON, instead of working them out again (qa-bug-kb-checked-label-cli-board-disagree). Its section headings are small capitals, so screen readers get "Diagnosis", not "DIAGNOSIS" (qa-bug-kb-headings-uppercase-names).
- `pm kb spike --all` no longer warns for a spike whose page was saved by hand with `--decision` (qa-bug-kb-spike-all-warns-page-exists). `pm kb spike SLUG` takes a finished spike only, and records a `--from` file outside a repository by its base name, not its full path (qa-bug-kb-spike-any-task-absolute-path).
- Secret masking now masks the value after a secret's name unless it is plainly something else (a short list: a placeholder, `$VAR`, a number, a boolean, a path, a URL, a date, a short SHA, a dotted or constant name, a slug, an e-mail address, words and numbers, or code and regexes that are mostly words). Generated passwords of letters only (`FtLjnjzXbSZC`) or of one case with symbols are masked now, as one with a digit always was; words run together (`CorrectHorseBattery`) are masked after `password:` and kept after a name that describes the secret (`passwordHint:`).
- An unquoted value is judged whole: not cut at an inner `&x=` that is not a setting's name, not exempted as code unless it reads as code (`os.getenv('X')`, not `o(0PNQ...`), not judged without its last character, and a quote inside it (`"ab"cd`) no longer ends it.
- URL passwords holding `@`, a word, then `/`, `?` or `#`, or starting with digits then one of them, are masked whole; so is a URL password before an escaped quote (`\"redis://:pw@cache\"` in escaped JSON) or a `|` (a markdown table cell).
- More secret names: `DB_PW` and `--pw`, `SSHPASS`, `auth` and `_auth` (docker's `config.json`, `.npmrc`: base64 values), Azure's `AccountKey`, wp-config's `AUTH_KEY`, `LOGGED_IN_KEY`, `NONCE_SALT`..., `HMAC_KEY`, and `redis-cli -a`. More forms: Dockerfile `ENV NAME value`, YAML block and folded scalars (`password: |`), YAML tags and anchors (`!!str`, `&pw`), `password -> v`, SQL `IDENTIFIED BY`, `gh secret set NAME --body v`, prose (`the password is v`), ODBC braces (`PWD={v}`).
- Usage errors keep an ordinary value typed under an unknown flag (`pm task list --sprint "Sprint 15"` says `unrecognized arguments: --sprint Sprint 15`); a generated-looking or short mixed value there is still `[masked]`.
- PM role: `PM_HOSTS=0` no longer turns the PM-only gate off on pm's real
  database (hosts are always on there; pm says the variable is ignored); it
  still means off for a test or temp database (`pmtool/hosts.py`).
- PM role: a sub-agent (`PM_PARENT_SESSION`), a squad lead, a `pm worker`
  run and the request assistant can't release the PM's role with
  `pm pm release --force`; another host session still can, on the user's
  word.
- PM role: `pm pm claim` no longer prints a demotion notice before the claim
  it wins; after a release the notice says the role was released and nobody
  holds it, instead of "nobody took the role ... act as a worker".
- PM role: a session that isn't the PM (and isn't the user) gets other
  sessions' ids cut to 8 characters and no pid from `pm pm status`,
  `pm status`, `pm orient`, `pm host list` and a refused `pm pm claim`
  (`ids: "short"`); docs/hosts.md keeps the env-only identity as an open
  limit.
- `pm worker launch --help`: `--model` defaults to the task's routed model,
  not the project's worker_model.
- Headless Chrome cleans up after itself: `board_shots.Chrome` (used by the Chrome tests, `scripts/theme_audit.py` and the QA scripts) puts its profile in `/tmp/pm-chrome-<uid>/pm-chrome-<owner pid>-<random>` with an owner record, and `close()`, the owner's exit (normal, an exception, Ctrl-C) and SIGTERM/SIGHUP stop its whole process tree and remove the profile. `scripts/chrome_procs.py` (also run by `scripts/run_tests.py` and before each Chrome start) sweeps what killed owners left: only profiles whose owner is gone, and only processes naming that profile, never by process name. Chrome also runs with `--use-mock-keychain --password-store=basic`, so it works with a temp `HOME` and never asks the Keychain.
- Activity feed: knowledge base rows drawn before the Knowledge page was added to the board now become links too (`static/kb-events.js`; the cause of `test_kb_board`'s flaky feed-row test).
- Insights: sprint names that share a start ("History 1", "History 2") no longer cut to the same x-axis label (the shared word is dropped, or the end kept), and the labels stay inside the chart and apart at every width (`static/insights-charts.js`).
- Theme gallery: a card's credit and description are in the page's font, so a theme's bundled font arriving late no longer reflows the cards.
- Tests: `test_kb_board`'s keyboard test waits for the edit dialog's close event (its handler moved focus back after the test had moved on); squad and launch test cleanup accepts macOS's EPERM for a process group holding only an unreaped zombie (the cause of `test_squad_liveness`'s flaky resume-message test).
- `PM_ROADMAP` and `PM_INSIGHTS` only ever narrow: they make the product
  owner run or the Insights analyst of a process pm started for that run
  (or of your own terminal); the PM, a worker, the request assistant or a
  sub-agent that sets one only reads (`roadmap.caller`, `insights_store.caller`).
- Header: once a view link gives way, no narrower link after it shows, and
  the current page's link always shows, so the links never jump between
  views (`static/nav-room.js`).
- Text that does not fit ends at a whole word, with the whole text on hover
  and for screen readers: the sprint's name on a phone (which now wraps to
  a second line first), the sprint update line and Triage's task names
  (`static/word-fit.js`, shared with the theme gallery).
- On a phone, the command menu's "Show requests to the PM" opens Ask the PM
  with your requests, instead of doing nothing.
- README, README_AGENTS and CONTRIBUTING match the board after the design
  pass (shortcut groups, where the mode switch is, Settings > Board,
  Needs you).
- Squad messages reach a running lead once: several `pm` commands at once
  no longer all show the same message (one claims it, the others say it is
  being shown elsewhere), and a command whose output never got out (a
  closed pipe) leaves it unread instead of losing it; a claim that was
  never confirmed shows the message again, marked "(shown again: ...)".
  Wake and launch prompts claim their messages the same way
  (`pmtool/squad_claim.py`, docs/squad-messages.md 12.1).
- A wake whose resumed lead stops at its budget or turn cap before a turn
  says the cap and how to raise it; a wake that dies at Python start-up
  quotes Python's error line.
- `pm squad say` to a squad never launched says its first prompt will
  carry the message; `pm squad thread` ends with `Lead: not started`.
- Only the installed app touches your real home, not just its database:
  code from a worktree or copy is refused (exit 2) before it reads or
  writes anything in `~/.servicepm` or `~/.claude/pm` at any depth
  (`backups/`, a `PM_HOME` inside it, `serve.json`, `serve-running/`,
  `plugins/status.json`, ...) and before it stops or replaces the board
  server recorded there. The check sits in the resolver
  (`install_guard.resolve()`, used by `db.db_path()` and `paths.pm_home()`).
  A worktree's `pm serve` and `pm serve --ensure` no longer take over the
  user's board, and `pm plugin doctor` no longer writes there
  (`pmtool/install_guard.py`).
- `pm serve --ensure` from a checkout other than the one the running board
  was started from reuses that board and says so (`other_checkout` in
  `--json`, from `/api/info`'s new `code`), on any database.
- A database at a newer schema is refused before it is switched to WAL, so
  the refusal leaves the file byte for byte as it was.
- Goal requests: `pm request close N --status planned --sprint NAME` without `--task` links only the sprint's tasks tied to request N (filed by its assistant, or by the PM with the new `pm task add ... --request N`, both recorded as `source: "request:<N>"`), never other requests' tasks or tasks merely filed after it; with none tied it refuses and says how to name them. Plans already recorded keep their stored task list (`pmtool/request_goal.py`).
- Goal requests: closing as planned into a sprint with none of the goal's tasks (an empty sprint, one whose tasks predate the request, or a mistyped `--sprint`) is refused, and the goal stays in `goals_to_plan`, waiting on the PM; the error names tasks tied to the request that sit in another sprint.
- Goal requests: a goal withdrawn before the PM said anything now says "You withdrew it before the PM planned it, so nothing was planned." instead of the answer text, and the Activity feed reads "You withdrew the goal of request N" (one row, no "You undid the tasks" or "Request N closed").
- Requests: `pm request show` no longer fails now and then with "No such file or directory: requests/<p>/<id>.json.tmp" while the assistant writes its state: each writer writes a temp file of its own and renames it, and readers read only the final file (once more on a miss).
- Command menu: after typing, the top match is highlighted and Enter runs it; a recently used command that still matches no longer keeps the highlight (recents order only the list before you type; a poll still keeps the row you were on).
- Sprint and Project pickers: after Escape, a click on the same spot as the first one (the pointer not moved) reopens the list with the text selected, so typing replaces it (`static/combo-reselect.js`).
- Simple view: the purple left edge it keeps is the needs-you edge (a card owned by you, in Review or blocked on you), not an owner stripe; the Simple view setting, the `M` shortcut and docs/design/direction.md now say so.
- `pm serve --stop`, `--ensure` and the restart after a merge only signal or adopt a process whose command line really runs `pm serve` (a `pm` or `-m pmtool` followed by `serve`), not any command line containing "serve": a test runner whose arguments named `test_serve_ensure` was taken for the board server and sent SIGTERM. A newly started board server only counts once its `/api/info` names its own pid, so a server that lost the port to another process is no longer mistaken for the one that holds it.
- Test runner: `scripts/run_tests.py --retry-failed N` reruns a failed test class on its own up to N times; one that then passes no longer fails the run but is reported as FLAKY (a banner, `FLAKY=K` in the summary line, and an entry with a ready-to-run `pm triage add` line in `claude-pm-flaky.log` next to the times file; `--flaky` prints it, `--flaky-clear` empties it). `scripts/check.sh` retries once (`CHECK_RETRY=N`, `0` for none) and shows the flaky banner even when the tests pass.
- Tests that failed under parallel load are deterministic now: prefs.js's Node scenarios hold the server's answer until the first-paint values are read, test ports are picked at random below the kernel's ephemeral range, and the board server isolation test no longer records its own pid as the server's.
- Board header: Inbox, Triage and Requests get their own icons (a tray with
  an arrow in, a check and a cross beside two lines, a speech bubble with
  dots), drawn as one family in `static/header-icons.js`, so they can be told
  apart at every width; Requests gets a "Requests to the PM" tooltip.
- Board dialogs and inline confirms put the primary button last: Cancel comes
  before Create task in the New task dialog, "Write the task myself" before
  Send and Undo before Retry in the Ask box, and Cancel before the confirming
  button in the Triage forms, Saved views (Save, Delete), the bulk-edit
  confirm, comment editing and deleting a sprint update.
- One PM per project when several AI hosts work on it: every `pm` command a Claude Code, Codex or Antigravity session runs records a heartbeat (at most once a minute; nothing for you at a terminal or for pm's own agents), `pm host list` shows the connected sessions, and `pm pm claim|status|release|set` decide which session is the PM: the preferred host you pick per project (Settings > Project > Preferred PM), else the first connected host to claim, demoted when the preferred one claims. PM-only commands (`pm merge`, `pm sprint start|close`, `pm squad launch|resume|stop|integrate`, `pm request reply|ack|close`, `pm run start|finish`, `pm worker launch|stop`, `pm recover --apply`) refuse a session that isn't the PM, with who is and what to do; squad leads keep their share; `--force-pm` is for an agent the user allowed (logged). `pm status` and `pm orient` show who the PM is, and the skill claims the role first. Database migration v14 (two new tables). Design: `docs/hosts.md`.
- docs/hosts-checklist.md: a checklist to run after each release on a real Claude Code, Codex and Antigravity session, step by step with what to see and how to check it from outside, and a results table per host (the Claude Code column filled from the tests and this project's use as a baseline).
- `scripts/host_trial.sh` makes a throwaway trial project with its own pm home and prints the prompt to paste into each host; `scripts/host_trial_report.py` fills a host's column of the checklist from the trial's data.
- The Inbox shows only what matters, in three sections: "Waiting on you" (one item per task that needs you now, with why and since when; it goes away by itself when the task no longer needs you, and can only be snoozed, not read away), "Failures and QA bugs" (failed runs, QA bugs, plugin refusals, squads that need a resume and failed pushes, until they are resolved), and "Results" (one roll-up per sprint of merged tasks, such as "Sprint 9: 52 tasks merged, 3 with warnings", that opens in place to the tasks and becomes unread again with "2 new" when newer merges join it; closed sprints beyond the last two share one "Earlier sprints" row; QA reports and the PM's answers to your requests). Everything else (comments, work sent back, sprints started, renames, resolved problems, routine updates) is one "N other updates" line that opens to a sentence of counts and a link to the Activity feed. On this project's data that is 0 waiting, 4 failures and 10 results instead of 156 rows (118 of them "Merged").
- The Inbox button's count and the tab title's "(N)" are now only what waits on you, so zero (no count) is the normal state. "Mark all read" leaves what waits on you.
- `pm inbox` prints the same sections, roll-ups (`--tasks` lists their merged tasks) and summary line; `--json` and `GET /api/inbox` add `sections`, `summary`, `waiting`, a `section` per item and a roll-up's `members`. Roll-up keys are `sprint:<name>:merged`, `nosprint:merged` and `sprints:earlier:merged`; read and snooze state stored under the old keys keeps working.
- Insights: the analyst run. `pm insights write`, the board's `POST /api/insights/<project>/run` (Look again, Try again) and `pm sprint close` (when `insights.auto` is on, the default; Settings > Project > Insights at sprint end) start an AI analyst that reads the project's sprints, figures, findings, knowledge base, QA reports, your corrections and its previous insights, and writes three to five conclusions with `pm insights add`, each checked before it is stored. One run at a time; capped at 40 turns and $2 (`insights.max_turns`, `insights.budget_usd`); it can only read and write insights. A run that dies, hits a cap or stops without finishing ends as failed with a plain reason the page shows, and the previous insights stay (`pmtool/insights_run.py`, `pmtool/templates/insights_analyst_prompt.md`, docs/insights-store.md section 13).
- Insights check: `pm insights add` refuses an analyst's insight unless
  every figure and quotation in it rests on a receipt pm resolves itself
  (a finding, a `pm stats` value at its rounding, a knowledge base entry
  or attempt, a file and line at the run's commit, a task); computed
  figures and chart values are recomputed from `derive` expressions,
  trend words need a chart, and each refusal says what to fix. The rules,
  and what the check cannot catch, are in `docs/insights-check.md`.
- Insights: ask the analyst about an insight. "Ask about this" under an insight on the board (`POST /api/insights/<project>/<insight>/ask`) and `pm insights ask INSIGHT TEXT` start a short analyst session that answers about that insight, from the same evidence (it may read more of the project, read-only), and sends its answer with `pm insights answer`. pm checks the answer as it checks an insight: every figure and quote must sit in a cited receipt (the insight's, or new ones the answer brings), and a cited figure opens its receipt on the page. An answer refused twice is not shown; the thread says the analyst could not support it. A session that dies or hits its cap (12 turns and $0.50 by default: `insights.ask_max_turns`, `insights.ask_budget_usd`) ends in "The analyst stopped before it answered: {reason}" with Ask again. Up to 5 questions per insight, one at a time; only you ask; the PM reads the threads in `pm insights show`. "Mark it wrong, from my question" opens This is wrong with your question as the reason. Questions stay with the insight they were asked about; a later run's insight with the same key lists them as asked before, and the next run is given them. New table `insight_questions` (schema v19, additive; back up the database before upgrading) (`pmtool/insights_ask.py`, `pmtool/insights_ask_run.py`, `pmtool/static/insights-ask.js`, docs/insights-store.md section 14).
- Insights findings say what was done about them: a task filed from a
  finding (`pm task add --insight ID`, `insight` in `POST /api/tasks`) or a
  request asking the PM about it (`pm request add --insight ID`, `insight`
  in `POST /api/requests`) shows as the finding's `followup` (the task and
  its status, or the request, whether the PM replied and the start of the
  reply), and `pm insights` prints it under the finding
  (`pmtool/findings_followup.py`; no migration).
- Each finding also has `claim` and `detail` (the sentence's two halves),
  `evidence.trail` (its evidence in order: attempts, flakes and the fix,
  bugs open and fixed, worker runs, lead stops, now against usual) and
  `evidence.tasks` most relevant first; `notes` are `{question, text}`.
- The "Too little history to compare time and money" note names the
  sprints and the measure that could not be compared, and why ("fewer than
  5 sprints before each of them recorded a cost"), instead of saying
  "fewer than 5 earlier sprints" on a project with 18.
- Insights findings: `pm insights` and `GET /api/insights/findings` say what keeps going wrong (QA bugs by area, problems that came back after a fix, tests that flaked more than once, tasks sent back for rework and why), where the work gets stuck (tasks and requests waiting far longer than usual and on whom, squad leads that stopped early) and what it cost (sprints and squads whose time or money stands out against the project's own history), one plain sentence each with the tasks behind it and a suggested action (`pmtool/findings.py`, docs/insights.md). The Insights page does not show them yet.
- Board Insights page, rebuilt (docs/design/insights-2.md): the analyst's conclusions first, each with its headline, what it rests on, what was counted, "Why.", "What to change.", a small chart only where the claim is about change (inline SVG from the run's trend, every value in its text label) and its actions; every figure in the text is a link that opens the evidence and focuses the receipt behind it, by mouse or keyboard. Dismissed or wrong insights fold with your reason and Undo; actions taken show what they made. The head says who wrote them, when and from what; a band shows a run reading or a run that failed; before any run, a box says what the analyst does. Under them, the findings (docs/insights.md): claim and detail joined as the engine joins them, a trace, evidence folding after 3 per kind, one action (File a task, Ask the PM: both record the finding, so what became of it shows) and the window control. Controls that need the analyst or the reactions (`POST /api/insights/<project>/run`, `.../react`, `.../actions/<n>`) are off with the reason when this pm has no such route. Polls rebuild only what changed. Modules `static/insights.js`, `insights-run.js`, `insights-cards.js`, `insights-receipts.js`, `insights-react.js`, `insights-trend.js`, `insights-findings.js`, `insights-traces.js`; styles `css/540-insights.css`, `css/545-insights-2.css`.
- Removed with the old page: its panels (cycle time per sprint, tasks done per sprint, first-pass rate, runs by model, slowest tasks, the breakdown table), the KPI row, `insights-view.js`, `insights-charts.js`, `insights-geom.js`, `insights-over.js`, their tests, and `GET /api/insights` (`pm stats --by X --json` keeps the same numbers). The sprint strip's "Compare sprints in Insights" now reads "See what stands out in Insights". Ask the PM's box can be opened filled in from a finding (`openAsk({text, insight})`).
- Insights: react to the analyst's conclusions. `pm insights act` (and the board's `POST /api/insights/<project>/<insight>/actions/<n>`) takes an insight's action with what already exists: files the task, adds the convention page, proposes the roadmap goal or records the setting, and the insight shows "Filed as SLUG" with the task's status now; `pm task add --insight-run RUN --insight KEY` does the same for a task (the PM's way: "The PM filed SLUG from this"). `pm insights dismiss` (a reason) and `pm insights wrong` (saved to the knowledge base page `analyst-corrections`, which every analyst run reads) fold an insight; `pm insights undo` brings it back and leaves what was done from it. A later run that raises a dismissed or wrong key again is refused unless it says what changed (`changed`). `pm insights memory` shows what the next run is given. Only you dismiss, mark wrong and undo; the PM may only record what it did.
- Insights store: the AI analyst's runs, the conclusions each run writes
  (receipts, trend and actions as the page needs them) and your reactions
  (acted, dismissed, wrong, undo), schema v18. `pm insights runs`, `show`
  and `history` read them (and the API under `/api/insights/<project>/`);
  the analyst run (`PM_INSIGHTS=<run id>`) adds insights only into its own
  run with `pm insights add`, `say` and `done`, and outside `pm insights`
  it may only read. A conclusion seen in an earlier run shows "Also on
  {date}". The contract is `docs/insights-store.md`.
- `pm insights --all` (and `all=1` on `GET /api/insights/findings`) returns every finding with no cap of 5 per question, in the same order and shapes, for the AI analyst; the page keeps the cap. Capped responses now say how many findings the cap left out per question (`more: {"wrong": 3}`, `{}` when nothing was cut), and `pm insights` prints `3 more not shown: pm insights --all lists them.` under that question. The cap is applied after the reads, so the statement count is unchanged.
- The board has a knowledge base page (`/kb`, `G` then `K`, "Go to Knowledge base", a "Knowledge" header link where there is room): search and filter the project's entries, read an entry with its attempt timeline (change, why, predicted next to observed, status, who made it where with links to the task, the run's transcript and the commit), and add or edit entries, add attempts, record or correct outcomes, and remove (with Undo) or restore entries. The task sheet gets a Knowledge section to link and unlink entries. Added entries, attempts and outcomes show in the Activity feed as links to the entry; edits, links and removals are quiet. All of it is gone when the `kb` plugin is off for the project.
- New `/api/x/kb` write routes (add, edit, attempts, outcomes, remove, restore, link, unlink) and `GET /api/x/kb` (where the knowledge base is on); writes on the board are recorded with host `board`.
- Knowledge base briefs: `pm kb brief --task SLUG` gives the knowledge an agent should start with (whole entries chosen for the task, everything while the base is small, within a size limit, framed as reference data), and pm adds it to the prompts it builds: `pm worker launch`, squad leads, the QA task and the request assistant. Agents are told to record each attempt with a checkable prediction and its observed outcome; the PM records or confirms outcomes at review.
- `pm merge` and `pm run finish` remind (`kb_reminder`, never a refusal) when a task's attempts have no outcome yet; `pm status` and `pm orient` show a knowledge base line. Briefs and agent reads are logged as quiet `kb_brief` and `kb_read` events, which the Inbox no longer scans.
- Knowledge base for agents (`pm kb`, the built-in plugin `kb`, on by default and off per project with `pm plugin disable kb --this-project`): recurring problems with an append-only record of every attempt (change, rationale, predicted and observed outcome, provenance: author, host, task, run, model, commit), failed attempts included, plus plain wiki pages. `pm kb add`, `attempt`, `outcome`, `list`, `show`, `search`, `edit`, `remove`, `restore`, `link`, `unlink` and `export` (Markdown), all with `--json`; read-only routes `GET /api/x/kb/<project>[/<slug>]`. Agent text is masked; removing is the user's. Design and the paper behind it: `docs/kb/design.md`.
- Schema v12: the tables `kb_entries`, `kb_attempts`, `kb_outcomes`, `kb_links` and `kb_history` (additive; back up the database first). `pm doctor secrets` scans them.
- Knowledge base guide (`docs/kb/guide.md`): what it is for, the two kinds
  of entry, how to write a good problem entry, how briefs use it,
  self-reported and checked outcomes, masking, turning it off, and what it
  is not.
- `pm kb import FILE [--dry-run]` adds entries, attempts and outcomes from
  a JSON file. It is idempotent and never overwrites what is stored; the
  file's author, task, commit and date are kept as imported claims, and an
  imported outcome counts as checked only when the file says who checked
  it.
- A first set of entries drawn from this repository's history, ready to
  import: `docs/kb/seed/servicepm.json` (10 recurring problems with every
  attempt and outcome, and 4 convention pages).
- Knowledge base: every outcome says who saw it, **claimed** (by the
  change's author or whoever merged it, from its own tests) or
  **observed** (by QA, you, or a later task or run), derived from who
  wrote it and where, for existing outcomes too (no migration, nothing
  rewritten; `kb.outcome_basis`, docs/kb/design.md section 7). A claimed
  "worked" never reads as a plain one in `pm kb show`, `list`, `search`,
  briefs, exports, the Knowledge page, the findings engine (a claimed
  latest fix no longer ranks a problem lower) or the analyst's sources.
- `pm kb confirm ENTRY N --observed "..." [--status S] [--observed-by
  TASK[#RUN]]` records an observation and keeps the claim; it refuses
  another claim before writing. `--observed-by` also on `pm kb outcome`.
- `pm kb list --claimed` lists the claims nobody else has observed,
  oldest first, with task and merge; `pm status --json` counts them
  (`knowledge.claimed`); `pm run finish`/`pm merge`'s reminder says an
  outcome recorded now is a claim; QA's sprint task lists the delivered
  tasks' claims to confirm or refute.
- `--observer "QA: qa-sprint-20"` on a claim names who will observe it;
  a claim naming nobody is marked "no observer named" / "NO OBSERVER
  NAMED" in `pm kb show`, `--claimed` and QA's brief.
- `pm kb export --format import` writes the import format; `pm kb
  import` takes `outcomes` (a claim and its observations), `author`,
  `basis` and `expected_observer` on an outcome.
- Knowledge page: a claimed status is an outlined, dashed badge with
  "Claimed, not yet observed"; a Claimed filter; Confirm and Refute on a
  waiting claim (your click is an observation).
- Spike results no longer overwrite another spike's page. A merged spike's
  write-up went to "the spike page linked to the task", so a task the request
  assistant had linked to an older spike's page (related reading) replaced
  that page's title, summary and body. Each save now records its task in its
  knowledge base event, and a write-up goes to the page holding that task's
  write-up, else to the task's slug; a link never makes a page the target. An
  existing entry that isn't this task's page is never overwritten: `pm merge`
  and `pm task move ... done` warn (the merge stands) and `pm kb spike` fails,
  both with the `pm kb spike SLUG --entry SLUG-result` to run; the new
  `pm kb spike --replace` overwrites a page anyway and says what it held and
  how to get it back. A merge train now prints each spike's "saved page" line
  (`pmtool/kb_spike.py`).
- Squad leads start their workers in the foreground: the lead's system
  prompt, the default resume message, the cut-off resume message and the
  skill's Squad-lead mode say to start all parallel workers as separate
  Agent calls in one message, never `run_in_background`, because a headless
  `claude -p` session ends with its turn and nothing re-invokes it when a
  background agent finishes. The interactive PM keeps background workers.
- `pm squad ps`, `pm status --squads`, the `squad_exit` event and the Inbox
  report a lead that exited with status 0 while its squad still had tasks
  in progress as `stop_reason: "ended_early"`; `resume_reason` starts with
  it.
- The QA task a sprint close generates (and `pm qa plan`) lists a reopened duplicate as delivered work again; only a duplicate that is done is left out, the same rule as every other count.
- A request given a result with `pm request result` while no assistant was working on it (a `pm request add --no-assistant` request) reads "Result filed for request N: 2 tasks" in the Activity feed and the Inbox, not "Request N closed as planned": nobody closed it.
- Sprint, Project and Squad pickers and the task sheet's boxes: after Escape, clicking the focused box reopens it with its text selected, as the first click does, so typing replaces it.
- When the board server can't be reached, every error on the board reads as that one sentence ("Couldn't reach the board server. Your change wasn't saved; try again when it's back.") instead of "Couldn't update X: Couldn't reach the board server. ...", and a bulk change says it once rather than once per task. `errorText()` (from `/core.js`) words API errors for board features.
- `pm` works on Python 3.9 again (macOS's own `/usr/bin/python3`): an optional argument after an option, as in `pm comment add SLUG --author worker TEXT`, is no longer refused as "unrecognized arguments" (an argparse bug fixed only in Python 3.12). The README states the minimum, and a test keeps `pmtool/` parseable as 3.9.
- The bulk bar's Sprint… menu groups the sprints by milestone, as the three Sprint pickers do, with each milestone's name as a heading (not a menu item); it stays a flat list when no sprint is in a milestone.
- The board's search row stays on one line from 840 px (900 px on touch screens) even with a modified saved view, a long label picked and every chip pressed: below 1440 px "Update view" and "Save as new" move into the Views menu (which now has an "Update view" action), below 1280 px the count reads "0 of 5" and Clear filters "Clear", and the search box shrinks first.
- `pm`'s usage errors (unrecognized arguments, invalid choice, invalid int
  value, ambiguous option; plain and `--json`) no longer repeat a value that
  may be a secret: values the masker masks, values under a flag named like a
  secret (`--password`, `--api-token=`) and random-looking values are shown as
  `[masked]`; flag names, words and slugs stay (`pmtool/usage_mask.py`).
  Other `pm: error:` messages go through the masker too.
- `pm sprint delete NAME [--force]` and `DELETE /api/sprints/<project>/<sprint>`
  delete a planned sprint with no tasks and no updates; a sprint a goal
  request was planned into needs `--force` (`force=1`; the API says 409) and
  the plan then shows it as deleted. The sprint strip offers "Delete sprint"
  for the selected empty planned sprint, asking inline first
  (`pmtool/sprint_delete.py`, `static/sprint-delete.js`).
- Undo of a planned goal request that leaves the sprint made for it empty
  deletes that sprint and says so: "Deleted the empty sprint “NAME” made for
  the plan." (`sprint_deleted` in the undo).
- Inbox: the row of a planned goal request has an "Open sprint" button next to
  Mark read (in the row's Tab stop, 44 px on touch) that shows the sprint on
  the board; the item carries `sprint` while the sprint exists.
- `pm request result` refuses a `goal` while tasks the assistant filed for
  that request are still there, listed in the result or not. The assistant
  runs with `PM_REQUEST=<project>:<id>` and `pm task add` records
  `source: "request:<id>"` in the `task_add` event, which the check reads.
- /pm skill: a declined or undone goal's leftover empty sprint is deleted with `pm sprint delete NAME`; the CLI table now lists `pm sprint delete`, `pm request` (list, show, reply, ack, close, add) and `pm doctor secrets`, and names `pm inbox`, `pm prefs` and `pm view` as not for the PM. A test keeps every top-level `pm` command in the table or that line (leftovers-s15-b-1).
- Agent markers have one source of truth, `plugin_trust.AGENT_ENVS` (`PM_AGENT`, `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`): secret masking's `text_mask.agent_env()` reads it instead of its own list, and the plugin docs and docstrings that named only `CLAUDECODE` and `PM_AGENT` now name all four; a test checks the docs name each marker (leftovers-s15-b-2).
- `install.sh` refuses (exit 2, with a message) when `HOME` is unset, empty, `/` or not a directory, instead of linking into `/.agents`, `/.claude`, `/.gemini` and `/.local`; `--help` still works without `HOME` (leftovers-s15-b-3).
- Board, Simple view: closing the Requests panel (opened from the command menu while Simple view hides its button) puts focus on the header's Ask the PM button instead of the Simple view button; the Ask the PM buttons (floating and header) and the Requests button say "1 request needs you" / "1 needs you" for one request (leftovers-s15-b-4).
- Knowledge base: `pm worker launch` builds the knowledge brief (and logs `kb_brief`) only after its checks pass, so a launch refused for a missing runner or a plugin veto logs none; the QA task's knowledge section says it is a snapshot from the day its sprint closed and tells QA to run `pm kb brief --task SLUG --for qa` for the current state (`qa.kb_section` now uses its `sprint` argument for that) (leftovers-s15-b-kb).
- Two `pm squad launch`/`resume` or `pm worker launch` of the same squad or
  task at once now start one process: a "starting" claim is written before
  the spawn, and the other launch exits with a message naming the process
  holding it (`pmtool/launch_claim.py`). Before, six at once started up to
  four squad leads, and losing worker launches left orphan processes.
- Opening one new or old database from several processes at once no longer
  fails with "duplicate column name", "table ... already exists" or
  "database is locked": each migration step re-reads the schema version
  under the write lock, and the switch to WAL waits like a write does.
- `pm` builds the argparse parser only for the command it runs (stubs with
  name and help for the others), so every call spends about 35 to 70 ms
  less CPU; help, errors and plugin commands are unchanged
  (`pmtool/lazy_parser.py`).
- `pm kb spike --all` no longer warns that a spike with a linked page has
  none, and a path mentioned in passing in a spike's "Deliverable"
  section is no longer taken as its deliverable.
- Moving a spike to Done on the board (the move menu or a drag to the Done
  lane) now saves its knowledge base page, as `pm task move SLUG done`
  does; the answer carries `kb_spike`.
- Knowledge page: Markdown tables show as real tables (text cells only,
  scrolling sideways on a narrow screen), and `**bold**` can run over a
  line break.
- `pm task lint`'s summary line names what the flagged tasks need: a done
  definition or blanks, a spike's `Deliverable:` line, or both.
- Squads page summary: "1 needs you" (was "1 need you").
- `pm stats` and the sprint retro read every task's runs in one query
  instead of two per task, and `/api/squads?sprint=` looks its sprint up
  once instead of three times.
- Knowledge base briefs that must select give convention pages a share
  of the room first (the safety page before the others, then those that
  fit the reader's role), and name the ones left out with their titles.
- `pm pm claim` before the project exists answers `won: null`, `how: "no-project"` with exit 0 instead of exit 2 "unknown project"; the skill's orient step lost its special case.
- Masking: an `sk-` inside a hyphenated lower-case slug of ordinary words (`task-sk-something-long-name`) is no longer masked as an API key; keys with digits, capitals, `_` or long runs still are.
- `pm task lint` adds a "no size (suggested M from ...; a suggestion only ...)" line for each task without a size (`suggested_size` in `--json`); it changes nothing and never fails the lint.
- Prefs: pm's internal launch claims (`launch.*`) no longer show in `GET /api/prefs` (or the board's Settings) while a launch runs, and `PUT /api/prefs` refuses them; `pm prefs list --all` (new; `pm prefs get --all` too) still shows them to the user.
- Command menu: its search box says `aria-expanded="false"` once the menu is closed (it kept "true").
- Board: the selection bar has Model… ("Use the rules" or a model that is on) and Size… (Not set, S, M, L) menus, built as its other menus (`static/bulk-route-menu.js`).
- Settings > Models: the form has a "Name in each host" group (Claude Code, Codex, Antigravity) for every provider, stored in `options.host_alias` and checked like other identifiers; the list's "Sub-agent in" row shows which hosts run each model. CLI: `pm model add|update NAME --host-alias codex=gpt-5-codex` (`HOST=` removes one); `pm model show` prints `sub-agent in:`.
- Hosts: a Codex or Antigravity PM's sub-agents run `pm` with `PM_PARENT_SESSION=<host>:<id>` (the skill's brief says so): pm counts one as a sub-agent of that session once it is recorded in the project, so its commands keep the PM's role fresh and it is listed under the PM (`pm host list`, Settings > Project > Connected: "with 3 sub-agents"). It may run what a `pm worker` run may (no PM-only command, not even with `--force-pm`) and never claims; a wrong value is ignored with a warning. Trust argument in `docs/hosts.md`, "Sub-agents".
- Tests: `scripts/run_tests.py` gives a unit of several modules 120 s per
  module (at least 900 s), so `--serial` (all 180 modules in one process,
  6 hours at most) no longer times out on a loaded machine.
- State files: the squad and worker state, the runner's exit file and the
  board server's `serve.json` are written like the request state, through
  a temp file of each write's own (`pmtool/state_file.py`), so two writers
  no longer rename each other's temp file away; readers read only the
  final file and try once more. Starting a request's assistant run now
  holds the request's state lock, so a run started at the same time by
  another process isn't lost.
- Plugins: a hook that times out can no longer use the database: its
  `hctx.conn` raises `HookCancelled` and a connection it opened is refused
  every statement. The store's path is fixed when the hook is called, so
  a late hook never opens another store.
- Fewer git processes: each `pm` command asks git once for what can't
  change while it runs (the work tree's top level and git dir, the base
  branch, git's version) and reads `pm.project` from git only when the
  repository's config has a `[pm]` section. `pm status` runs 1 git
  process instead of 3, `pm merge` 16 instead of 22.
- Faster `pm` start-up: a command imports only the CLI modules it needs
  (the others' names and help come from `pmtool/cli_index.json`, used only
  while each module is unchanged), and never the board server unless it
  serves. `pm next` and `pm --help` take about 0.15 CPU-seconds instead
  of 0.29, `pm status` 0.20 instead of 0.28. A new `*_cli.py` needs no
  index edit; `python3 -m pmtool.cli_index --write` brings it up to date.
- Squads: two `pm squad launch` or `resume` at once could both start a
  lead when one finished launching between the other's running check and
  its claim. The claim now compares with the squad as the running check
  saw it.
- Triage page: a render while its list is loading no longer starts
  another load (with slow replies none landed), and after a project
  switch the other project's items are gone at once ("Loading triage…"
  until the new ones arrive) (`static/triage.js`).
- Insights: dismissing an insight takes an optional reason, as the design
  said (`pm insights dismiss INSIGHT [REASON]`, the board's "Why dismiss
  it? (optional)"; marking one wrong still needs what is wrong). The
  check behind `pm insights add` reads files from the repository `pm
  --repo` names (`insights_store.verify`).
- The project is licensed under the Apache License 2.0: `LICENSE` and `NOTICE` at the repository root, and a License section in the README.
- `pm squad ps`, `pm status --squads` and the board no longer count a live squad lead as dead when `ps` fails or times out on a busy machine: the liveness is `unknown`, the last known state is kept and checked again next time. Only an exit record, a missing pid or a pid running something else means the lead ended. `pm squad launch`/`resume`/`stop` refuse with "couldn't check" instead of acting on a guess.
- Squad leads run under the same wrapper as `pm worker` runs, so each run's exit status, signal and end time are recorded; `pm squad ps` shows them (`exit_code`, `exit_signal`, `ended`, `exit`, `liveness`), and `pm squad stop` signals the lead's process group.
- `pm squad launch` and `pm squad resume` take `--no-budget` (and `--budget 0` means the same, with a message) to clear a cost cap; it is stored, so later resumes stay uncapped. `pm squad ps` shows `budget: none` or the cap.
- Squad leads are told, in every launch and resume, never to end their turn while a worker is running. A squad whose lead stopped with tasks in progress now says their workers were probably cut off, and its `resume_cmd` carries a message telling the lead to check those worktrees for uncommitted work and restart the workers there.
- Logo files from the tokens: `scripts/logo.py` holds the mark's and the
  wordmark's shapes once and generates `favicon.svg`, `logo.svg`,
  `logo-light.svg` and `logo-dark.svg` from the `--accent`, `--accent-fg`
  and `--fg` tokens in `app.css` (`--write`); `--check`, a new
  `scripts/check.sh` step, fails with the differing colours or shapes when
  a committed file is not its output.
- Board header: the logo draws itself when the pointer moves onto it or the
  keyboard focuses it: the S is drawn from the top lane to the bottom one,
  then the dot drops in, once, in 0.6 s, ending in the still mark. Nothing
  moves under reduced motion or on touch; the logo files stay still
  (`static/css/895-logo-draw.css`).
- Secrets in what agents write to the task store are masked before they are stored: task titles, details and notes, comments, sprint updates and goals, triage items, run notes and verdicts, squad and project goals, and the request assistant's questions, answers and results. Private keys (also key material with no BEGIN line), provider API keys, JWTs, authorization headers and the models' stored keys become `[masked]`; env-var lines such as `PM_DB=/tmp/x`, git SHAs, UUIDs and hashes are kept. Every event's data is masked too.
- What you type on the board is stored as you typed it, but a warning shows under the text box when it looks like it contains a secret (`POST /api/secret-check`).
- `pm doctor secrets [--fix]` finds secrets already stored in the DB (where, and what kind, never the value) and, with `--fix`, masks them after backing the DB up.
- The transcript masker also recognises key material with no BEGIN line (the output of `tail -5 key.pem`).
- Board writes need the page token: every write to `pm serve`'s API (any method but GET under `/api/`, plugin routes included) must carry the `X-PM-Token` header the server hands out only inside the board page, new each time it starts; without it the write is refused (403, "use the board, or the pm CLI"). The page sends it, and after a server restart an open page's refused write fetches the new token and retries, so typed text isn't lost. This keeps agents from writing through the board's API by accident, where their text would be stored as the user's instead of masked; it doesn't stop a local program that reads the page on purpose (README, Security).
- The PM skill, worker briefs, squad leads' rules and the request assistant's prompt now say: write to the task store only through `pm`; never call the board's HTTP API.
- Settings > Models: the Remove confirm row reads Keep, then Remove (the confirming button last), and says the saved key is deleted too only when the model has one.
- Secret masking closes the gaps QA found in Sprint 11: AWS secret access
  keys, URL passwords and `?token=` values, `password=` assignments with a
  random-looking value, Stripe, GitLab, Slack app, Google OAuth, npm, PyPI,
  SendGrid, Twilio, DigitalOcean and Hugging Face keys, and two private-key
  body lines alone are masked in task text and transcripts, also when a key
  is split by zero-width or other invisible characters (`pmtool/mask_rules.py`).
  Identifiers (slugs, labels, branch names, sprint, squad, view and model
  names, squad scopes, saved-view filters, model fields, pref keys) that
  hold a secret are refused; pref values are masked; commit subjects in the
  git links and `pm review` are masked when read. Every DB column is
  classified (`pmtool/secret_columns.py`, tested) and `pm doctor secrets`
  scans the new ones.
- Secret masking closes the gaps QA found in Sprint 12: more password
  forms (`DB_PASS=`, `--password=` and `--password value`, `:=`, `=>`,
  backticks, aligned values, `<password>` and `value="..."` in XML,
  `passphrase=`, `signing_key=`, `encryption_key=`, `master_key=`,
  `private-key=`), URL passwords holding an unencoded `/` or `@`, Stripe
  `whsec_` webhook secrets and GitLab `gldt-`/`glrt-` (and other `gl*-`)
  tokens, and keys split by any Unicode default-ignorable character
  (variation selectors, the combining grapheme joiner, Hangul fillers) or
  a combining mark. Dates, times, short SHAs, and SHAs and UUIDs after a
  name such as `token_expires_at`, `secret_id` or `token-refresh` are no
  longer masked. `pm project rename` refuses a name holding a secret, and
  squad lead and request session ids must look like session ids.
- Secret masking reads past control characters (C0 controls, DEL and C1
  controls other than tab, line feed, vertical tab, form feed and carriage
  return) inside a key, as it already did for invisible format characters.
- `whsec_` webhook secrets in base64 (Svix format, used by Clerk, Resend
  and others: `+`, `/` and `=` padding) are masked whole.
- URL passwords are masked when they hold an unencoded `#`, `?`, `[` or
  `]`, when the user name is empty (`redis://:password@host`) or an e-mail
  address, and when the host is an IPv6 address (`@[2001:db8::10]:5432`).
- Password assignments inside escaped JSON (a JSON string inside JSON or a
  log line: `{\"password\":\"...\"}`, AWS `SecretString`, two levels of
  escaping) are masked, and a quoted value is read to its closing quote,
  escapes honoured.
- A quoted password holding `&`, `;`, `,`, `|`, brackets or a blank is
  masked whole, and string-literal forms are read as values: triple
  quotes, Python `r""`/`b''`/`f""` prefixes, bash `$'...'`, C# `@"..."`
  and `("...")`. Quoted prose (`password: "see the vault"`) is kept.
- More password names and flags are recognised: a number or camelCase
  word after the secret word (`PASSWORD2=`, `passwordValue=`,
  `apiKeyProd=`, `secretString=`), `api.key=` (Spring properties),
  single-dash flags (`keytool -storepass`, `-keypass`), `curl -u
  user:password`, `.netrc` lines (`login deploy password ...`) and
  `password<TAB>value`.
- Identifiers (slugs, labels, project names on `pm project rename`, squad
  lead session ids...) holding an AWS key id joined to other characters
  (`team_akia...`, `xakia...`, `akia...2`) are refused, in either case.
- More password forms are masked: a subscript (`os.environ["DB_PASSWORD"]
  = "..."`, `$config['password'] = '...'`), a call's arguments
  (`define('DB_PASSWORD', '...')`, `setdefault("API_KEY", "...")`) and a
  blank before a quoted value (`#define API_KEY "..."`, `ENV PASSWORD
  "..."`, SQL `WITH PASSWORD '...'`). Fewer ordinary values are masked by
  mistake: an invisible character inside a date or a dotted name no
  longer makes it look random, and code or a path after an `api-key` name
  is kept.
- Secret masking reads the value after a secret's name with one shared reader, for every form (`password=`, `--token v`, `<password>`, `curl -u`, `.netrc`, `-p`): an unquoted value runs to the next blank or line end, so a `.env`, YAML or `--password=` value holding `& , ; | ( ) < > { } [ ]` is masked whole, and a value of any length is masked whole (no 256-character cap).
- Also masked now: a URL password holding `@` followed by a symbol (`app:ab@!x@db.example.com`) or followed by prose punctuation after a port (`...@db:5432.`), quotes written `"`, `\x22`, `&quot;` or `&#34;`, `curl -uUSER:PASS`, `mysql -pPASS`, `sshpass -pPASS`, `docker login -p PASS`, a `whsec_` secret starting with `/`, and provider keys joined to a word by `_` (`rotate_AKIA...`, `OLD_ghp_...`, `npm_..._old`).
- Kept now: ordinary words run together after a name that describes a secret (`passwordPolicy: MinLength12Chars`, `tokenLifetime: OneHour3600s`), which were masked for good since Sprint 13.
- Usage errors mask a value whole by its position in what was typed, also when it holds `,`, `(`, a quote or a blank.
- Secret masking has a written contract, `docs/masking-contract.md`: what it promises to mask, the documented limits with their measured rates, what it promises not to mask, what is out of scope, and how a kept secret is judged (inside a promise a bug at its priority, outside a proposal labelled `masking-contract`). `tests/test_masking_contract.py` checks it with fresh seeds on every run (`PM_MASK_CONTRACT_SEED` replays one); QA's sprint brief and the pm skill carry the rule; `scripts/mask/` holds the over-masking measurements. No change to what is masked.
- Masking judges every run of key characters wherever it stands
  (`mask_rules.standing`): a provider key with a prefix no rule lists, a
  value after a header, name or separator no rule lists, a URL's password
  or path segment, a key on a line of its own is masked when it looks
  generated (letters outside words, two of lower case, upper case and
  digits). Hex strings, UUIDs, base64 data, base64 of text and ids with a
  known prefix are left to their context; the one list is of what is kept.
  Also: separators as a class (`?=`, `+=`, `||=`, `??=`, `<-`, `::`, `≔`),
  private-key body lines with any line prefix (`cat -n`, `# `, `> `), a
  secret continued on the next line, a quoted value over a line break,
  `''x...` and regex-looking generated values; a failed run's detail keeps
  pm's exit line and what comes before a key block.
- `pm merge` locks per target branch instead of per project (`merge-<project>-<branch>.lock` next to the DB): a squad lead's `pm merge X --into squad/NAME` no longer blocks merges into the base or into other squads. `pm squad integrate NAME` now takes both the squad's and the base's locks (in a fixed order); `--prepare` takes only its task branches' locks, and a merge also locks the task branch it merges.
- `pm merge` and `pm squad integrate` take `--wait [SECONDS]` (default 600): wait for another merge into the same branch, printing who holds the lock and since when, instead of failing at once.
- git commands that hit another git process's lock file (`index.lock`, `packed-refs.lock`, a ref lock) are retried for a few seconds, so concurrent merges into different branches don't fail on them.
- `pm project rename` moves every `merge-<old>*.lock` file of the project.
- `pm merge SLUG`, `pm merge SLUG --into squad/NAME` and `pm squad integrate NAME` build and test the merge in a temporary worktree and only then fast-forward the base (or squad branch), so it never points at an untested or rejected merge that a worker could pick up with `git merge <base>`. Output, guards, lock, notes, events, push and board restart are unchanged; a single merge costs a fraction of a second more. `pm prefs set merge.test_in_checkout true` restores testing in the real checkout for projects whose tests need its untracked files (`pmtool/gitops.py`).
- Flaky tests in merge output: a `test_cmd` can report a test that passed
  only on a retry as a `FLAKY: <test id> :: <error>` line
  (`scripts/run_tests.py --retry-failed` now prints one per test inside its
  banner). After a passing run, `pm merge` (single, batch, `--into`) and
  `pm squad integrate` return them as `flaky: [{test, error}]` with a
  `warning: flaky test` line each, and file each in triage (labels `flaky`,
  `test`), bumping a "Seen N times" line instead of filing it twice;
  `--no-triage` skips the filing. `pm test` shows them too
  (`pmtool/flaky.py`).
- Needs you asks you a question for every item, answered in place like a request's questions: who asks ("The PM asks: Merge this?"), the choices with a line each on what they do (the recommended one first, your own words where it helps), what will happen before you send, and Undo until the asker has read it. Reviews ask "Merge this?", blocked tasks ask their note, tasks handed to you ask "This is yours: what next?", and a squad's request asks for its decision; squad leads' questions and the assistant's questions on your requests are in the same list (and in the header's count); choices that throw work away ask you to confirm.
- `pm task ask SLUG --data '{"questions": [...]}'` (the PM, or a lead about its squad's task) puts a question with choices to you and moves the task to you; `pm task answer SLUG [--choice N] [--text ...] [--confirm] [--undo]` shows or answers it from a terminal; `pm task answers` is how the PM reads your answers, which lead `pm status`, `pm next` and `pm request wait` until it has. A lead gets your answer in its squad's thread.
- Board: a request (or an approved roadmap goal) no longer says "No PM session is running" while the PM runs. The PM role kept the process id it was claimed with, so a resumed session (same id, new process) read as ended; the role's process is now the one of its latest command. The wait lines also tell a waiting PM ("A PM session is running and waiting for requests: it picks this up within a minute") from one between waits ("... (it last ran a pm command 2 min ago) and reads this at its next check"), and say "nobody" only when no PM session ran a command for 60 minutes and no wait of its runs. A `pm request wait` killed with `kill -9` stops counting at once.
- Pinned peek, for people who can't hold a key down: `I` on a focused card or a needs-you row (or **Peek** in the card's menu, for the mouse) shows the card peek without holding `Space`. It stays while the arrow keys move between cards, says each new card again to screen readers (once the arrows stop), and closes on `I` again, `Esc`, a click or focus leaving the cards. While it is pinned the board's auto-reload waits and shows its Reload note instead. Listed in the shortcuts dialog; not on touch screens or phones (`static/peek-pin.js`).
- The peek's latest run time now keeps moving while a run is open, with the cards' run chips (same coarse style: `<1m`, `12m`).
- The peek's Chrome checks (tap, hold, arrows, Esc, Enter, polls, hover, list layout, needs-you rows, reduced motion, phones) and new ones for the pin and the ticking time run in the test suite with `PM_BROWSER_TESTS=1` (`tests/test_board_peek.py`).
- Plugins on the board: a mounted plugin's API routes are served under `/api/x/<plugin>/...` (writes: Origin check and loopback clients only; a route that raises answers a 500 JSON error and nothing else breaks), and its declared board modules and stylesheets under `/x/<plugin>/...` (needs the `server._static` hook in `docs/plugins/core-wiring.md`). `plugins.js` loads them after the core modules and gives each module a small API (`board.api`, `onEvents`, `command`, `shortcut`, `detailSection`, `cardChip`, `settingsSection`; `docs/plugins/design.md` 7.4a); a module that fails shows a banner and the board keeps working. `pmtool/plugins/board.py`, `pmtool/routes/plugins.py`, `static/plugins*.js`, `static/css/250-plugins.css`.
- `GET /api/plugins` lists the installed plugins (name, version, origin, enabled, status, error); Settings > Plugins shows them with an Enabled switch (`PUT /api/plugins/<name>`, loopback only) for plugins already installed and trusted. Adding plugins stays `pm plugin add`.
- The burn-up graph and the git links are built-in plugins now (`pmtool/plugins/builtin/burnup/`, `pmtool/plugins/builtin/gitlinks/`), on by default and trusted as part of pm: the board looks and works as before, and `pm plugin disable burnup|gitlinks` (or Settings > Plugins) turns either off without touching the rest of the board. `pm stats --burnup` is unchanged.
- API paths: `GET /api/burnup?project=&sprint=` is now `GET /api/x/burnup?project=&sprint=`, and `GET /api/code/<project>[/<slug>]` is now `GET /api/x/gitlinks/<project>[/<slug>]` (same answers; the board was their only client).
- The board serves plugin files under `/x/<plugin>/...` (the `server._static` hook of `docs/plugins/core-wiring.md`, patch 1), and the plugin board API gains `board.sprintStrip`, `board.onRender`, `board.refresh` and the `className`/`label`/`row` fields of a card chip (`docs/plugins/design.md` 7.4a).
- A `pm` command still builds no plugin kernel when the only enabled plugins are board-only built-ins (`boot.wanted()` counts built-ins with commands, hooks or runners).
- Plugins are wired into pm: enabled plugins add `pm` commands, see committed events (after a command's output, or after a board API response), and can refuse `pm merge` (a batch drops the task with reason `plugin_veto`), `pm squad integrate`, `pm run start` and `pm worker launch`. `--force` does not skip a refusal.
- `pm --no-plugins` (or `PM_NO_PLUGINS=1`) runs a command with every plugin unmounted and says so on stderr.
- `pm plugin add` and `pm plugin enable` no longer take `--yes`: they refuse whenever `CLAUDECODE` is set or stdin is not a terminal; `PM_PLUGIN_TRUST=1` skips only the terminal check (tests, your own scripts).
- The prefs `plugins.enabled` and `plugins.disabled` are reserved: `pm prefs set|unset` and `PUT /api/prefs` refuse them (403 on the API).
- The Activity feed describes `plugin_veto` (a plugin refused a merge or a run) and `plugin_error` (a plugin hook failed; pm carried on) events.
- With no plugin enabled pm builds no plugin kernel and imports no plugin code.
- An example plugin, `examples/plugins/hello/` (a `pm hello` command, a hook on new tasks, an API route, a board card chip and command-menu entry), and a plugin authoring guide, `docs/plugins/authoring.md`: installing, the manifest, the Python and board APIs, testing, trust, safe mode and how failures show up.
- Plugin trust can't be granted by an agent pm started or on the real database without a terminal: squad leads, `pm worker` runs and the request assistant now run with `PM_AGENT=1` (inherited by their children), and `pm plugin add|enable` and `pm hooks add` refuse when it is set, as they do for `CLAUDECODE`. They also need stdin and stdout to be terminals; `PM_PLUGIN_TRUST=1` skips that only when `PM_DB` points at a database other than `~/.claude/pm/pm.db` (tests, temp databases) (`pmtool/plugin_trust.py`).
- Trust-gated plugin settings: a manifest setting marked `"trusted": true` (with an optional `"set_with"` command) is stored as `plugins.<name>.<key>`, which `pm prefs set|unset` and `PUT /api/prefs` refuse with a message naming the command to use. The hooks-bridge's `files` is one, so only `pm hooks add|remove` change it; a value under the old `plugin.hooks-bridge.files` key is ignored until `pm plugin enable hooks-bridge` moves it (and prints it).
- The PM reads board requests within minutes, also while it waits on long
  workers: `pm request wait [--timeout SECONDS] [--interval SECONDS]
  [--parent-pid PID]` blocks until something waits on the PM (exit 0 with
  `needs_pm`, at once if something already waits), the timeout passes (1;
  default 30 minutes, never more than an hour) or the session that started
  it is gone (3); `--timeout 0` checks once. It reads only and checks with
  `PRAGMA data_version` between full checks. The /pm skill leaves it
  running in the background whenever it waits on workers, so its exit wakes
  the session, and acks each request at once (`pmtool/request_wait.py`).
- `pm status`, `pm next`, `pm review`, `pm merge` and `pm run finish` lead
  with what waits on the PM: a first line "Waiting on the PM, handle first:
  ..." and a top-level `needs_pm` field in `--json` (absent when nothing
  waits), for the user and the PM session only (`pmtool/needs_pm.py`).
- The request texts on the board say when the PM reads a request: "within
  a few minutes while a PM session is running" instead of "on its next
  check". Nothing reads a request while no PM session runs.
- `pm` starts faster: about a third less CPU per reading command (`pm status` 195 to 130 ms, `pm next` 185 to 111 ms, `pm task show`, `pm task list`, `pm request wait --timeout 0` alike) and `pm --version` from 158 to 26 ms (the interpreter's own start), which the test suite and agents pay thousands of times. The secret masker's regexes compile the first time they are used (`pmtool/lazy_re.py`), not on every import; modules a command doesn't use (the masker for reads, the model registry's HTTP stack, thread pools, `shutil`/`tempfile`) are imported where they are needed; argparse's colours (Python 3.14+) stay off when no terminal could show them; `bin/pm --version` answers before loading the CLI; and the read-only built-in commands read no plugin state unless they log an event, in which case the plugins are mounted after the command and their event hooks run as before. `tests/test_startup_imports.py` pins what each cheap command may import. Outputs are unchanged.
- `pm project rename OLD NEW [--dry-run] [--force] [--db-only]` changes a project's id everywhere: every DB table in one checked transaction (task ids become `NEW--slug`), the project's folders under the pm home, its git worktrees (`git worktree move`), and the repo's new `pm.project` git config, which `pm` now reads before the folder name to find the project. It backs up the DB first, refuses while leads, workers, runs, request assistants or a merge are active (unless `--force`), journals each file step, and logs a `project_rename` event; an open board follows the rename (`renamed` in `GET /api/projects`, `renamed_to` in `GET /api/events`; `static/project-rename.js`).
- Secret masking: a generated password after a secret's name is no longer
  kept because part of it looks like something else. Each exception now
  has to read as what it excuses: the next setting of a list
  (`;name=value` with plain values around it), code (names that are
  code's, a call that closes and ends the value), a regex (rising class
  ranges, every piece between its parts judged), a closing quote, a
  dotted name, a path, a template, a URL or an example word; a `%XX` or
  `\xXX` escape no longer shortens a value below 12 characters, and a URL
  password ending at a host and port is judged like any value after a
  name (`pmtool/mask_rules.py`). On seeds it was never tuned on, QA's
  generator keeps 0 of 14,128 values (round 8: 12 of 14,103); of full-ASCII
  values 0.016% are kept, most of them a quoted value under 12 characters
  inside its quotes (`docs/storage.md`, "What masking can't catch").
- Squads page: a plugin's board panel (added by `board.onRender`) no longer
  shows above the Squads list after the board's refetch, pushing the page
  head down. /squads now hides every child of the page but the Squads list,
  as the other pages do, instead of a list of the board's parts
  (`static/css/530-squads-header.css`); a test checks every page's rule has
  that shape and, in Chrome, that only the page's own section shows after
  the slow poll on each page.
- Plugins: a `board.onRender` hook added after the board rendered (as from a
  plugin's `mount()`) now runs once at once for the board already drawn, so a
  plugin's panel or header button no longer waits up to 35 s for the next
  render on a quiet project (`static/plugins.js`).
- The board reloads itself again when it's idle and `pm serve` restarts
  with a new build: `stale.js` now counts as unsaved typing only text the
  user typed into a field (trusted input events) that differs from what
  the field held before, never text a script put there (the Sprint
  combobox's label, the search restored from the URL, a form filled from
  the server). A field stops counting once emptied or once the page fires
  `pm-draft-saved` on it (the detail sheet's notes, Settings fields);
  comboboxes and `data-draft="none"` fields (the search) never count.
- The "A new version of the board is ready" note's Reload button works
  with the detail sheet or any other modal dialog open: the note is a
  manual popover moved into the top-most open modal dialog (and back when
  it closes), so it's clickable and reachable with Tab, never takes the
  focus, and a click reloads without closing the sheet first. When a field
  holds typed text a reload would lose, it says "Reloading now loses the
  text you typed." (comment and Ask drafts, kept in sessionStorage, are
  marked `data-draft="kept"` and don't count).
- `pm inbox --limit` must be at least 1 (0 or a negative number exits 2
  with "pm: error: --limit must be at least 1", like `GET /api/inbox`'s
  clamp; `-1` used to drop the last item). The text output agrees with its
  header line: "Nothing is waiting on you." only when nothing waits; with
  `--unread` when what waits is read it says "N items wait on you, already
  read: run pm inbox without --unread to see them."; with `--unread` a
  section's count is its unread count ("Waiting on you (1 unread):"); and
  a cut page ends with "More items than shown: raise --limit (now N)."
- The Inbox words a sprint change as the Activity feed does: "Sprint 1 →
  Sprint 2", not "sprint Sprint 1 → Sprint 2", in item summaries and their
  event lists (`inbox_feed.change_list()` now has feed.js's sprint case).
- The header's Inbox word now goes below 1440 px with a mouse, where the
  Triage and Requests words go, so the three agree at 1280-1439 px (all
  icons) as they do from 1440 px (all words) and on touch screens
  (`css/310-inbox.css`; docs/design/direction.md, Header).
- The header's Insights link now also shows from 641 to 1023 px, where the
  pickers are folded into Filters and the row has room for it (not at
  768-799 px on a touch screen); from 1024 to 1599 px (1699 on touch) it
  still shows only on /insights itself (`css/540-insights.css`).
- Sprint names said once: the Ask the PM result's filed task, the bulk-edit
  command and undo sentences, the command menu's sprint filter, the triage
  snooze choice and `pm qa`'s lines no longer say "Sprint Sprint 3" for a
  sprint already named "Sprint 3" (`static/sprint-label.js`,
  `pmtool/sprint_label.py`).
- A long label on a card ends in "…" inside its pill instead of being cut
  mid-letter; the full name is still the chip's text and its tooltip
  (`css/150-labels.css`).
- Phones: the ServicePM mark and name head the Filters disclosure, a row
  that links home, so the product is named one tap away; the header row
  itself is unchanged (`css/290-servicepm-logo.css`).
- Touch screens: the header's home (logo) link is a 44 px target like the
  other header controls, without widening the one-row header
  (`css/290-servicepm-logo.css`).
- Phones and touch screens: a card's Move button and drag grip, and the
  bulk-edit check box, are 44 px targets (Move was 40 px, the grip 24 x 40,
  the check box 24 px on a phone-width window without touch).
- The sprint strip of a closed sprint counts the tasks it carried over
  ("4 done, 14 carried over" of 18, not "4/4 done"), as the burn-up does
  (`static/sprint.js`).
- The Activity feed's change list says "Sprint 3 → Sprint 4" instead of
  "sprint Sprint 3 → Sprint 4" (`static/feed.js`).
- `pm task relate B duplicate A` when A is already a duplicate of B now
  says "A is already a duplicate of B, so B can't be a duplicate of A
  (that would be a cycle)" instead of suggesting B be a duplicate of itself.
- Marking a parent with open sub-tasks a duplicate is refused, naming the
  open sub-tasks, unless forced (`pm task relate --force`, or "Mark anyway"
  on the board's 409); forced, those sub-tasks become top-level tasks with
  a `parent_set` event (reason `parent marked duplicate`) instead of
  staying under a done duplicate. Done sub-tasks stay as history.
- `pm serve` no longer prints two chained tracebacks when a browser drops
  a request mid-reply (a navigation while a poll is in flight):
  `BrokenPipeError`/`ConnectionResetError` are a normal disconnect, logged
  at debug level only, with no 500 attempted. Other errors still print.
- The detail sheet no longer asks for a transcript for a task without runs
  (it got a 404, which Chrome logged as a console error each time); it asks
  once the Runs table shows (`static/transcript-board.js`).
- One Activity row per board quick edit: the edit's own `update`/`status`
  event now says `via: "board_edit"` (`db.update_task(log_extra=)`), and
  the feed shows only the "You edited ... on the board" row
  (`static/feed-rows.js`), as the Inbox already did. `pm log` and the task
  sheet still list both events.
- Phones: on a squad page the folded sprint strip shows the sprint name
  again ("Board polish", not "B.."); "in this squad" is read out but not
  shown there, and the opened strip still shows it
  (`css/480-qa-fixes-s9-b.css`).
- QA at sprint end, a per-project option: `pm project set --qa/--no-qa [--qa-squad NAME] [--qa-scope GLOB ...]` (stored in project prefs; creates or adopts the QA squad), shown by `pm project show` and `pm orient`; `pm sprint close` then adds an idempotent `qa-<sprint>` task for the QA squad in the next sprint with a generated brief and prints `qa: {task, squad, sprint, launch_cmd}`; `pm qa checklist|status|report|plan`; a generic checklist template and this repo's `docs/qa/checklist.md`; `pm gc --squads` keeps the QA squad's integration worktree.
- Every command quotes what others wrote for an agent reader, not only the
  status lines: `pm task list|show|add|move|update`, `pm comment list`,
  `pm sprint list|show|add|close|set|delete|updates`, `pm milestone ...`,
  `pm squad list|show|add|update`, `pm status --squads`,
  `pm triage list|show|add|accept|decline`, `pm kb list|search|add`,
  `pm insights show|runs|history|act --dry-run|say|fail`, `pm inbox`,
  `pm request list`, `pm qa status`, `pm prefs`, `pm view ...`,
  `pm template list|show`, `pm project show|list`, `pm run list` and
  `pm roadmap item add` quote titles, goals, names, reasons and verdicts
  as one capped line; long text (a task's detail and notes, comments,
  sprint updates, a knowledge base entry and its export, an insight's
  body, a template's body, triage details, transcripts, worker and lead
  logs, `pm insights memory`, `pm squad launch --dry-run`'s command
  line) goes inside a
  reference-data fence; `pm review`, `pm merge` and `pm test` quote
  commit subjects and file names and fence the test output (`pm merge`'s
  refusal quotes it). `pm log` and `pm task show` print each event's data
  as valid JSON with every non-ASCII character escaped (no bidi or
  zero-width character passes), shortening long values instead of
  cutting the JSON. An error that echoes a name quotes it (sprint delete,
  milestone close and reopen) and an agent's error lines lose control and
  bidi characters. The "quoted data" sentence closes an output once. The
  user at a terminal reads everything as before; `--json` is unchanged.
  `tests/test_agent_text_quoted.py` runs every command of the parser
  against a store with hostile text in every free-text field and fails
  when a field or a new command prints someone's words unquoted.
- README_AGENTS.md's shared tables and lists (every command table and the
  notes under it, the JSON API table, the board's What it shows, Keyboard
  shortcuts and Settings lists, Development and Docs) are generated from
  per-feature fragments, `reference/<task-slug>.md`, sorted by each entry's
  key, then file name (`scripts/reference.py`, `reference/README.md`). The
  rendered page is unchanged: the only new lines are one HTML comment per
  region. `scripts/check.sh` runs `--check`, which catches a broken fragment,
  a line twice and a hand edit in a region, and passes a file that is only
  behind its fragments, so feature branches never touch the same lines.
- `pm merge` (single, batch) and `pm squad integrate` run the project pref
  `merge.regenerate` (a shell command) in the merged tree right after the
  merge commit and fold the files it changes into that commit; this repo
  uses `python3 scripts/reference.py --write`.
- The CLI index is a cache in `pmtool/__pycache__/` that `pm` rebuilds when a
  `*_cli.py` module changes; `pmtool/cli_index.json` is gone, and with it
  the rewrite after every merge.
- README: a "Set it up with your agent" section near the top, with one block to paste into Claude Code, Codex or Antigravity: the agent checks git and Python, clones the repository, runs the installer, checks the install and tells you how to start.
- README screenshots retaken from the seeded demo board after the design pass and the rename: the board (now `docs/design/shots/readme/board-desk-light.png`, so `docs/design/shots/after/` stays the design-pass record) and the Roadmap, with the SkillPM header, the sprint band and sentence-case labels; the board's alt text no longer mentions the burn-up graph, which is folded by default. README_AGENTS.md says how to retake both in one place.
- The README is now a short page for people: what ServicePM is, its features, install, quick start, where data lives, security and docs. The full reference (every `pm` command, the board's JSON API, squad operations, storage and development) moved unchanged to `README_AGENTS.md`, which README.md links to. `tests/test_readme.py` checks both files together, keeps README.md short with no command or API tables, and checks that every relative link in both files resolves.
- Only the installed app opens your real database: `db.connect` refuses,
  before opening or creating anything, a real database (`~/.servicepm`,
  the old `~/.claude/pm`) from a `pmtool` other than the one
  `~/.servicepm/app` links to (a worktree, a copy), for reads as well as
  migrations, with a message naming both paths and how to use a temp
  `PM_DB`; `pm home migrate` too. `PM_REAL_HOME_FROM_CHECKOUT=<checkout>`
  lets one checkout through on purpose (refused for agents, logged in
  `checkout-access.log`). A database newer than the running code is
  refused. Building the parser, `pm --help` (which no longer lists plugin
  commands; `pm NAME --help` does), `cli_index` and `import pmtool` open
  no database, and reading plugin state is read-only.
  `tests/__init__.py` gives a test module run by hand a temp `HOME`,
  `PM_HOME` and `PM_DB` (`pmtool/install_guard.py`).
- Tagged releases: `scripts/release.py X.Y.Z` (or `--minor`, `--patch`, `--major`) bumps the version in `pmtool/__init__.py` and `plugin.json`, moves the `changes/` fragments into a dated `CHANGELOG.md` section (`scripts/changelog.py collect --version`), commits "Release vX.Y.Z", makes the annotated tag `vX.Y.Z` with that section as its message and pushes the base branch and the tag together with `git push --atomic`. It checks first and refuses, changing nothing: a dirty or off-base checkout, a base behind origin, an existing tag, a version not higher, an empty release, a running `pm merge`, or a tree `scripts/check.sh` has not passed on. `--dry-run` shows what would change, `--no-push` keeps it local, `--suggest` picks the next number from the pending fragments. The PM cuts one at each sprint close (`docs/releasing.md`).
- Tests that check their changelog entry read it with `tests/changelog_entry.py`'s `entry(SLUG)`, which falls back to `CHANGELOG.md` once a release has moved the fragment.
- The product is now called ServicePM: the board's tab title and header, the Settings tab title, `pm --help` and the README heading say ServicePM. The `pm` command, the `pmtool` package, the `/pm` skill, project ids, saved keys and saved board choices are unchanged.
- The product is now called SkillPM (formerly ServicePM): the board's tab titles and header, the logo (its wordmark redrawn as "SkillPM"; the icon is unchanged), the default theme's name, `pm --help`, install.sh, the READMEs, the `/pm` skill and the current guides say SkillPM. The data folder (`~/.servicepm`), the `pm` command, the `pmtool` package, the `/pm` skill, project ids, saved keys and saved board choices are unchanged.
- `scripts/run_tests.py --serial` (and `CHECK_SERIAL=1 scripts/check.sh`) runs the same `tests/test*.py` modules as the parallel default instead of unittest discovery, which also picked up the QA squad's `tests/qa/` suites; `--qa` (`CHECK_QA=1`) adds those suites in either mode.
- Docs: the README's burn-up paragraph names `GET /api/x/burnup`, its `docs/plugins/` line lists `authoring.md` and `core-wiring.md`, and the docstrings and comments in `pmtool/burnup.py`, `pmtool/gitlinks.py` and `pmtool/server.py` name the plugin routes (`/api/x/burnup`, `/api/x/gitlinks`) instead of the removed `/api/burnup` and `/api/code`.
- Plugins: the `freeze` example of `docs/plugins/design.md` section 11 ships in `examples/plugins/freeze/` (`pm freeze on|off|status`; merges are refused while a project is frozen), tested by `tests/test_plugin_example_freeze.py`; the design doc and the authoring guide name `PM_PLUGIN_TRUST=1` and `PM_AGENT` where they described a test-only kernel flag, and no longer mention the unwritten `pm plugin check`.
- Docs: `docs/squads-spike.md` ends with a dated "What real runs showed" section (background subagents did not keep a headless lead alive or wake it; leads now start workers in the foreground), with a pointer from the two places that claimed otherwise; `docs/squad-live-dogfood.md` and the README's note on `result` segments no longer say a background worker wakes the lead.
- Ask the PM has a planner mode: when the request assistant sees a bigger goal (several dependent pieces of work), it files no tasks and hands the goal (`goal: {title, outcome, outline, constraints}` in `pm request result`) to the PM, who plans it as a new planned sprint. `pm status --json` lists it under `requests_waiting` (with `goal`) and `goals_to_plan`; `pm request close N --status planned --sprint NAME` ties the sprint and its tasks to the request (`plan` in `pm request show --json`); the board's request card, the Inbox and the Activity feed say it was handed over, then name the sprint and its tasks, with an "Open sprint" button that selects it in the Sprint picker.
- Board: each request waiting on the PM says how long it has waited ("Waiting for the PM for 4 min") and when the PM last checked ("The PM last checked 2 min ago", or "No PM session has checked since you sent this"), in the Requests panel and the Ask the PM box, kept current while it shows. When no PM session is running it says so and how to start one; after the reply, "The PM replied after 6 min" (`static/request-wait.js`, `GET /api/projects/<name>/pm-check`).
- `pm status`, `pm orient` and `pm request list --open` run by the PM session record the PM's last check (`request_waiting.note_pm_check`: one prefs row, at most once a minute, no event); request views have `pm_checked`, `pm_session` and `pm_reply_wait`.
- `pm request wait` follows pm's own code: when a merge changes `pmtool/`
  under a running wait, it waits until the checkout is settled (no `pm
  merge`, git merge or rebase in progress), checks once with the new code
  and exits 0 at once if something waits, else re-executes itself on the
  new code with the time left. A wait started before a merge that adds a
  new kind of thing to wake the PM for (as the Needs you answers did) no
  longer sleeps through it. It exits 4 (`result: "code_changed"`) only
  when it can't follow: "pm was updated, but the new code does not start
  (...): fix it, then start pm request wait again" or "pm was updated:
  start pm request wait again" (`pmtool/request_wait_code.py`).
- `needs_pm` on `pm status`, `pm next`, `pm review`, `pm merge`, `pm run
  finish` and `pm request wait` shows every kind present, also one added
  later with no words of its own yet ("<kind>: <item>", "handle each
  <kind>").
- The /pm skill says what each exit of `pm request wait` means (0, 1, 3, 4)
  and that after `pm merge` a running wait takes care of itself.
- Roadmap: the dialogue with the product owner can be made wider or narrower. From 1024 px a divider
  between the goals and the dialogue drags left and right (mouse, pen or touch), or takes keys when
  focused (`Left`/`Right` 16 px, with `Shift` 64 px, `End` widest, `Home` or `Enter` back to the
  default); a double-click resets it. The dialogue stays between 320 px and what leaves the goals
  480 px; the width is kept in this browser and shown clamped, not forgotten, when the window is too
  narrow for it (`static/roadmap-resize.js`, `css/808-roadmap-resize.css`).
- A roadmap goal you approve now wakes the PM's `pm request wait` and leads its `needs_pm`, once: the PM acknowledges it with `pm roadmap ack ID --note "..."` (PM-only), the note shows on the goal on the Roadmap view ("The PM has seen it: ..."), and it waits on the PM again if you approve it again, edit it, delete its sprint on the board, or two hours pass without it being planned. `needs_pm` reads the goals from the database for every command (it only saw them in `pm status` before, so `pm request wait` never woke for one). Items and `roadmap_to_plan` entries carry `pm_ack` and `pm_waiting`.
- The Roadmap view's "Waiting for the PM to plan" group shows how long the oldest goal has waited and when the PM last checked, with the same lines as a request waiting on the PM.
- `needs_pm`'s first line and `pm request wait` now say what to do for each kind that waits (a roadmap goal: ack it), not "reply or ack each request" for everything.
- `pm roadmap show` says when the product owner is waiting on your answers instead of "done"; `pm roadmap answer` says `pm roadmap propose` sends them; `pm roadmap propose --wait` prints what the owner wrote.
- The Roadmap view shows every goal the PM planned into one sprint (it showed only the first).
- README.md has a Plan future sprints section with a screenshot; `scripts/board_shots.py --roadmap` seeds the demo roadmap it is taken from.
- `tests/test_roadmap_e2e.py` walks the whole path on the CLI and in Chrome; the go-key hint Chrome test no longer lists every page's letter.
- Approved roadmap goals reach the PM, and only those: `pm status --json` and `pm orient --json` list them under `roadmap_to_plan` (in the user's order, with a "Roadmap goals to plan" line in the text), the PM files each one's tasks with the new `pm task add ... --sprint NAME --roadmap ID` (refused for a goal that isn't approved, or by an agent that isn't the PM) and marks it with `pm roadmap planned`. `pm task show` names a task's goal (`roadmap_item`), and every roadmap item in `pm roadmap show --json` and the board API has `tasks` and `task_count`.
- Deleting the sprint a roadmap goal was planned into (`pm sprint delete`, or the board) puts the goal back to approved, so the PM plans it again; unapproving a planned goal is refused with a message that says how to take it back.
- Roadmap product owner run: `pm roadmap propose [MESSAGE]` and the board's
  `POST /api/roadmap/<project>/run` start an AI product owner that reads
  your vision and the project and proposes a goal per future sprint (each
  marked as from your vision or as its own suggestion), or asks you
  questions, in the roadmap dialogue. Your next message resumes it; a
  message sent while it works queues its next turn. It writes only with
  `pm roadmap say|ask|item add|item update` and never approves, plans or
  files sprints and tasks. One run at a time; a failed run shows its
  error (`run` in `GET /api/roadmap/<project>`) and can be retried. Uses
  the request assistant's settings (no cost cap by default).
  Contract: docs/roadmap.md, section 13.
- The Roadmap's goals move on the board whenever they have not started, planned ones too: drag the grip, use Alt+Up/Down (Shift for the top or bottom), or the goal's new Move menu (Move to top, Move up, Move down, Move to position…). A planned goal moves with its sprint, so this is how you change which sprint runs next.
- Before a planned goal moves, the board asks the server what would change: when its sprint has tasks that depend on a sprint it would now run before, a confirm in place lists them by title (Move anyway / Cancel); otherwise it moves at once and the Undo toast says what changed ("Sprint 27 runs before Sprint 26", "Next sprint: Sprint 25"). Undo and Ctrl+Z put the order back, or say why they can't.
- The running sprint's goal, a closed sprint's goal and a sprint with no roadmap goal are fixed: no grip or Move, and a lock that says why. The Planned group says "Sprints run in this order, not by number" when they don't, and the sprint picker follows a move without a reload. On a phone, Move up / Move down buttons replace dragging.
- Roadmap: when you move a planned goal and the sprints' run order changes,
  the PM is told: a new `needs_pm` kind, `roadmap_order` (the sprint that is
  next now and the one that was, the pairs that changed, since when), wakes
  a waiting `pm request wait` and leads `pm status`, `pm next`, `pm
  review`, `pm merge`, `pm run finish` and now `pm orient` until the PM
  runs `pm roadmap ack --order [--note TEXT]`. Several moves are one nudge;
  an Undo before the PM saw it clears it; it never expires. The roadmap's
  data (`GET /api/roadmap/<project>`) has `pm_order`: whether the PM has
  seen the new order, since when it waited, and its note.
- `pm sprint start NAME` refuses a planned sprint that isn't next in run
  order, with one sentence naming the next one ("Sprint 25 is next in the
  roadmap's order (the user moved it ahead on 29 Nov): start it, or pass
  --out-of-order to start Sprint 21 first"); `--out-of-order` starts it,
  logged on the event. `pm sprint close --json` names `next_sprint`, the
  sprint to start now.
- Roadmap: a planned goal can be moved while its sprint has not started,
  and its sprint moves with it: the goals' order and the sprints' run order
  are one order (`pmtool/roadmap_order.py`, no migration). `pm roadmap item
  move ID --top|--to N|--up|--down|--before ID|--after ID [--dry-run]` and
  `--undo`; the dry run (and `POST /api/roadmap/<project>/items/<id>/move/preview`)
  shows the new order, which sprints now run before which and a warning when
  a sprint moves ahead of one its tasks depend on; `POST
  /api/roadmap/<project>/moves/undo` puts the order back exactly, or says
  what changed since. A goal the PM plans puts its sprint in the goal's
  place; a sprint with no goal keeps its slot; a sprint started out of order
  moves up. Only the user moves goals.
- The next sprint is one rule everywhere (`db.next_planned_sprint`, the
  first planned sprint in run order): `pm sprint close`'s carry-over (it no
  longer prefers a sprint positioned after the closed one), QA's task,
  triage's snooze, `next_sprint` in `pm status --json` and `pm orient
  --json`. `pm sprint list` and `pm status` say when the run order isn't the
  sprints' numbers.
- Roadmap store ("Plan future sprints"): one roadmap per project with your
  vision, a dialogue with the product owner run (text, questions, answers)
  and proposed sprint goals in order (proposed, approved, planned with the
  sprint's name, removed), in schema v16. `pm roadmap show|vision|say|ask|
  answer|approve|unapprove|planned` and `pm roadmap item
  add|update|move|remove|restore`, all with `--json`, and the board API
  under `/api/roadmap/<project>`. Only you approve; the product owner run
  (`PM_ROADMAP`) may only say, ask and propose, and never creates sprints
  or tasks; the PM may only mark approved goals planned. The contract is
  `docs/roadmap.md`.
- The board has a Roadmap view (/roadmap, a "Roadmap" link next to Board where the header has room, G then R, "Go to Roadmap" and "Plan future sprints" in the command menu): write the project's vision, plan future sprints in a dialogue with an AI product owner (its replies and multiple-choice questions, a working state, a failure with Retry), and review its proposed sprint goals in order after the sprints already planned: edit them in place, reorder them by dragging or with Alt+Up/Down, remove them (Undo puts them back in their place), add your own, approve them one by one or all at once. Approved goals wait for the PM to plan; planned ones show their sprint and tasks.
- `pm home migrate --rollback` freezes the new database in the same
  transaction as its "nothing new" check, before it moves the files aside:
  a `pm` that opened that database before the rollback and was waiting to
  write now gets a refusal instead of writing into the copy set aside and
  reporting success. A rollback stopped after that is finished by running
  it again; `pm home migrate` says so instead of copying forward.
- While a home migration is unfinished, every command gives the migration's
  refusal before its own usage error or argument checks (`pm insights
  answer` with no arguments stopped at the usage error).
- Board server: once the code on disk is back to the build the server runs, `/api/build` clears `restart_error` in the same answer that says it is no longer stale, instead of reporting both until the watcher's next check (a loaded machine delayed it); this was the flaky `test_broken_new_build_keeps_the_old_server` (`serve_handover.py`, `routes/board_refresh.py`).
- Board server: a write it refuses without reading the body (too large, wrong content type, a bad token) gets its error answer instead of a connection reset: the server half-closes and discards the rest of the body for up to 2 s (`BoardHandler._linger`). A 1 MB POST got its 413 only 135 times in 2000 before; this was the flaky `test_model_registry` `test_guards`.
- `pm home migrate`: a migration started while another one runs refuses with its reason instead of a bare "[Errno 2] No such file or directory" (a size read of a file the other run removed, such as `pm.db-wal`, now counts it as gone).
- Board header: at 1440 px with a mouse the Inbox, Triage and Requests words
  show again with ordinary content (two-digit counts, the default view
  links). The header's give-way order (`static/nav-room.js`) now hides the
  command button with the other labels (Ctrl+K opens the menu), then takes
  Show closed (only while it is off) and narrows the Project, Squad and
  Sprint pickers to 8rem (a long name ends in an ellipsis, in full in the
  tooltip) before the words; the room is measured from
  the roomiest row, so a row already full before the view links fit no longer
  hides squeezed pickers. The header test checks the rule (all three words or
  none; shown from 1440 px with ordinary content; the order) instead of
  fixed widths.
- Phone: the open Filters disclosure is about one screen (674 px at
  390 x 844, from 1,064): the mark and page links share a wrapping row, the
  pickers go two to a row with their labels above, Views, Display and Simple
  view share a row, the mode switch stays in Settings > Board, and a Close
  filters button sits at its foot (`static/filters-foot.js`,
  `css/880-phone-filters.css`). Esc closes an open Activity drawer first and
  leaves Filters for the next press. With cards selected the selection bar
  is one row (actions scroll sideways, Clear stays in sight) and the floating
  Ask the PM button hides: at 360 x 640 the fixed chrome takes 28 % of the
  screen, down from 50 % (`css/881-phone-selection-bar.css`).
- Board header: the Activity button shows only where the Activity rail can
  open (the Board and a squad's board); on Squads, Roadmap, Insights and
  plugin pages it opened nothing (`static/view-controls.js`, one rule for
  every page, including later ones). The floating Ask the PM button on a
  phone now also shows on Roadmap, Insights and plugin pages, like the Board
  and Squads; Inbox, Triage and Settings still hide it.
- Board copy: the sprint strip no longer shows a "Sprint stats" label (pass-2 copy sheet); on a squad's
  board its one visible line is "Whole sprint, all squads". A running worker's chip says "running, run 1,
  under a minute" instead of "<1m". `tests/test_copy_sheet.py` reads the copy sheet's table in
  `docs/design/pass-2.md` and checks every row on the live pages.
- Knowledge base: an entry's page keeps the page head's sentence, as every other page does. The header's
  view links sit in the same place on every view: the current view is no longer semibold (its fill and
  colour mark it), which had moved the links after it by 1 or 2 px (`css/870-view-links-place.css`).
- Board: grouped by squad, an archived squad's row says "<name> (archived)", as the squad filter does.
- `pm sprint delete` by you at a terminal counts as yours, as on the board: a roadmap goal planned into
  the sprint goes back to approved and waits on the PM again. Its refusal for a sprint with tasks names
  `pm task update SLUG --sprint` and `pm task drop`. The PM's last check of the requests waiting on it is
  also recorded from `pm request wait` and the commands that lead with `needs_pm` (a hook looked up a
  function that did not exist).
- Settings: Project is in four groups (What the PM works from, Branches and merging, Workers and the PM,
  Archive); "Connected" says when no host session is connected instead of showing nothing; Data says once
  that PM_DB or PM_HOME chose the database; "Show keyboard shortcuts" moved from Server to Board; a theme
  card's credit stays within two lines.
- ServicePM logo: an icon (an S drawn as a task's path through three lanes,
  ending in a dot) on an accent-green tile, used as the favicon (light and
  dark) and beside the name in the board header; `static/logo.svg` (and
  `logo-light.svg` / `logo-dark.svg` for the README) is the lockup with a
  drawn wordmark.
- Settings > Project: a "QA at sprint end" switch (`pm project set --qa/--no-qa` from the board, through the new `GET`/`PUT /api/projects/<name>/qa`, loopback clients only for the write: turning it on creates or adopts the QA squad), with the squad's name and scope shown read-only; and a read-only "Project id" line with the `pm project rename` command (`static/settings-qa.js`, `routes/project_qa.py`).
- Settings > Board: card density (Comfortable or Compact, the project's display options), "Show the Activity rail on wide screens" (off: from 1280 px the feed opens from the Activity button like a drawer and the lanes get the width; `static/activity-rail.js`) and, while the burnup plugin is mounted, "Show the burn-up graph" (its fold). Each control calls its module's own setter (`changeDisplay`, `setShowClosed`, `setActivityRail`, `setBurnupOpen`) instead of driving another control.
- Board: with Simple view on, the header row has an "Ask the PM" button from 641 px (Simple view hides
  Requests, whose panel held the only other one). It opens the Ask the PM box as `C` does and shows the
  count of requests that need you; on a phone the floating Ask the PM button stays (`static/simple-ask.js`,
  `css/690-simple-ask.css`).
- Board: Simple view, one switch that strips the whole board down and back.
  Cards show only the title, priority, sprint and labels; the Activity rail,
  the needs-you strip, the burn-up, sprint updates and the secondary header
  and filter-row controls are hidden (the project and Sprint pickers,
  Settings, the search box, New task and the lanes stay, and an active
  filter keeps its count and Clear). Turn it on or off with the Simple view
  button at the end of the filter row (on tablets and phones in Filters;
  while on, it also shows in the header row), the M key, "Toggle Simple
  view" in the command menu, or Settings > Board. It is remembered per
  project for every browser (the pref `board.simple`) and leaves your
  Display options and saved views exactly as they were
  (`static/simple-view.js`, `static/css/660-simple-view.css`).
- The SkillPM home: pm's data now lives in `~/.skillpm`. `pmtool/home.py`
  resolves `PM_DB`, `PM_HOME`, `~/.skillpm`, then the older homes
  `~/.servicepm` and `~/.claude/pm` while they still hold the data
  (following `moved.json` pointers to the newest, refusing a loop), then a
  fresh `~/.skillpm`. Nothing moves by itself: data in `~/.servicepm` keeps
  working there until you move it.
- `pm home migrate` moves a `~/.servicepm` home to `~/.skillpm` (and still
  works straight from `~/.claude/pm`), as safely as before: it leaves the
  earlier migration's `migrated.json` behind, makes `~/.skillpm/app` point
  where `~/.servicepm/app` does, rewrites stored paths in top-level `.json`
  files too, and refuses `PM_DB` naming the new database until it has
  finished. `--dry-run` prints a plan you can read: what is copied,
  linked, rewritten and left behind, what happens afterwards and how to
  undo it.
- `pm home status` and Settings > Data name the SkillPM home, the history
  of moves (`~/.claude/pm -> ~/.servicepm -> ~/.skillpm`), what to run
  next, host links still going through `~/.servicepm/app`, and another
  home holding a database pm doesn't use.
- The installed-app guard takes the newest app link (`~/.skillpm/app`, else
  `~/.servicepm/app`) and guards the databases of all three homes, so the
  installed checkout keeps working and a worktree stays refused before,
  during and after a move.
- `install.sh` links `~/.skillpm/app`; the Antigravity plugin is now
  `plugins/skillpm` (plugin id `skillpm`). Run again over an older
  install, it moves every host link to `~/.skillpm/app`, removes the old
  `plugins/servicepm` link and points a left-over `~/.servicepm/app` at
  the same checkout; `--uninstall` removes the old links too. Data is never
  touched.
- The self-restarting board server never hands over while its database is
  being moved.
- Insights: `pm insights act INSIGHT N` counts an insight's actions from 1, as `pm insights show` now lists them ("action 1, File a task: ...") and the docs say; out of range it says `insight #2 has 1 action(s): N must be 1`. The board's `/api/insights/<project>/<insight>/actions/<n>` keeps the 0-based index it always took. `pm task add --insight-run RUN --insight KEY` now files a task from any insight, also one whose only action is "Add as a convention": it is recorded as the PM's own ("The PM filed SLUG from this").
- Host trials: `scripts/host_trial.sh` turns the Insights analyst off for its throwaway project (`insights.auto` false), so closing the trial's sprint starts no paid analyst run (its summary and docs/hosts-checklist.md say so). It also refuses a trial folder inside `~/.skillpm` (beside `~/.servicepm` and `~/.claude`), and finds the installed app at `~/.skillpm/app` and Antigravity's plugin at `plugins/skillpm`, falling back to the old `~/.servicepm/app` and `plugins/servicepm`.
- `pm roadmap show` and `pm request show` print their text inside a reference-data fence when the caller isn't the user (the PM, a lead, a worker, the owner run), as squad threads and knowledge base briefs do: nothing the product owner run, the request assistant or the user wrote can close it or pass for instructions. `--json` and what you read in a terminal are unchanged.
- Board: the three Sprint fields (the header filter, the detail sheet's and the New task
  form's) are searchable. Focus or click one to list its sprints under Active, Planned and
  Closed headings, each with its status; type part of a name to narrow the list (the first
  match is highlighted, "No sprint matches" when none does), Up/Down/Home/End to move, Enter
  to pick, Esc to close and keep the previous choice (a second Esc closes the sheet or
  dialog). "All sprints" and "No sprint" always stay in the list. The original selects stay
  in the page, hidden, so saved views, the URL, "Show closed" and the command menu's sprint
  entries work as before (`static/combobox.js`, a reusable searchable select;
  `static/sprint-picker.js`).
- Milestones (the idea of Linear's project milestones): a goal delivered over several sprints, with its progress in one place. `pm milestone add|list|show|update|close|reopen|remove`; `pm sprint add NAME --milestone M` and `pm sprint set NAME --milestone M|-` put a sprint in one. Progress is the tasks done across the milestone's sprints (duplicates left out, as `pm stats` does) and its sprints closed; closing a milestone with open sprints needs `--force`, and removing one leaves its sprints in no milestone. `pm status` shows the milestone of the sprint in scope and its progress in one line (`milestone` in `--json`), and `pm sprint list` groups sprints by milestone. Schema v11 adds the `milestones` table and `sprints.milestone_id`.
- Board: the sprint strip shows the selected sprint's milestone ("Milestone Launch · 2 of 4 sprints closed · 31 of 58 tasks done") with a slim bar and its percentage, and the target date with how far off it is, overdue said in words; the Sprint pickers show each sprint's milestone as a second line and find sprints by milestone name; Settings > Milestones lists them and adds, renames, retargets, closes and reopens them. API: `GET`/`POST /api/milestones/<project>`, `POST /api/milestones/<project>/<id>` and `.../close`, `.../reopen`.
- Sprint updates (the idea of Linear's project updates): `pm sprint update [NAME] --health on-track|at-risk|off-track --text T [--author pm|you]` posts a short status update on a sprint (default: the active one; the text from `--text` or stdin), `pm sprint updates [NAME] [--json]` lists them newest first, and `pm sprint show` includes the latest (`latest_update`). `pm sprint close` posts one from the retro (health from what was carried over and blocked; `update` in its output) unless one was posted in the last 5 minutes. API: `GET /api/sprint-updates/<project>[/<sprint>]`, `POST /api/sprint-updates/<project>/<sprint>` (as `you`), `DELETE .../<id>` (your own).
- Board: the sprint strip shows the latest update under the goal (a health badge with a shape as well as a colour: On track, At risk, Off track; the first line; who and when; only the badge on the phone's folded strip). It opens the history and a form to post one; the Activity feed says who posted an update and its health.
- The PM skill posts a sprint update at each standup where something changed, with the health taken from blocked tasks, needs-you items and rework.
- Board: archive a squad from its card on the Squads page. The confirm opens in place and lists what is still open in plain words (a running lead, which is stopped first, tasks in progress, unmerged commits, unread messages, an open question), with a button that says what it does; the toast offers Undo. "Show archived" (remembered by the browser) lists archived squads after the live ones with Restore; a restore blocked by another squad's scope says which squad owns which glob. An archived squad's page has a banner with Restore and a read-only thread, and the Squad filter calls it "NAME (archived)" instead of "unknown" (`static/squad-archive*.js`, `css/860-squad-archive.css`).
- `pm worker launch` refuses a task of an archived squad, naming `pm squad restore`, as `pm squad launch` does.
- Squads: `pm squad archive NAME [--yes]` and `pm squad restore NAME` (you or the PM; never a squad lead or a worker). An archived squad leaves `pm squad list`, `pm squad ps`, `pm status --squads` and `/api/squads` (so the board's Squads page and squad filter), each saying how many it left out; `--archived` / `?archived=1` lists it, marked. Its tasks, runs, logs, transcripts and thread stay readable; it owns no paths, takes no new task or message, and can't be launched, resumed or woken until restored. The archive is refused, with what is still open, while its lead runs, tasks are in progress or review, `squad/NAME` has unmerged commits, or the lead's messages or question are unread or unanswered; `--yes` stops a running lead first and records the rest. The QA squad can't be archived while QA is on. No migration: the state is the `squad_archive` / `squad_restore` events.
- API for the board's archive controls: `GET /api/squads/<project>/<name>/archive` (the guard, as data), `POST .../archive` (`{confirm?}`), `POST .../restore`.
- Board: talk to a squad. Each squad's card on the Squads view and a squad's board have a Messages button (with your unread count and "Question for you") that opens the squad's thread in a side sheet: your messages, the PM's and the lead's, each of yours marked "Read by the lead" or "Not read by the lead yet", whether the lead is running, stopped or can't be reached, how long your message has waited and when the lead last checked; a box to write to the squad (Ctrl+Enter sends, the draft is kept); the lead's multiple-choice question answered in place. A lead's open question also shows under Needs you ("A squad lead asks you"). New API: `GET /api/squads/<project>/<name>/delivery`.
- Squad messages reach the lead: a running lead finds its unread messages,
  fenced, at the head of the commands it runs between tasks (`pm next`,
  `pm status`, `pm run finish`, `pm squad show`, ...; `lead_messages` in
  `--json`); a stopped lead is resumed with them in its prompt by the write
  itself (`pm squad say|answer` and the board start `pm squad wake NAME`
  detached, under the launch claim), and again by its wrapper when a
  message came in as it ended its turn. A wake that fails says so in the
  thread (`notices`, `lead: unreachable`) and leaves the messages unread.
  A lead's open question shows under needs you (`pm status`, `pm orient`,
  the Inbox), and lead messages the PM hasn't read are a `needs_pm` kind
  (`squads`), so `pm request wait` returns for them (docs/squad-messages.md,
  section 12).
- Squad message threads: one thread per squad between you, the PM and the
  squad's lead (`pm squad thread|say|ask|answer|read|threads`, the API
  under `/api/squads/<project>/<name>/messages`, schema v17). Who may write
  comes from who the caller is (a lead only in its own squad's thread),
  each reader has its own read mark, the lead's questions to you use the
  request form, and what reaches a lead's prompt is fenced as reference
  data. The contract is `docs/squad-messages.md`.
- Squads: a message to a stopped lead that can't wake it is now always said in the thread, once, with what to do. Before, the background `pm squad wake` could die before it reported (its folder gone, `pm` refusing to start, a newer database, a half-updated checkout, a killed process), and the board's "Waking up" went back to "Stopped" with no word. Now the wake always runs with the project and its repository given explicitly; a lead whose last folder is gone (a removed worktree) is not resumed somewhere else: the thread says so and that `pm squad launch NAME` starts a new lead with the unread messages; and a wake that ends without reporting is found by the next read of the thread and shown as "Can't be reached" with pm's own error and where its log is.
- README.md has a short "One install, several hosts" section: where the data lives, how the PM is chosen and how a task gets its model. README_AGENTS.md, `docs/hosts.md`, `docs/routing.md` and the `/pm` skill now agree on the PM-only commands (the routing rules included), what a Codex subagent looks like in Settings > Project, how to set a model's `host_alias` (the CLI; the Settings > Models form shows options only for `command` models), and what to do on a new project or a host with no session id.
- `pm prefs set|unset` refuses agents the `hosts.*` keys (who is the PM: use `pm pm set`) and pm's launch claims (`launch.*`); the user at a terminal still can.
- A preferred-host session replaced while it was quiet is now told that `pm pm claim` takes the role back, instead of being told to act as a worker; the skill claims and carries on.
- `--force-pm` on a command that isn't PM-only lists every PM-only command, the routing rules included.
- `tests/test_standalone_e2e.py`: one install (`install.sh` into a temp HOME, each host flag), one database, a Claude Code, a Codex and an Antigravity session, the preferred PM, refusals of every PM-only command, failover and demotion, routing by rule and by task model with a removed model skipped, the knowledge base brief in a worker's prompt, and a migration from `~/.claude/pm` with both sessions carrying on.
- QA scripts' real-database guards and the QA docs name `~/.servicepm/pm.db` as well as the old `~/.claude/pm/pm.db`.
- The ServicePM home: one install and one database for every host. pm's
  data now lives in `~/.servicepm` (`pmtool/home.py` resolves it: `PM_DB`,
  `PM_HOME`, `~/.servicepm`, the old `~/.claude/pm`, a fresh
  `~/.servicepm`), and `install.sh` links `~/.servicepm/app` to the
  checkout, with Claude Code, Codex and Antigravity linking to that one
  install; `./install.sh --uninstall` removes only those links.
- `pm home status [--json]` says where the data is and why; `pm home
  migrate [--dry-run] [--to PATH] [--no-backups] [--rollback]` moves
  `~/.claude/pm` there: checks first, copies the database with the backup
  API and verifies it, copies the run files, rewrites stored paths on the
  copy, leaves the old home as it was with a `moved.json` pointer and a
  database that refuses writes, and resumes or rolls back after an
  interruption. While a migration is unfinished other commands refuse.
- Settings > Data (`GET /api/home`) shows where the data lives and, while
  it is still in `~/.claude/pm`, the commands to move it.
- pm warns (once a day, never under `--json`) when its database is on a
  network drive or in iCloud Drive, Dropbox, OneDrive or Google Drive,
  where SQLite's locking is unreliable (`docs/db-spike.md`, follow-up 7).
- Done tasks are archived once they have been done longer than the project's period (`pm project set --archive-after DAYS`, default 14, 0 = never; also in Settings). Archived is computed, never stored, and nothing is deleted: `pm status` and `pm task list` leave archived tasks out and say how many (`--archived` / `--all` bring them back), `pm task show` says "archived", `/api/tasks` takes `archived=0|1|only` and returns `archived_count`, and the board's Done lane ends with "N archived · Show" (with "N in closed sprints hidden" when that applies too). Search gets an "Include archived" checkbox, and links, the command menu and pickers still find archived tasks. Retros, stats, the burn-up and QA still count them.
- Task comments: the detail sheet's "Recent events" is now one Activity thread, oldest first, mixing the task's comments with its status changes, edits, runs and merges; a review verdict (`pm run finish --verdict`) shows as the PM's entry. A box under it posts your comment (`Cmd/Ctrl+Enter`), keeps what you type as a per-task draft through polls and reloads, and your own comments have Edit and Delete (asked inline). Author badges say You, PM or Worker; comment text is plain text with line breaks, links and task-slug links. A new comment from the PM or a worker is announced while the sheet is open, and cards show a comment-count chip (`static/comments.js`, `comment-text.js`, `comment-chips.js`, `/api/comments`).
- `pm comment add|list|edit|delete` and `pm task comment SLUG TEXT` (author `pm` unless `--author worker|you`; text from the argument or stdin); `pm comment list --author you --since EVENT_ID|TIME --json` lists the project's new comments, and `pm task show` includes the task's `comments`. `/api/tasks` gives each task a `comment_count`, and the `comment_edit` event now carries the author too. The PM skill reads your new comments on every state re-read and posts its questions and review details as comments.
- Manual order (the idea of Linear's): "Manual" is a new Order by option in the board's display options. With it on, drag a card by its grip to a place in a lane (an insertion line shows where; a bulk selection moves together, keeping its order), or use `Alt+Up`/`Alt+Down` (one place) and `Alt+Shift+Up`/`Alt+Shift+Down` (top or bottom of the lane); the Move menu gets "Move to top" and "Move to bottom". Moves are optimistic, say where the card went and can be undone. In swimlane rows the order applies within each row's lane.
- `pm task update SLUG --before OTHER | --after OTHER | --top | --bottom` places a task in the manual order; `POST /api/tasks/<project>/<slug>/rank` does the same for the board (with an optional `status`, so a drag to a position in another lane is one request). Each move logs one `task_rank` event (quiet on the board).
- `pm next` still lists by priority, and now breaks ties within a priority by the manual order, so reordering cards within a priority tells the PM what to start first. `pm task list` and `pm status` list by the manual order within each status when the project's board order is Manual.
- Storage: migration v10 adds `tasks.rank` (a REAL, one sequence per project; see `pmtool/ranking.py`). Existing tasks are numbered in today's order (priority, then created), so nothing moves on upgrade.
- Model routing: a task's worker runs on the model its routing decides. A
  model set on the task (`pm task add|update --model`, the task sheet,
  bulk edit) wins; else the project's ordered rules (`pm route rule
  add|list|update|remove|move`, Settings > Models: label, priority, size
  and squad conditions, first match wins); else the squad's or project's
  worker model. A rule whose model was removed is skipped with a warning.
  `pm route SLUG` explains the choice and what each host's sub-agent tool
  or `pm worker launch` would run. `pm run start` and `pm worker launch`
  default to the routed model and record `routed_model` / `routed_by` on
  the run; `pm next --json` and `pm task show --json` carry them. Tasks
  get an optional size (S, M, L), with a suggested one shown, never
  applied. Schema v15 (`tasks.model`, `tasks.size`, `route_rules`); see
  `docs/routing.md`.
- Sub-tasks and links between tasks (migration v8: `tasks.parent` and a `task_relations` table; `pmtool/relations.py`). `pm task add --parent SLUG` and `pm task update --parent SLUG|-` make a task a sub-task (same project, one level deep, no cycles); `pm task relate A duplicate|related B` and `pm task unrelate A B [--kind K]` link two tasks. Marking A a duplicate of B moves A to done with the note "Duplicate of B" and keeps its detail; it refuses when A's branch has unmerged commits or a run is unfinished, unless `--force`, and never touches git. Every task in JSON gains `parent`, `children`, `progress`, `duplicate_of`, `duplicates` and `related`; `pm task drop` makes a parent's sub-tasks top level.
- `pm next` no longer offers a parent with open sub-tasks; `pm status` lists parents whose sub-tasks are all done under `ready_to_close`. Duplicates don't count as delivered work in `pm stats`, sprint retros (a new `duplicates` list), the burn-up or the QA brief.
- Board: a parent card shows "3 of 5 done" with a small bar, a sub-task card "Part of <parent>" (opens the parent), a duplicate "Duplicate of <task>". The detail sheet gains Parent, Sub-tasks (add an existing task, or "New sub-task" opens the New task form for a child), Duplicate of / Duplicates and Related, each with Remove, and a task picker searched by title or slug (`static/relations.js`, `static/relation-picker.js`, `/api/relations/...`).
- Task templates (the idea of Linear's issue templates): `pm task add SLUG TITLE --template NAME` starts a task from a skeleton with a "Done when" section; built-ins `bug`, `feature`, `board-feature`, `spike`, `follow-up` and `chore`, plus your own in `<pm home>/templates/tasks/` or a repository's `.pm/templates/tasks/`. `pm template list|show|path` lists, prints and locates them.
- `pm task lint SLUG ...` / `--all-open` reports tasks with no done definition or unfilled `[[...]]` template blanks and exits 1; the PM runs it before starting a worker.
- The board's New task form and the triage Accept form have a Template select that fills the detail and selects its first blank; `GET /api/templates` lists templates and `POST /api/tasks` takes `template`. The request assistant files tasks with a template where one fits.
- Faster tests: `scripts/run_tests.py` runs the suite in parallel, one test class per process (big classes split, small ones grouped, slowest first, `--jobs N` defaulting to the core count), each with its own `TMPDIR`, `PM_DB`, `PM_HOME` and cwd; it prints failures in full, the 10 slowest tests and a summary line with the test count, takes a module, class or test name for a single run, and has `--serial`. `scripts/check.sh` uses it (`CHECK_JOBS=N`, `CHECK_SERIAL=1`). Test repos are copied from one made once per process (`tests/repo_template.py`) instead of running `git init` and `git config` each time.
- Requests to the PM no longer go unseen: a request waits on the PM, whatever its status, until the PM replies (`pm request reply`, the new `pm request ack ID [TEXT]`) or closes it. `pm request list --open` (alias `--waiting`) lists every waiting request with why ("1 task filed, not acknowledged", "instruction for the PM", "assistant failed (...)"); `pm status --json` and `pm orient --json` gain `requests_waiting` (also `requests_waiting_on_pm`) and `from_user_unstarted`, with a line in the text output (`pmtool/request_waiting.py`, no migration).
- The board's Requests panel, the Ask the PM box and the request's Inbox item say "The PM hasn't picked this up yet" or "The PM replied"; the Inbox adds how long it has waited when the PM has been at work meanwhile.
- `pm task lint` passes a sub-task without its own done definition when its parent has one, and `pm task add --template ... --detail` keeps a detail that has its own done definition as it is instead of merging it into the skeleton (whose leftover blanks then failed lint).
- The PM skill reads `requests_waiting` and `from_user_unstarted` on every state re-read and replies to each waiting request ahead of other work of the same priority.
- Board themes: a theme (colours in a light and a dark version, and optionally fonts, corner radii, type scale and shadows) chosen separately from the System / Light / Dark mode. Each theme is one file, `pmtool/static/themes/<id>.css`, found automatically; the pick is per device with a shared default (the `board.theme-name` pref), applied before the first paint. Switch with "Use the <name> theme" in the command menu or `pm prefs set --global board.theme-name <id>`. `GET /api/themes` lists them. A sample theme, Harbor, ships with it.
- `scripts/contrast_check.py` checks every theme in both modes, plus the focus ring on every surface, text on the status fills and how far apart the status colours are; `scripts/theme_check.py <id>` runs that and the layout sweeps for one theme. `docs/design/themes.md` is the guide for theme authors.
- The last hand-written sizes, radii and rings in the board's stylesheets are tokens now (no visible change), and a test keeps every stylesheet on tokens.
- Theme gallery in Settings > Board: one card per theme, each a miniature board drawn in that theme's own colours, fonts and corners for the current mode, with its name and credit. Rest the pointer on a card (or move to it with the arrow keys) to try the theme on the whole page; click or press Enter to keep it, Esc to go back. The System / Light / Dark mode buttons sit at its top. The command menu has "Theme: next", "Theme: previous" and "Theme: show all themes", and, once you type, "Theme: <name>" for each theme.
- Wording: "theme" now always means the named theme and "mode" light or dark. The header's switch is "Mode" ("System mode", "Light mode", "Dark mode"), Settings > Board has "Mode" next to the "Theme" gallery, and the command menu's mode rows are "Mode: System", "Mode: Light" and "Mode: Dark" (they were "Use the dark theme" and so on; the theme rows were "Use the <name> theme").
- `pm prefs set board.theme-name <id>` refuses an id that is not a listed theme (or `default`), naming the themes. `GET /api/themes` previews also carry `style`: the theme's body and heading font stacks and its two main corner radii.
- Themes, all together: `scripts/theme_audit.py` opens the real pages in every theme and mode (board, hover, task sheet, peek, bulk bar, command menu, shortcuts, toast, Ask the PM, Simple view, each Settings section, Inbox, Triage, Insights, Squads, the Knowledge page and an entry, a plugin page) and measures what is on screen: text and placeholder contrast against the background really behind them, a 3:1 focus ring on each kind of focusable, chart marks and the logo, and pressed or selected states. `scripts/theme_check.py` runs it, and `--all` now runs every layout sweep per theme (`--jobs` themes at a time), with the newer Simple view, Ask button, phone plugin-link, picker and Knowledge page sweeps added.
- `scripts/board_shots.py --themes all` shoots every theme in both modes at 390 and 1440 px (board, task sheet, Settings, Inbox, Insights) and composes one contact sheet per page kind and size (`--sheets-only`, `--sheet-format jpeg`).
- Theme gallery: a card's bundled font is fetched only once the card is on screen (opening Settings > Board fetched all four font files, 108 KB, at every width; now none on a phone, one or two on wider screens); a card's credit line is the credit's first clause ("Based on the Nord palette by Sven Greb (Arctic Ice Studio)").
- Theme manifests: a line indented past the fields always continues the previous value, so credits hold bare URLs (the palette themes had wrapped them in `<...>`).
- Themes: Floe has more character (ice-blue lanes, geometric headings, knife-edge corners, a frosted rim on raised surfaces); Cyanotype light's in progress is a teal pencil instead of olive-gold; Dracula light's review is a cooler pink, apart from blocked; Everforest's review is its purple instead of a third yellow; Nord light's accent and statuses are more saturated at the same contrast; the sprint bar's backlog track sets off in progress, review and done at 3:1 in every theme (Gruvbox dark, Monokai light and Sightline dark changed; the pairs are now in the contrast check).
- Simple view's Chrome test scrolls a Settings switch into view before clicking it (the theme gallery had pushed it below a 900 px window).
- Board themes: ten original themes, each with a light and a dark version and its own fonts, corners and shadows (`static/themes/*.css`): Foolscap (paper and ink, book-serif headings, flat), Greenbar (monospace and square: green phosphor in dark, green-bar line-printer paper in light), Sightline (high contrast, every text colour 7:1 or more, Atkinson Hyperlegible, larger text), Meringue (soft pastels, round corners, cloud shadows), Pinstripe (dense: cool greys, the smallest type and near-square corners), Kiln (sand, clay and ochre, slab-serif headings), Floe (glacier and slate, ice-cyan accent), Cyanotype (blueprint lines in dark, whiteprint in light, DIN-style headings, drawn edges), Fizz (hot pink, bright statuses, Nunito, bubbly corners, sticker shadows) and Gloaming (low-glare dusk with a honey accent). Greenbar, Sightline and Fizz bundle their fonts (Inconsolata, Atkinson Hyperlegible, Nunito; SIL OFL 1.1, Latin subsets from Fontsource, 33-38 KB per theme) in `static/themes/fonts/`; the others use system font stacks.
- Board themes: ten themes built from well-known palettes, each in a light and a dark version: Catppuccin (Latte / Mocha), Dracula (Alucard / Dracula), Everforest, Gruvbox, Monokai (light designed), Nord (light designed from Snow Storm), One Dark (One Light / One Dark), Rosé Pine (Dawn / main), Solarized and Tokyo Night (Day / Night). Each is one file in `pmtool/static/themes/`, passes the contrast and status-colour checks in both modes (colours that failed were made lighter or darker, keeping their hue; each file lists them), and sets corners, shadows and some heading fonts to suit it (system fonts only). Credits and licences are in each file and in README_AGENTS.md, "Theme credits".
- Plain-text worker logs in the transcript viewer: lines of a transcript that aren't a known JSON shape (the `codex` and `command` runners' logs, a banner before stream-json, JSON of another program) are now output blocks instead of being skipped, grouped by blank lines, size and (while the log grows) pauses, with terminal colour codes stripped and secrets masked. The run's exit record ends the transcript ("Exited with status 0 after 4m 12s", "Killed by SIGTERM", or the error), for `pm worker launch` runs, request assistant runs and squad leads. The viewer shows output blocks as monospaced text that expands when long; `pm run transcript` prints them too. Claude Code bookkeeping lines are no longer counted as skipped.
- The card's Transcript button now shows on any card whose run has a transcript, also when the card has no run chips.
- A triage queue for problems found outside a task's scope (migration v9: a `triage` table; `pmtool/triage.py`). `pm triage add TITLE --detail D [--from SLUG] [--label L] [--priority P] [--source worker|pm|qa]` files a finding; `pm triage list|show|accept|decline|duplicate|snooze|reopen` decide it. Accepting makes a backlog task (no sprint unless `--sprint`, labels plus `triaged`, optional `--parent`); a duplicate adds the finding's detail to the open task as a comment; declining needs a reason; a snooze (a time, a duration, `tomorrow` or `next-sprint`) ends on its own when read. `pm status` reports `triage: {new: N}`. `pm project rename` covers the new table.
- Board: a Triage page at `/triage` (`static/triage.js`, `triage-pane.js`, `triage-forms.js`, `/api/triage/...`): a header button with the count of new items, the list with source, the task it was found during, suggested priority and age, a pane with Accept (a prefilled form), Decline (asks the reason), Duplicate (the task picker) and Snooze, history filters, keys `J`/`K`, `1`, `2`, `3`, `H`, `G` then `T`, and command-menu entries.
- The PM skill sends workers' out-of-scope findings to triage instead of filing P2 tasks, and triages at sprint planning and when idle.
- Workers on other models: `pm worker launch SLUG [--model NAME] [--brief FILE]` makes the task's worktree and starts the model's runner there detached (`claude` headless, the `codex` CLI, or any argv template in the model's `options.command`), with the API key passed only in the child's environment; `pm worker ps|logs|stop` watch and stop it; the run is recorded with its pid and `transcript` path, stays open after exit 0 and is closed as `failed` (or `abandoned` by stop) otherwise, and `pm recover` reports a live worker as `running` and an ended one's exit. A model's `runner` now names a runner kind (`agent`, `claude`, `codex`, `command`).
- Spike results in the knowledge base. A spike (a task with the `spike` label, as the `spike` template sets) names its write-up with a `Deliverable: docs/spikes/NAME.md` line, and the doc starts with a `Decision:` line. When the task is merged (`pm merge`, also in a train) or moved to done (`pm task move SLUG done`), pm saves the doc as the task's knowledge base page: kind page, tag `spike`, linked to the task, the decision as its summary and the whole doc as its body, with the file and commit as its source. A second finish updates the page (its history keeps the old text). It never blocks: a missing doc or decision line is a warning with the command to add the page by hand, `pm kb spike SLUG --from FILE --decision "..."` (also the backfill: `--all`, `--dry-run`). A page you removed is left alone. `pm task lint` flags a spike with no deliverable line; the spike template gains Options, How to decide and the Deliverable line. On the board, the Knowledge page has a Spikes button, a spike page shows its Decision and Full write-up, and a spike task's sheet shows "Spike result" first. A page can now hold 48,000 characters; agents' briefs carry a long page's decision and reasoning sections (6,000 characters) and say where the rest is.

### Removed

- The claude.ai board page (`board/pm-board.html`) and its sync commands (`pm board export|import|snapshot`, `pmtool/board.py`). The local board served by `pm serve` is now the only board; its edits go straight into the DB.
- Merge trains: `pm merge SLUG SLUG...` and `pm merge --ready` merge several reviewed branches onto the base in a temporary worktree, run `test_cmd` once, bisect a failing batch to drop the offender, fast-forward the base and push once; `pm merge --prepare` merges the base into task branches and tests them concurrently (`--jobs`); every `pm merge` takes a per-project lock.

### Fixed

- Transcripts: a secret that crossed a cut was only partly masked. A private key block split across two output blocks (at 100 lines, 4,000 characters, a blank line, a JSON event or a live-tail pause), a page, a tail read or a live read showed its second half; the tail kept by the head/tail cut of a long item could show the end of a key block or the rest of a long bearer token; a tool call's summary was cut before it was masked; and a cursor pointing into the middle of a line showed half a token. Text is now always masked before it is cut (`transcript_mask.mask_cut`, the cutter refuses unmasked text), each output block is masked with what it inherits from the lines before it (recorded by offset while the file is indexed), a cursor is moved to a line start, and JWTs and PGP private key blocks are masked too. `pm worker logs` (which only hid the model's key) and `pm squad logs` (which hid nothing) now mask like the transcript viewer. Masking a long url-safe token no longer takes time quadratic in its length.
- Board: `C` opens Ask the PM on every view (Squads, Inbox, Insights, Triage, Settings, the Knowledge page and other plugin pages), not only the Board, as the shortcuts help says. The guards are unchanged: not while typing, not with a dialog or a menu open, not with Shift, Ctrl, Cmd or Alt, not on key repeat; Esc closes it and leaves you on the same view (`static/ask.js`).
- Board: the Knowledge header link no longer disappears when Squads is open. The Squads summary line takes the spacer's place in the header and wraps to make room, but the header's fit check counted it as a fixed-size item and hid any plugin link that narrowed it. It now lets a link take the summary's room while the summary stays on at most two lines (`static/plugin-pages.js`).
- Board: the Sprint pickers' lists scroll again. With many sprints (more than about nine rows) the highlight moved out of sight below the list and the wheel or a touch drag did nothing, so the lower sprints could only be found by typing: any scroll inside the list re-placed it, which measured it without its height limit and so reset its scroll to the top. A scroll inside the list no longer re-places it, placing it keeps its scroll, the highlighted row (and, moving up, its group's heading) stays in view, and Page Up / Page Down move 8 rows (`static/combo-scroll.js`). The bulk bar's Sprint… menu opens scrolled to the checked sprint (qa-bug-sprint-picker-list-wont-scroll).
- Burn-up: what a closed sprint completed is what was true at its close. A duplicate reopened after the close counted as completed at the close (completed 2 where that close's retro said 1 done, the duplicate left out). A task that was a done duplicate at the close (from the events) is now never counted completed; scope still follows the tasks' state now, so it agrees with the sprint strip (`pmtool/burnup.py`; burnup-duplicate-reopened-after-close).
- `pm status` says how many of its done tasks are duplicates: its head line read "4 done" right under its own milestone line "1 of 5 tasks done" with no note. It still counts lanes, as the board does (Done lists every done task), and now adds "(3 closed as duplicates)" after the done count (also `pm status --all`, per project and in total, and `pm status --squads`, per squad), with `duplicates` in `--json`; the Squads page's done/total progress leaves done duplicates out, as every other count does (qa-bug-status-counts-done-duplicates).
- Board on a phone: a plugin's header link (the example plugin's Hello) is never in the header row at 640 px and less, on any page; it is a row of the Filters panel instead, with Inbox, Triage, Insights and Settings, and "Go to <title>" in the command menu leads there too. With the link and the Needs you word together the row was 415 px wide at 390 px (in a project without Triage items): Activity and the live dot went off the screen and the page and every dialog scrolled sideways; the width check read `innerWidth`, which a phone's browser grows with the page. Wider, the check now uses the layout viewport's width. Below 390 px Needs you is its person icon and count, and the row wraps rather than overflow (it ran up to 45 px past a 320 px screen with no link at all) (`static/plugin-pages.js`, `css/640-plugin-nav-phone.css`, `css/641-phone-header-narrow.css`; qa-bug-phone-header-overflows-with-plugin-link).
- Board: the Sprint pickers' "No milestone" group is named "No milestone" for screen readers, not "NO MILESTONE": it was named by its heading, which CSS upper-cases, and Chrome took the upper-cased text; the same for the Active, Planned and Closed groups of a project without milestones. Every group is now named from its own text (qa-bug-no-milestone-group-name-uppercase).
- Squads page: opened by its URL (address bar, reload, bookmark), its header now shows Inbox, Triage and Requests. The first poll rendered before the board was marked ready, and /squads gets no other render from quiet polls (`static/poll.js`).
- Sprint strip: a closed sprint's "carried over" count now includes a carried task that is a reopened duplicate, as the strip's own count and the burn-up do; only duplicates that are done stay out (`static/sprint.js`).
- Requests button: its count now covers every request, not only the newest 50 the list shows, as the Inbox's does. `GET /api/requests` gains `older: {count, need_you}` (the requests past the 50 and how many of them wait on your answer or failed), and the panel ends with "N older requests not listed (K need you). pm request list shows them all." (`routes/requests.py`, `static/requests.js`).
- `pm serve --ensure` / `--status`: a recorded board server that missed the 1-second health check on a busy machine was taken for dead, its state file removed, and `--ensure` started a second server on the default port (8765 or the next free one); `--status` said it wasn't running. A recorded process that is still a `pm serve` now gets a second, 10-second check first (`pmtool/server.py`). Fixes the flaky `test_serve_stale` restart and status tests.
- Card peek: a finished run recorded as 0 seconds no longer says "took 0s" (`static/peek-content.js`).
- Plugins: the board's own keys are published to plugins. `GET /api/plugins` gains `reserved_keys: {keys: [{key, where}], go_keys: [{key, what}]}`, derived from the shortcuts dialog's files (`pmtool/plugins/keys.py`), and the board API gains `board.reservedKeys()`. A plugin shortcut on one of them logs a console warning and the shortcuts dialog says where it doesn't work. New `board.goKey({key, title, run})` adds G then a letter (a taken letter is refused). The manifest's new `provides.keys` (`"y"`, `"g y"`) declares a plugin's keys, and `pm plugin doctor` reports a `key_clash` problem for a declared key, or a literal key in its modules, that the board uses itself. The `hello` example uses Y and G then Y (`static/plugins.js`, `static/go-keys.js`, `docs/plugins/authoring.md`).
- README: Settings has six sections, not four; Plugins is now listed.
- Insights: the Breakdown's "Most rework" no longer names the group of tasks without one ("(no label)", "(none)", "(no run)"); it names the worst real group, or says "Only tasks without a label have 3 or more done tasks." (`static/insights-geom.js`).
- Insights: the range (Last 3, Last 6, All) and the Breakdown's grouping are kept across reloads and follow you to another browser: the global pref `board.insights` (`{range, by}`, saved through `static/prefs.js`).
- Insights, cycle time: one very slow task no longer squashes every box. The axis stops at the highest sprint's upper fence (the middle half's top plus 1.5 times its height), unless the slowest task is close to it, and a task above the axis is drawn as an arrow at the top with its time (`static/insights-geom.js` `cycleTop()`, `static/insights-charts.js`, `css/580-board-leftovers-5.css`). A log or broken axis was not chosen: both make the boxes harder to read.
- Settings > Milestones: put a sprint in a milestone from the board. Each open milestone has an "Add a sprint" picker of the project's other sprints (one in another milestone moves) and each of its sprints a Remove button, as `pm sprint set NAME --milestone M` does. New `POST /api/sprint-milestone/<project>` `{sprint, milestone}` (`static/milestone-sprints.js`, `routes/milestones.py`).
- Header: the Project and Squad pickers are searchable comboboxes, as Sprint is: a long name ends in an ellipsis in Safari too (a native select is clipped there) and shows whole as a tooltip; typing filters the names, "All projects" / "All squads" stay listed. The selects stay in the page, hidden, so everything that reads them works as before (`static/project-picker.js`, `css/580-board-leftovers-5.css`).
- Header, Filters disclosure (up to 1023 px): Tab now goes Needs you, Filters, then the pickers it opens under the row; the pickers' markup came before Needs you, so Tab reached them first although they show below the row (`static/filters-order.js` moves them after the Filters button while folded, and back from 1024 px).
- Search row at 641-839 px (899 on touch screens), where one line can't hold it: two deliberate lines (the Views button and the search box, which takes the rest; then the chips, Label and Display) instead of a wrap that left "Any label" and Display alone on the second line (`css/580-board-leftovers-5.css`).
- Board: a hidden Activity rail no longer shows for a moment on a slow load. The board's modules can arrive after the first paint, so `theme.js` (the classic script in `<head>`) now sets the rail's class from the local copy of the prefs, as it does for the theme. Fixes the flaky first-paint check in `test_board_prefs`.
- Board screenshots and Chrome checks: `scripts/board_shots.py` starts headless Chrome with a 1280 x 800 window. Chrome's own default (about 756 px) is inside the 641-1023 px header fold, so a check that never sized the page clicked pickers that had moved into Filters.
- Plugins: pages and header links. `board.page({path, title, render(box)})` adds a board page of the plugin's own, routed like /inbox; while it shows, one shared rule hides the board's strip, lanes and filter row (`html.view-plugin`, `css/600-plugin-pages.css`), `render(box)` runs each time it opens and "Go to TITLE" joins the command menu. `board.navLink({title, href})` adds a link to the header's views that never pushes the header onto a second row: it shows only where the row keeps every item's size and row, no overflow and 16 px to spare (measured after each render and resize), else the command menu leads there. The manifest's new `provides.pages` (`["/hello"]`) declares the pages; the board server serves the board at a mounted plugin's pages, `GET /api/plugins` lists them per plugin as `pages`, and a page that is one of the board's own paths (/inbox, /settings, /api, ...) is not served and `pm plugin doctor` reports a `page_clash` problem (also for a page two plugins declare). Opened directly, a plugin page says "Loading…" until its plugin mounts, and that it isn't available if it never does. The `hello` example has a /hello page and a Hello link (`static/plugin-pages.js`, `static/plugins.js`, `static/route.js`, `pmtool/plugins/pages.py`, `docs/plugins/authoring.md`, "Pages and header links").
- Insights: long times read in days from 48 hours on ("9d", "2d 12h"), not "216h", on the axes, in the findings and in the tables (`static/insights-geom.js` `durShort()`; it has no Python twin, and the Inbox and Activity feed durations already said days).
- `pm serve --status` on a recorded server that doesn't answer took up to 10 seconds more: it ran `--ensure`'s second, longer check. It now makes the short check only and says "pm: board server at URL (pid N) is not answering (busy or hung); `pm serve --ensure` waits up to 10 s for it, then restarts it", keeping the record; JSON gains `answering` (true/false). `--ensure` keeps the long check (`pmtool/server.py` `recorded_server()`).
- Activity feed: `pm request close` on a request still waiting on the PM showed two rows, "Request N closed as planned" and "The PM replied to request N", and the Inbox item said "The PM replied", though the PM wrote no reply. The note the close writes in the thread ("Closed as planned.", so the request stops waiting) is now marked (`via: "close"` in its `request_message` event; `requests_store.add_message(..., via=)`) and left to the close's own row; where it is worded it reads "The PM closed request N", in the feed (`static/requests.js`, `static/feed-rows.js`) and the Inbox (`pmtool/inbox_feed.py`) alike.
- Design direction: the search row's two lines at 641-839 px (899 on touch screens) are by design, and `docs/design/direction.md` (Header) now says so under the header table.
- Header below 768 px: in the open Filters band the folded page links (Inbox, Triage, Settings, the command button, and Insights on a phone) show before the pickers, and Tab now reaches them in that order too (Filters, the links, then the pickers); they came after the pickers. While the band is open they are moved to just after the Filters button; closed, each goes back to its place in the row (`static/filters-order.js`).
- Milestones can be reordered: `pm milestone move NAME --before OTHER | --after OTHER | --top | --bottom` (the shape of `pm task update --before/--after/--top/--bottom`), `POST /api/milestones/<project>/<id>/move` `{before: id} | {after: id} | {top: true} | {bottom: true}` (answers `{project, moved, milestones}`), and Move up / Move down buttons on each row of Settings > Milestones (focus stays with the milestone; "Moved milestone X to place 2 of 3" is announced). Open milestones still list first; a move changes a milestone's place among its own group. Storage: `milestones.move_milestone()` on the existing `position` column (no migration; registered in `text_mask.py` and `secret_columns.py`), one `milestone_move` event, "Moved milestone X before Y" in the Activity feed.
- Sprint health colours tell apart in every theme: `scripts/contrast_check.py` checks the health badge's On track, At risk and Off track colours (`--accent`, `--p1`, `--blocked`) at Delta E 15 in both modes, like the lanes and priorities. Gruvbox drew On track and At risk in the same yellow: P1 and At risk are now gruvbox orange (red a shade deeper in light, the At risk fill an orange tint, the selected fill a step darker in dark); Gloaming's ember P1 leans a little redder. The badge already has a shape and a word for every state, on the strip, the phone's folded strip, the update form and the history.
- Theme gallery: Esc ends a preview started by resting the pointer on a card, wherever focus is, as the line under the cards says.
- Command menu: a click on "Show requests to the PM" opens the Requests panel (the same click closed it again); Settings, Inbox, Insights, Triage and the other pages now offer "Go to Board" (typing it ran "Go to Inbox").
- docs/design/direction.md calls the header's System / Light / Dark group the mode switch, not the theme switch.
- `pm home migrate` now sees a `pm serve` started in a terminal, not only the `--ensure` one recorded in `serve.json`: every board server holds a locked record in `serve-running/<pid>.json` in its home while it runs (`pmtool/serve_presence.py`), and the migration (and a rollback, for the new home) refuses, naming the server's pid and address and how to stop it. A server killed with SIGKILL leaves a record that never blocks.
- `pm home migrate --rollback` of a finished migration now refuses over writes in the new database that log no event (it compares the row count and SHA-256 of every table with the migration's own, recorded in `migrated.json`), not only over new events. Host session heartbeats (`host_sessions`) are the one exception: liveness only, so the rollback drops them and says so (`Not carried back: ...`). The rule is in docs/storage.md, "Moving to the ServicePM home" (`pmtool/home_guards.py`).
- A `pm home migrate` killed while writing its first journal no longer blocks every later one: a `migration.json.tmp-<pid>` (or `migrated.json` / `moved.json`) temp file whose process is gone doesn't make the destination "not empty", and the next run removes it.
- `install.sh` refuses a relative `HOME` before writing anything, like an empty or missing one, `/` or a file; it used to exit 0 with every host link dangling.
- Board: the Roadmap link and a plugin's header link (the Knowledge link) now show on every view in the same place from 1024 px, the Board too (Roadmap was hidden below 1720 px, 1840 on touch screens, except on /roadmap). Before, it was hidden on the Board where the row was full (1024 and 1440 px with a mouse, 1280 on touch screens) while every other view showed it. Where the Board's row is full, the items after the spacer give way first, one step at a time and only as far as needed. The order is: the Project label, "Show " and the live word; Needs you as its icon; the mode switch; the Inbox, Triage and Requests words; Activity as its icon; Show closed; and last the pickers narrowing. A link is hidden (the command menu still leads to it) only when every step is taken. Each step is a look the header already has at a narrower width, and every accessible name stays (`static/nav-room.js`, `css/800-nav-room.css`).
- Board: the Squads summary line wraps onto two lines inside the header without making the header 2 px taller (Simple view at 1024 px).
- Board: the shortcuts help lists `/`, Shift+V, V and Ctrl/Cmd+B under a new "On the board" heading, because they only work there. "Esc clears the search box" moved there too; closing a dialog or menu stays under "Anywhere".
- `pm`: two more error messages keep pm's own names readable instead of `[masked]`: the lead session in "squad … was launched by another pm process meanwhile", and the merge lock file name in `pm home migrate`'s "a `pm merge` holds the merge lock".
- Board header from 641 to 1023 px (tablets, narrow windows): one row with
  no horizontal overflow (it ran up to 300 px past the window on the board).
  The Project, Squad and Sprint pickers, Show closed and the theme switch
  fold into the Filters disclosure, now shown up to 1023 px; below 768 px
  Inbox, Settings and the command button (and Triage without new items)
  fold there too, as on a phone. A long project or squad name in its picker
  ends in an ellipsis (`css/560-header-tablet.css`, `phone.js`;
  docs/design/direction.md has the table of what shows at which width).
- Board header: the Insights link follows the same rule as the other view links, so the navigation is the same on every view. It is now last in the views (after Board, Roadmap, Squads and Knowledge), shows wherever the row has room (on the Board from 1280 px with the widest counts, on every other view from 1024 px), and is always shown on /insights. It no longer pushes Knowledge sideways on /insights. Where the row is too full (the Board at 1024 px with the widest counts) it is the first link to give way, and nothing else moves. It can still be reached from the command menu ("Go to Insights"), G then N, and the sprint strip's "Compare sprints in Insights" (`static/insights.js`, `static/plugin-pages.js`, `css/540-insights.css`; docs/design/direction.md, "View links first").
- Activity: a sprint update's sentence says "On track", "At risk" or "Off track" also in the feed's own fallback (`static/feed.js`), never the stored value (`on-track`); `static/sprint-updates.js` already did.
- `pm` errors keep the names pm made itself readable: the entries of a destination that `pm home migrate` finds "not empty (...)", such as `migration.json.tmp-12345`, and the lead's session id in "squad ... is already running" were shown as `[masked]`. Code that puts such a name in an error passes it through `usage_mask.own()`; a usage error, which repeats what was typed, is masked as before.
- Insights: the cycle-time chart's "above the axis" labels no longer run into each other or the next arrow at phone width: a label goes right of its arrow, else left, else it is left out (the value stays in the mark's name, tooltip and table), and a sprint with two values above the axis gets one arrow, the larger (`static/insights-over.js`).
- docs/hosts.md, "Not covered": a Claude Code sub-agent started with the Agent tool carries the PM's session id and no marker, so pm sees it as the PM; only convention limits it today.
- Simple view and the shortcuts of the controls it hides: Shift+V (Display) and V (Views) open their popover under the visible Simple view button instead of at the window's top-left, and Escape gives focus back to that button rather than to the hidden one; the command menu's "Show requests to the PM" shows the Requests panel (it was hidden with the header's extras) and closing it focuses the Simple view button; "Show Activity" is not offered while Simple view hides the Activity rail. The pages (G then I, T, N, S) open as before (`simple-view.js`'s `anchorFor()`, `css/680-simple-view-popovers.css`).
- README_AGENTS.md's Keyboard shortcuts had two "Anywhere" bullets, one still saying `C` opens the New task form (it opens Ask the PM); they are one bullet now, and the section also lists `M`, `G` then a letter, `U`, the Manual order keys and the task comment keys. A test checks it against the board's shortcuts dialog (`static/shortcuts/*.html`): every key with its one-line meaning, no key the dialog doesn't list.
- `PM_REQUEST` (which tags the tasks a request's assistant files with that request) is dropped from the environment of squad leads, `pm worker` runs and the request assistant like the parent session's variables (`squad_runtime.ENV_DROP`; listed under "env dropped"), so a lead or worker started from such a session no longer attributes its tasks to the request; the assistant still sets its own.
- `pm: error:` messages raised by a command (not only usage errors) no longer echo a secret- or generated-looking value the caller gave, such as an unknown task slug or model name: it reads `[masked]` in the text and in `--json`'s `error`; ordinary words, slugs, paths, URLs, numbers and dates stay (`usage_mask.elide`, applied in `cli._fail`, the one place errors are printed).
- Deleting a sprint (`pm sprint delete`, the strip's "Delete sprint") reports the saved views that still pick it (`views: [{id, name}]`; they are left as they are) and moves the triage items snoozed "until the next sprint" that named it to the next planned sprint, or puts them back in triage when no planned sprint is left (`snoozes: {moved, until, woke}`, logged with `moved_from`); they no longer come due at once. The board's announcement says both, and applying such a view shows its sprint as "NAME (deleted)" in the picker and the strip instead of quietly switching to the active sprint (`static/sprint-gone.js`).
- Ask the PM: after Undo of a planned goal whose sprint stays (it was there before the plan, or other work is in it), the request's next line said its tasks start when the PM starts the sprint. It now says the plan was undone, its tasks were removed, the sprint stays and the request waits on the PM again (`request_goal.UNDONE_KEPT`).
- A `pm home migrate` that passed its checks while another one was running no longer migrates a second time once it gets the lock: it used to copy the frozen old database over the new one and lose everything written since (two migrations started together did it in a fifth to a half of the rounds). Every check is now made again under the migration lock and the old database's lock, right before acting, and the late one stops with exit 2: `nothing to migrate: the data has already moved to ~/.skillpm; nothing to do`. It also refuses when the data moved to another folder (`--to`) meanwhile.
- A migration never replaces a live database, whatever its checks said: it refuses to write over a destination that holds `migrated.json`, a journal that is not its own, or a `pm.db` it did not put there (or that changed since it did).
- `pm home migrate --rollback` reads the migration's state again once it holds the lock: a rollback that decided before a resume finished and pm wrote to the new home now refuses over those writes instead of moving the database in use aside, and two rollbacks at once no longer leave a journal that blocks every pm command. `--rollback --dry-run` runs the rollback's checks and says `Would refuse:` when the rollback would, and `--dry-run` says another migration is running instead of offering to resume it.
- Board header: it sticks to the top only while it takes at most 40 % of the visible screen (the on-screen keyboard shortens it); taller, it scrolls with the page. On a phone the open Filters disclosure made the stuck header 1,112 to 1,124 px tall on an 844 px screen, so the search box, Display, Simple view, the label filter and the board under them could not be reached; now they are reached by scrolling, at 360 x 640, 390 x 844, a landscape phone (844 x 390) and with the keyboard up, also in Simple view. While the header does not stick, the lanes and the pinned sprint band no longer leave room for it (`static/header-pin.js`, `static/css/850-header-pin.css`).
- Board header: Escape closes the open Filters disclosure from inside the header and puts focus back on the Filters button.
- Board on a phone: the page no longer scrolls into an empty band under the shown lane's last card. The five lanes sit side by side in the board's scroller, so the board was as tall as the tallest lane even while a shorter one showed; now only the lane in view sets the height (`phone.js` names it in `#board[data-phone-lane]`, `css/510-qa-fixes-s10-b.css`).
- Board on a phone, in swimlane rows: a row's cell for the shown lane is as tall as its own cards (an empty one stays small) instead of stretching to the tallest cell of the hidden lanes.
- Board: no more "ResizeObserver loop completed with undelivered notifications" in the console when the board above the Activity rail changes (a saved view, a filter, the sprint strip folding). The rail's room (`rail-room.js`) is now measured in the next frame instead of inside the observer that its own change resizes.
- Board: the board's lanes no longer show above the Squads list. After about 30 seconds on Squads with nothing happening, the board refetched the project list and un-hid its lanes, so both showed at once until the next full refresh or the next click. One place in `board.js` (`showView()`) now decides whether the board or the Squads list shows, it still runs while a card drag holds back the lanes, and on `/squads` the page's `view-squads` class hides the board, its sprint strip, Needs you, the Activity rail and the filter row from the first paint on.
- `pm stats` and `/api/stats` no longer decode every event of the project on every call. They read only the start and finish of each run and each done task's first move into in progress and last move into done, with SQLite reading the fields out of the event data; a sprint's stats read only that sprint's tasks and their events; and `pm serve` keeps the last 8 payloads, reused until the project has a new event. The numbers are the same. On a board of 5,000 tasks and 50,000 events, the board's repeated `/api/stats` goes from about 950 ms to 15 to 18 ms, a payload built from scratch takes about 2.5 times less CPU, and a sprint of 4 tasks takes 4 ms instead of 230. `scripts/spike/bench_serve.py` and `scripts/spike/bench_cpu.py` (from the tech-stack spike) build that board and measure the board's reads and `pm` commands on it.
- Tests: three test classes (`test_squad_cli`, `test_squad_runtime`, `test_worker_runtime`) had a `fail()` helper that
  shadowed `unittest.TestCase.fail`, so failing assertions in them passed silently. The helper is now `pfail()`,
  the one stale assertion it hid is fixed, and `tests/test_testcase_shadow.py` fails if any test class in `tests/`
  shadows a `unittest.TestCase` name again (`python3 tests/testcase_shadow.py` lists offenders).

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
