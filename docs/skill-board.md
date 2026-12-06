# Running Skill board saved jobs

How a Skill board saved job runs, for the person who operates pm. The
design and its reasons are in `docs/spikes/skill-board.md` (sections 3 to
9). This page describes the shipped jobs and how to run them.

## Ready-made jobs

Each project starts with four saved jobs. Choose a model before running
one. Each recipe allows ten minutes and has no preset spend limit. A job
without sources can ask one focused question in Needs you when allowed
to use `skill ask`. Results appear in run history.

| Job | What it does | Allowed commands or additions |
| --- | --- | --- |
| **Sort new triage items** (`builtin-sort-triage`) | Reviews the first 25 new items, creates backlog tasks outside any sprint for clear findings and links clear duplicates. Leaves uncertain items new. Up to ten actions across the run. | `skill ask`, `skill done`, `triage list`, `triage show`, `task list`, `task show`, `triage accept`, `triage duplicate` |
| **Write the sprint’s status** (`builtin-sprint-status`) | Reads the active sprint's tasks, counts and recent updates. Posts one update to that sprint with its goal, progress and blockers or next steps. Requires an active sprint. | `skill ask`, `skill done`, `sprint show`, `task list`, `task show`, `sprint update` |
| **Tidy the knowledge base** (`builtin-tidy-knowledge`) | Reviews the first 25 active entries, clarifies up to ten summaries from the entries themselves and names possible overlaps in the result. Requires Knowledge to be enabled. | `skill ask`, `skill done`, `kb list`, `kb show`, `kb edit` |
| **Read the last stand-up** (`builtin-stand-up`) | Recaps the latest stand-up and files agreed actions in Triage. Requires Knowledge, one ready notes or mail source and a certified runner. | `kb add`, `triage add`, `skill done` via validated output |

The triage result links the items it handled and their tasks. The sprint
result links the posted update. The knowledge result links the entries
whose summaries changed. The triage job leaves sprint and owner decisions
to you. The sprint job leaves scope and task status alone. The knowledge
job preserves bodies, tags and attempts, and leaves overlapping entries
in place.

## Sources for saved jobs

Open Settings → Sources → Add a folder to register an export or another
folder of top-level Markdown or text files. Use Write a source with the PM
to plan a program input with its own protocol. Read the source protocol
from Settings and review who approved each program version. The
[generic source design](spikes/skill-sources.md) describes proposals, the
named secret store and deterministic fetch and map.

In the saved job editor, select up to four ready sources. Clear both direct
folder lists first and allow only `kb add`, `triage add` and the required
`skill done`. A copy starts with no sources. Pause and Remove stop open
runs that use the source. Resume a paused source to make it available again.
After removal, update each job's selection. Jobs with sources require a
model runner certified with every tool disabled. The approved list is
empty, so these jobs report “This model runner cannot read sources with
tools disabled.” before reading any input.

A certified source session receives the newest five records from each
granted source in the seven UTC days before the run starts, up to 32 KiB
including framing. pm checks every approved program digest and compares
two maps of the same fetched items before it sends any records. Source
text reaches the model on stdin as quoted JSON inside the outside-data
fence. The model session has no tools or pm command credentials.

pm validates the returned Knowledge and Triage additions and writes them
together. Each addition shows “Sources used” with its run, source and
record reference. Use “Undo run additions” on the run or
`pm skill undo RUN` to remove the whole batch. If any addition changed
or was used, the entire batch stays. Source run details and additions
are available on this computer.

### Set up Read the last stand-up

Copy a few Markdown or text notes into a folder and add it under Settings
→ Sources → Add a folder with content set to Notes. Include “stand-up”,
“stand up” or “standup” as whole words in each relevant filename. The
folder source uses file modification times, so preserve them when
copying files if they record when the stand-up happened. Alternatively,
use Write a source with the PM to develop a deterministic program and its
input protocol. The PM or you approve the program after its checks pass.

Grant exactly one ready notes or mail source in the job editor. pm looks at
the 14 days before launch and chooses up to five distinct records from the
latest matching UTC day, newest first by the records’ own timestamps.
Empty input and input with no usable match both return “No matching source
records.” If pm detects an incomplete read or the selected records do not
fit the prompt, the run fails before starting the model. The result lists
the selected titles. Each addition cites its supporting records and Undo
removes the batch together.

## What a run is

A job without sources starts its model in the background on **your own login**: the
stock `claude` or `codex` program, exactly as `pm worker launch` would,
with your home folder and its runner configuration. There is no container:
the agent has your full file and network access. pm adds no credential
and clears direct key and endpoint variables (`ANTHROPIC_API_KEY`,
`ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `OPENAI_API_KEY`,
`OPENAI_BASE_URL`, `CODEX_API_KEY`, ...) from the runner's environment, so
the runner uses its normal login. A run never falls back to another model.

- Claude: `claude -p --model ID --max-turns 40 --output-format stream-json
  --verbose --permission-mode dontAsk --strict-mcp-config --tools ...
  --allowedTools "Bash(pm *)" ...`, plus `--max-budget-usd` when the job
  has a spend limit. Custom jobs get Read, Write, Edit, Glob, Grep and Bash.
  The launcher adds the named folders as working directories and pre-approves
  file edits only in the named write folders. The ready-made jobs get Bash only.
- Codex: `codex exec --model ID --cd SCRATCH --sandbox danger-full-access
  --json --skip-git-repo-check -`, after `codex login status` (20 s).
- The brief goes on the runner's stdin from a private file that is removed
  once the runner has started. Its working folder is the run's private
  scratch folder `<PM_HOME>/skills/runs/<run>/<segment>/` (0700). The brief
  gives the absolute project path so the runner can resolve the job's
  project-relative folders.

## Who may start one

Only you: from the board on this computer (the run, stop and answer
routes are loopback only; a device on the network can read runs and
history for jobs without sources) or from your terminal (`pm skill run`,
`stop`, `answer` and `undo` are
refused to every agent: the PM, workers, leads, the assistant). A saved
job run cannot start a run, its own or another's: its pm accepts only the
commands below.

## What pm checks while it runs

Every `pm` the agent runs carries the run's markers (`PM_AGENT=1`,
`PM_SKILL_RUN`, `PM_SKILL_SEGMENT` and a fresh 256-bit `PM_SKILL_TOKEN`
known only to the runner; pm stores its digest). However pm is started
(`pm`, `python3 -m pmtool`, `python3 -m pmtool.cli`, `pmtool/cli.py`,
another checkout of this code, `pm --version`), `cli.main` hands such a
call to `pmtool/skill_commands.py` before anything else. One marker is
enough: an incomplete set is refused. Then, in one database transaction:

1. the run must be running at that segment, the token must match, and no
   Stop, limit, question or result may have closed the segment; otherwise
   "This saved job run is no longer accepting commands.";
2. the attempt is counted (100 per run and 256 KiB of arguments, both
   segments together), even when it is then refused;
3. the command must be exactly one of these shapes and on the job's list,
   else "This saved job does not allow COMMAND.":

   | Capability | Shape after `pm` |
   | --- | --- |
   | task list / show | `task list [SPRINT]`, `task show SLUG` |
   | triage list / show / accept / duplicate / add | `triage list`, `triage show ID`, `triage accept ID`, `triage duplicate ID TASK`, `triage add TITLE --detail TEXT` |
   | sprint show / update | `sprint show`, `sprint update HEALTH --body TEXT` (once per run, the sprint active at start) |
   | kb list / show / edit / add | `kb list`, `kb show SLUG`, `kb edit SLUG --summary TEXT`, `kb add SLUG TITLE --summary TEXT` |
   | skill export | `skill export FOLDER NAME TEXT` |
   | skill ask / done | `skill ask --text TEXT`, `skill done --summary TEXT [--detail TEXT]` |

4. changes are limited to 20 per run (10 for the triage and knowledge
   ready-made jobs);
5. the write runs in a savepoint, and every event it logs is tagged with
   `skill_run` and `skill_segment`. A caller can't set those fields: pm
   drops them and sets them only for a checked run.

Output is one JSON object (at most 25 rows, text fields cut at 1 KiB,
64 KiB in all), exit 0, or `{error}` and exit 2.

`skill export` writes a new file (mode 0600, never an overwrite) directly
in one of the job's write folders, walking from the project's folder
without following symlinks or crossing to another disk, and never into
pm's own data or the runners' folders.

**This is not a security boundary.** The folder lists are instructions,
and the agent can ignore them, read or change other files, use the
network, open the database directly, or run pm without its markers. The
command gate and the tags cover the ordinary way of using pm, so you can
see and undo what a job did; the Save and Run sentence on the board says
so.

## Limits and what stops a run

| Limit | How | Ends as |
| --- | --- | --- |
| Time (1 to 60 minutes) | `worker_wrap --deadline` on the monotonic clock, across both segments; waiting for you doesn't count | Time limit reached (`deadline`) |
| Spend (optional, US cents) | reported (Claude) or estimated from the registry price (Codex) as usage arrives; Claude also gets `--max-budget-usd` | Spend limit reached (`budget`) |
| Output | Usage is read from stdout lines up to 16 KiB. Longer lines are skipped in chunks. | The run continues within its time and spend limits. |
| One run per job | the open-run index; waiting counts | 409 "This saved job already has an open run." |
| Worker slots | starting, running and stopping runs count once in the model's pool (or the shared `max_workers` pool), with workers and pending worker launches | 409 "No worker slot is free for this model." |
| Stop | stopping is recorded and commands revoked first, then SIGTERM to the wrapper's group, SIGKILL 10 s later | Stopped (`user_stopped`) |

A spend limit is refused for a model with no cost source, and a run that
asked a question with unknown or partial spend so far can't continue
with a limit ("Spend so far is unknown. ...").

## When something crashes

Each segment's wrapper writes `exit.json` (with `elapsed_seconds`), its
watchdog kills what is left of the group, then `skill_runtime.py
finalize` settles the run. The board, `pm skill history|result`, the PM's
`pm request wait` (woken by the exit stamp) and every start run the same
settlement, so a run is never "running" forever:

- the wrapper is gone without an exit record: Failed, `runner_lost`;
- a starting run nobody claimed for 30 seconds: Failed, `launch_lost`;
- the process could not be started: Failed, `spawn_failed`;
- exit 0 without `pm skill done`: Failed, `no_result`; another exit:
  Failed, `runner_error`, with the runner's last error line.

When pm cannot check the wrapper's identity (`ps` gave no answer) it
signals nothing and reports Stopping until a later read can.

## Needs you

A job with `skill ask` may ask you one question in its first segment.
The run then waits (holding its one open run but no worker slot), the
question shows in Needs you as "Saved job needs you" with a box for your
answer. The terminal command `pm skill answer RUN --file PATH` takes
JSON `{ask_id,text}`. Both accept 1 to 32,000 UTF-8 bytes of answer text.
pm trims surrounding whitespace, converts CRLF and CR line endings to
LF, keeps tabs inside the answer and drops other control characters
before counting bytes. A saved job's own question is limited to 1,000
UTF-8 bytes.

Your answer starts the second segment of the same run with the question,
your answer in a fenced block and what the job already changed. Run
history shows the answer with its line breaks. An unanswered question
expires after 7 days.

## What a run records

`pm skill result RUN` (and `GET /api/skills/<project>/runs/<id>`) gives
the state, reason, model, start and end, limits, usage (tokens and cost
with its source; "Recorded so far" when a segment was cut short; "Cost not
known" without a report or price), the result, the question and answer,
and links to what the run changed, read only from its tagged events. The
database keeps the history; full transcripts are not kept. A run's
scratch folder is removed a day after it ended.

## Draft a saved job from words

Instead of filling every field, you can describe in plain words what a
saved job should do. An assistant asks what it still needs and writes a
draft of every field; you save it, edit it, or discard it.

1. **Start:** `pm skill draft start "TEXT"` (or `--file PATH`, `-` for
   stdin), or `POST /api/skills/<project>/drafts {description}`. An empty
   description is refused ("Describe what the saved job should do."); at
   most 4,000 characters. pm starts the assistant in the background, the
   same way as the Ask the PM assistant, with the project's assistant
   limits (turns, budget and model in Settings) and 10 minutes per run.
   At most 3 drafts of a project are being written at once.
2. **Answer:** the assistant may ask up to 2 rounds of at most 3
   multiple-choice questions (the same shape as request questions: a
   header, a question, 2 to 4 options, and your own words always
   possible), only about what changes the job: what it reads, what it may
   change or write, how much it may spend. It decides the rest and lists
   it as assumptions. Answer with `pm skill draft answer ID --round N
   --data '{"answers": [{"selected": ["LABEL"], "other": ""}]}'` or
   `POST .../drafts/<id>/answers {round, answers}`. An answer to a round
   that is no longer open is refused ("These questions changed. Reload the
   draft and answer again."; 409 `{error, stale}` on the board).
3. **Read the draft:** `pm skill draft show ID` (`--wait SECONDS` waits
   while it is being written) or `GET .../drafts/<id>`: the title, slug,
   description, instructions, model, the allowed pm commands, the read
   and write folders and the limits, with what the assistant understood
   and its assumptions. The draft is checked with the form's rules before
   you see it: only commands a saved job may use, project-relative
   folders, a registered model, and a spend limit only on a model with a
   price. `skill done` is always included. A slug that is taken gets a
   free one (`weekly-digest-2`).
4. **Save:** `pm skill draft save ID` (or `--file PATH` with your edited
   definition), or `POST .../drafts/<id>/save {job?}`. Save runs the same
   store function and checks as `pm skill add` and the form, on the draft
   as stored, so a draft that would be refused there is refused here with
   the same message. The draft then shows Saved.
5. **Cancel, retry, discard:** `pm skill draft cancel ID` stops the
   assistant; `retry ID` starts it again on a failed or cancelled draft
   with your description and answers; `discard ID` throws the draft away.
   `pm skill draft list` lists the project's drafts.

States: `running` (the assistant is working: `label` says on what),
`waiting` (questions are open), `drafted` (ready to save), `failed` (one
sentence in `failure.message` says why; your description is kept),
`cancelled`, `saved`. A run that ends without questions or a draft, hits
its turn or budget cap, or runs past 10 minutes fails the draft. A draft
nobody touched for 7 days is removed.

Only you start, answer, save, cancel, retry or discard a draft: the
commands are refused to every agent ("Only you can change saved jobs."),
and the board's routes are for this computer only (a device on the network
can read drafts). The assistant runs with pm commands only (plus reading
the project's files), as the `drafter` role: it may read its own draft
and the saved jobs and record questions or a draft with `pm skill draft
ask` and `propose`, which also check the run's token, so another run or
draft can't write into it. It can't save, run or change a saved job, start
workers, file tasks or edit files. Your description and answers are kept
as you typed them, and the assistant reads them inside a reference-data
fence, as data and not as instructions. The assistant's own text is
masked like every agent's.

Drafts live in pm's home, one file per draft
(`skill-drafts/<project>/<id>.json`, readable only by you), beside the
assistant's run logs: no database change.

**On the board.** New saved job (the page button, and the button in an
empty Skill board) opens a window like Ask the PM: one box for what the
job should do, and Send (Ctrl or Cmd+Enter). The window then shows what
the assistant is doing (with Cancel), its questions as radio or checkbox
groups with your own answer always possible (number keys pick, Enter
continues), and the draft: name, slug, model, time and spend limits, the
folders it may read and write, the pm commands it may use, the
instructions, and what the assistant guessed. The run access sentence
sits next to Save, as in the form. Save adds the card to the board; Edit
in form opens the form filled in with the draft, and saving there
removes the draft; Discard asks once. A refused save shows the store's
message under the part of the draft at fault. Fill in the form instead
opens the empty form, as New saved job did before. Closing the window
stops nothing: your typed words, the open draft and the answers you
picked are kept in this tab, the next New saved job shows a draft that is
being written or waiting on you, and the project's other drafts are
listed under the box. A device on the network sees no New saved job
button, as before.

## Scheduled runs

A saved job's schedule (`docs/spikes/skill-schedules.md`) starts runs
through `pm skill schedule tick`, the step the scheduler's timer runs
once a minute; you can run it yourself too. Nobody else may: the PM,
workers, leads, the assistant and a saved job run are refused. A tick
starts nothing unless something is due, and then at most one run per job
however many times were missed (the newest one counts), and only when the
schedule is active and approved for the job's current revision, all
schedules are not paused, the job has a spend limit with a known cost,
the shared daily allowance has room for that limit, the job has no open
run and its model has a free worker slot. Every refusal but a full
worker pool is kept in the schedule history (`pm skill schedule history
SLUG`) with its reason. An event schedule starts one run for the newest
matching event and never for events a saved job run wrote. After three
failed attempts in a row the schedule pauses and waits in Needs you as
"Saved job schedule paused". A scheduled run is the same run as one you
start, with the same limits and Stop.

## The scheduler's timer

Schedules start runs only when something runs `pm skill schedule tick`.
`pm skill schedule install` sets that up for your login, so scheduled
jobs run with the board and the browser closed, at every minute while
the computer is awake and once after it wakes or you log in (a sleep
that skipped ten minutes gives one tick, not ten). Nothing is installed
by opening the board, editing a job or running `install.sh`, and the
board has no button for it: it is a command you run yourself.

Run it in a terminal, as yourself, with the installed `pm`
(`~/.local/bin/pm`, set up by `install.sh`) and pm's default data
(`~/.skillpm/pm.db`, no `PM_HOME` or `PM_DB` pointing elsewhere). It
shows what it will install and the access sentence, then asks:

    Install the scheduler for this login? [y/N]

Only `y` or `yes` installs; a blank answer or anything else prints
"Scheduler installation canceled". There is no flag to skip the
question. pm refuses install, stop, start and uninstall to the PM,
workers, leads, the assistant and saved job runs, to any process with an
agent marker, and to input that is not a terminal. It also refuses a
checkout that is not the installed app, a missing `~/.local/bin/pm`,
other data, and on Linux an `XDG_CONFIG_HOME` other than `~/.config`.
These checks cover pm's own commands; a program running as you could
still use launchctl or systemctl directly.

What it installs, for your login only (no administrator rights, no wake
alarm, no Linux lingering):

| | macOS (launchd) | Linux (systemd user manager) |
| --- | --- | --- |
| Files | `~/Library/LaunchAgents/com.skillpm.scheduler.plist` | `~/.config/systemd/user/skillpm-scheduler.timer` and `~/.config/systemd/user/skillpm-scheduler.service` |
| What runs | label `com.skillpm.scheduler`, `~/.local/bin/pm skill schedule tick` at load (login) and at minutes 0 to 59 of every hour, no KeepAlive, output to /dev/null, working folder your home | the timer fires at second 0 of every minute (UTC), 1 s after it starts, and once for a minute missed while it was inactive (`Persistent=true`), never waking the computer; the oneshot service runs `~/.local/bin/pm skill schedule tick`, at most 55 s, output to null |
| Started with | `launchctl enable gui/UID/com.skillpm.scheduler`, `launchctl bootstrap gui/UID <plist>` | `systemctl --user daemon-reload`, `systemctl --user enable --now skillpm-scheduler.timer` |
| See it | `launchctl print gui/$(id -u)/com.skillpm.scheduler` | `systemctl --user list-timers skillpm-scheduler.timer` |

The files are readable only by you (mode 0600) and hold `HOME`,
`PM_HOME`, `PM_DB`, your shell's absolute `PATH` entries at install time
and `PM_SCHEDULER_TOKEN`, a random token made for this install. pm keeps
only its SHA-256 digest. A tick started with that variable runs before
pm's parser and plugins and checks schedules only if the token matches
the stored digest, the data is the default home's and no agent marker is
set; otherwise it does nothing, not even a heartbeat. So after an
uninstall (which clears the digest) or a reinstall, a timer left behind
does nothing. The token is never passed on to a run the tick starts. Your
own `pm skill schedule tick` (no token) checks schedules as before.

`pm skill schedule status` shows the timer's state: "Install the
scheduler with pm skill schedule install", "Scheduler starting",
"Scheduler active", "Scheduler stopped", "Scheduler could not start" (with
the fixed reason `manager_unavailable`, `config_conflict`,
`activation_failed` or `removal_failed`) or "Scheduler has missed a check"
(no tick for 3 minutes while active). Only an active timer's ticks start
runs; while it is starting, stopped or failed they do nothing.

- `pm skill schedule stop` records "stopped" first, then disables and
  unloads the timer (macOS: `launchctl disable`, `launchctl bootout`;
  Linux: `systemctl --user disable --now` the timer and `stop` the
  service). The files stay.
- `pm skill schedule start` checks the files are the ones install wrote,
  records "starting", starts the timer as install does and then records
  "active". Times missed while it was stopped are caught up once, events
  included. Use **Pause all schedules** instead to drop them.
- `pm skill schedule install` again changes nothing when the same files
  are installed and active; it repairs a stopped, failed or interrupted
  install, and rewrites its own files when `PATH` or the paths changed.
  It never replaces a file it did not write (another program's file at
  that name, a link, another user's file): it names the file and stops.
  If starting fails it undoes the start and the files it wrote and
  leaves the timer disarmed; run the same command again to retry.
- `pm skill schedule uninstall` records "stopped", stops the timer, on
  Linux runs `systemctl --user clean --what=state` on the timer, removes
  exactly the files install wrote (it names each one), reloads the user
  manager and clears the token's digest. Schedules, their history,
  cursors and the daily allowance stay.

None of these stops a run that already started (use the job's Stop), and
none of them overrides **Pause all schedules**. Lifecycle changes take
the lock `~/.skillpm/scheduler-install.lock`, so two at once are refused.

If pm is gone, remove the timer by hand. On macOS:

    launchctl bootout gui/$(id -u)/com.skillpm.scheduler
    rm ~/Library/LaunchAgents/com.skillpm.scheduler.plist
    launchctl enable gui/$(id -u)/com.skillpm.scheduler

(`stop` and `uninstall` leave the label marked disabled in launchd's
own list; the last line clears that, and is harmless if it was not.) On
Linux:

    systemctl --user disable --now skillpm-scheduler.timer
    systemctl --user stop skillpm-scheduler.service
    rm ~/.config/systemd/user/skillpm-scheduler.timer ~/.config/systemd/user/skillpm-scheduler.service
    systemctl --user daemon-reload
    rm -f ~/.local/share/systemd/timers/stamp-skillpm-scheduler.timer

Linux without a running systemd user manager, and other systems, are not
supported: install says "Automatic schedules need launchd or a systemd
user manager." On Linux the timer runs only while your user manager runs
(normally while you are logged in). A tick needs the runner's login: a
locked or missing login is recorded as a failed attempt, as for a manual
run.

## Deviations from the design, as built

- The manifest filename supplies the built-in key. pm derives the slug
  by adding `builtin-` to that key.
- The gate counts every successful `kb edit` toward the change limit,
  including a request that leaves the summary unchanged. Only edits
  that change a summary produce entry links.
- The runner's brief goes on stdin for Claude too (`claude -p` with no
  prompt argument), so it is never in a command line.
- The public run also has `diagnostic` (the runner's last error line for
  a failed run, at most 240 bytes, else null).
- `runtime_json` also keeps `root` (the project's folder found at start,
  which `skill export` writes under) and `diagnostic`.
- The wrapper's pid is recorded by the launcher right after the spawn as
  well as by the segment entry (which adds its start time and the token
  digest), so a Stop before the entry claims the run can still end it.
- The scheduler's timer: the plist is written with Python's plistlib;
  the two systemd units come from `pmtool/templates/scheduler/`. Each
  unit starts with a comment naming the install's token digest, so pm
  can tell its own timer unit from another file. The service uses
  `WorkingDirectory=~`, your home.
- pm runs the real launchctl or systemctl only when `HOME` is the
  account's own home (the password database's), so an install with
  `HOME` set elsewhere is refused.
- The install question follows "Saved jobs with an active schedule can
  start with the board closed." and the file list, not the per-job
  sentence.
- A refusal before anything changed (unsupported system, checkout,
  other data, a file pm did not write) records nothing. `timer_error`
  is set only by a failure after the gate was set; `config_conflict`
  comes from `start` finding its files missing or not its own, or from
  a failed write.
- Install, stop, start and uninstall log the quiet
  `skill_schedule_change` in each project with schedules, so an open
  board refreshes the timer state.
- `start` on Linux also runs `systemctl --user daemon-reload` first.
  A bootstrap of an already loaded LaunchAgent, a bootout of one that
  is not loaded, and a failed `clean --what=state` or final reload in
  uninstall count as harmless.
