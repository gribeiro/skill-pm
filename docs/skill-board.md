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
  has a spend limit. Custom jobs get Read, Write, Edit, Glob, Grep and Bash;
  the ready-made jobs get Bash only.
- Codex: `codex exec --model ID --cd SCRATCH --sandbox danger-full-access
  --json --skip-git-repo-check -`, after `codex login status` (20 s).
- The brief goes on the runner's stdin from a private file that is removed
  once the runner has started. Its working folder is the run's private
  scratch folder `<PM_HOME>/skills/runs/<run>/<segment>/` (0700).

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
| Output | 64 MiB per segment, 16 KiB per line | Failed (`stream_limit`) |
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
answer, and `pm skill answer RUN --file PATH` takes `{ask_id,text}` too.
Your answer starts the second segment of the same run with the question,
your answer and what it already changed. An unanswered question expires
after 7 days.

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
