# Insights findings

`pm insights` and `GET /api/insights/findings` (code: `pmtool/findings.py`)
turn the project's history into a short list of findings a person can act
on. They replaced the statistics of the old Insights page (cycle time per
sprint, tasks done, first-pass rate, runs by model, slowest tasks, the
breakdown table), which went with it, as did `GET /api/insights`
(insights-page-2; `pm stats --by` keeps those numbers). The page's
findings section, under the analyst's insights, renders exactly what this
returns, claim and detail joined as `sentence` joins them.

A finding is one plain sentence that says what happened, with the evidence
behind it (task slugs, a knowledge base entry, triage items, requests,
squads, counts) and one suggested action. "Cycle time averaged 47 minutes"
is a statistic and is never returned. If nothing stands out, nothing is
returned.

The analyst's conclusions above the findings (the second design,
[design/insights-2.md](design/insights-2.md)) have their own store and
contract: [insights-store.md](insights-store.md) (`pm insights
runs|show|history|add|say|done|fail`, `GET /api/insights/<project>/...`).
`pm insights` alone, as below, is unchanged.

## The payload

```
{project, generated, window: {kind, sprints, since, label, phrase},
 questions: [{id, title, findings: [...]}],
 findings: [...], more: {question: n}, notes: [{question, text}]}
```

- `questions` holds only the questions with something to say, in a fixed
  order: `wrong` "What keeps going wrong", `stuck` "Where the work gets
  stuck", `cost` "What it cost". An empty list means the page should say
  so in one line (`pm insights` prints "Nothing stands out in ...").
- `findings` is the same findings in one ranked list.
- `more` says how many findings the cap of 5 per question left out, by
  question, for the questions where it left some out (`{"wrong": 3}`;
  `{}` when nothing was cut), so the page and the analyst can tell the
  list is not everything. `pm insights` prints `3 more not shown: pm
  insights --all lists them.` under that question.
- `pm insights --all` (`?all=1` on the route) lifts the cap: every
  finding, in the same order and shapes, ranked from 1 as usual, with
  `more` always `{}`. It is for the AI analyst, which reads all of them;
  the page keeps the cap. The first 5 of each question are the capped
  list's findings, so a recurring problem ranked sixth or lower is in
  `--all` and only counted in `more` without it.
- `notes` says what could not be looked at, such as too little history or
  the knowledge base being off: `{question, text}`, where `question` is the
  one it is about (`wrong`, `stuck` or `cost`), so the page can put it with
  that question. They are not findings. `pm insights` prints each as
  `note: TEXT`.

A finding:

```
{id, kind, question, sentence, claim, detail, severity, rank, score,
 evidence: {tasks: [slug], kb: [entry slug], triage: [item id],
            requests: [request id], squads: [name], sprints: [name],
            counts: {...}, trail: {kind, ...}},
 action: {kind: "file_task", label: "File a task", title, detail, labels,
          priority}
       | {kind: "ask_pm", label: "Ask the PM", question},
 followup: null | {kind: "task", ...} | {kind: "request", ...}}
```

- `id` is `<kind>:<subject>` and stays the same from one call to the next
  while the finding holds, so the page can keep its state (for example,
  "dismissed") by id.
- `severity`: `high` is wrong or waiting now (an open P0 bug, a fix that
  failed, a task waiting on you, a request the PM has not picked up, a
  squad with work in progress and no lead). `medium` is a pattern worth a
  look. `low` is history worth knowing (it was fixed, it was done).
- Ranking: question order, then severity, then `score`, a measure each
  kind defines (number of bugs, how many times the usual, ...). `rank`
  numbers the result from 1. There are at most 5 findings per question
  unless `--all` (above).
- `claim` and `detail` are the sentence's two halves: `sentence` is
  `claim + "; " + detail`, or `claim + "."` when `detail` is empty (a
  squad's cost, a lead that stopped with nothing left in progress). The
  claim never ends in punctuation; a detail ends with a full stop. The
  page sets the claim apart without splitting text itself.
- Every key of `evidence` is always present. Lists may be empty.
  `evidence.tasks` is what the page links, most relevant first (below). A
  task slug can be one whose task was deleted since (knowledge base links
  are not checked).
- `action` is always set. `file_task` carries a title, detail and labels
  to prefill the new-task form. `ask_pm` carries a question to prefill
  "Ask the PM".

## The kinds

| kind | question | when | example sentence | action |
|---|---|---|---|---|
| `bug_area` | wrong | 2 or more QA bugs filed in the window share an area (below) | QA found 3 bugs labelled security in the last 3 sprints; 2 are still open: b1 and b3. | file a task to look for one cause (open bugs), or to add tests (all fixed) |
| `came_back` | wrong | a knowledge base problem with an attempt or outcome in the window whose latest attempt failed or only partly worked (with more than one attempt), or with a failed attempt, or with 3 or more attempts | The problem "Secret masking keeps slipping" has needed 7 attempts (3 failed, 2 mixed, 2 worked); the latest, on 27 Nov, failed: "Rewrite the scanner per field". | file a task for a lasting fix; ask the PM whether it holds if the latest worked |
| `flaky_test` | wrong | a test seen flaky more than once, last seen in the window, still open in triage, still an open task, or seen again after its task was done | The test tests.test_serve.T.test_port has flaked 4 times, last on 28 Nov; it is in triage, not a task yet. | file a task (in triage, or back after a fix); ask the PM to schedule its task |
| `sent_back` | wrong | a task with at least three runs and a failed or abandoned closure, with a later run started in the window | The task header-overflow needed 4 worker runs (3 failed); the last reason it was sent back: "Tests fail at 390 px". | ask the PM what keeps it from passing, or whether its brief should change |
| `rework_rate` | wrong | a sprint in the window whose share of tasks with a failed or abandoned run stands out against earlier sprints, by at least 2 tasks | In Sprint 24, 6 of 10 tasks had a failed or abandoned run, against about 2 in 10 in a usual sprint; they were a, b, c, d and 2 more. | ask the PM |
| `stuck_task` | stuck | open tasks whose time in progress, in review or blocked stands out against every finished stretch in that status, grouped by who they wait on | The task export-pdf has been in review for 2 days, waiting on you; a task usually spends about 1 hour in review. | ask the PM |
| `stuck_request` | stuck | requests waiting on the PM (the rule of `request_waiting.py`) for longer than the PM's earlier replies took | Request #12 ("Add a dark mode to the export page") has waited 6 hours for the PM; the PM usually replies within 12 minutes. | ask the PM |
| `lead_stopped` | stuck | a squad lead that stopped before its work was done (ended early, the turn or budget cap, an error) twice or more in the window, or once with tasks still in progress and no lead running now | The qa squad's lead ended early twice in Sprint 24; 2 tasks are in progress with no lead running now: qa-s24 and qa-fix. | ask the PM to resume (stuck now); file a task to find out why |
| `sprint_time`, `sprint_money` | cost | a sprint in the window whose worker-run time or money stands out against the earlier sprints | Sprint 24 has used 31 hours of worker time so far, against about 9 hours in a usual sprint; a, b and c took 12 hours of it. | ask the PM |
| `squad_time`, `squad_money` | cost | a squad whose time or money in a sprint stands out against its own earlier sprints, when the sprint as a whole did not already say it | The ui squad has used 3 hours of worker time in Sprint 24 so far, against about 1 hour in its usual sprint. | ask the PM |

The thresholds above that are counts, not comparisons ("2 or more bugs", "3
or more runs", "more than once", "twice or more") follow from the
question. One bug, one rework or one flake can happen to any task. The
second one is a pattern.

### Most relevant first

`evidence.tasks`, per kind: `came_back`, the attempts' tasks newest first,
then the entry's linked tasks; `bug_area`, the open bugs by priority
(newest first within one), then the fixed ones, newest first;
`flaky_test`, its open tasks, then the done ones, the latest fix first
(`triage`: newest first); `rework_rate`, the tasks with the most runs
first; `stuck_task` and `stuck_request`, the longest wait first; costs,
the tasks that took most. The page shows the first 3.

### The trail

`evidence.trail` is the evidence in order, for the small drawing beside a
finding (the design note's "trace"). It is additive: the page can ignore
it, and nothing else depends on it. Timestamps are ISO, as everywhere.

| kind | trail |
|---|---|
| `came_back` | `{kind: "attempts", items: [{seq, at, outcome, outcome_at, task}]}`, every attempt oldest first; `outcome` is `worked`, `failed`, `mixed`, `unknown` or `pending` (no outcome yet); `at` is when the attempt was recorded |
| `flaky_test` | `{kind: "sightings", items: [ts], seen, fixed: {at, task} \| null, from, to}`: the sightings whose time is recorded, oldest first; `seen` is the count (it can be more than the items: see below); `fixed` is the latest done task for the test; `from` is the window's start (or the first sighting), `to` now |
| `bug_area` | `{kind: "bugs", items: [{slug, open, priority, created, done}]}`, in filing order; `done` is when it was last moved to done |
| `sent_back` | `{kind: "runs", items: [{run, started, finished, outcome}]}`, oldest first; `outcome` is the run's (`ok`, `failed`, `abandoned`), `running` while open |
| `rework_rate` | `{kind: "tasks", items: [{slug, runs, reworked}]}`, every task of the sprint that ran, in filing order |
| `lead_stopped` | `{kind: "stops", items: [{at, reason}]}`, the stops in the window, oldest first; `reason` is the event's `stop_reason` |
| `stuck_task`, `stuck_request` | `{kind: "wait", now, usual, on}` in seconds; `on` is `you`, `pm` or `squad:<name>` |
| `sprint_*`, `squad_*` | `{kind: "amount", now, usual, unit}`; `unit` is `seconds` or `usd` |

The mock (`docs/design/mocks/insights/data.js`) drew today's attempts in
an order it made up, because the payload had none; this is the real
order. Its `sightings` items are dates, its `stops` items are dates and
its `runs` items are bare outcomes; here they carry the time and, for
stops and runs, the reason and run number, as the design note's section
8 asks.

### After acting: `followup`

A task filed from a finding records the finding's id on its `task_add`
event as `insight` (`pm task add --insight ID`, or `insight` in `POST
/api/tasks`), and a request asking the PM about one does the same on its
`request_add` event (`pm request add --insight ID`, `insight` in `POST
/api/requests`). The id is checked: `<kind>:<subject>` with a known kind,
one line, at most 300 characters; a bad one is refused (400 with `field:
"insight"` from the API). No column and no migration.

It is a key of its own, not the event's `source` as the design note
proposed: the board's tasks keep `source: "local-board"`, which the Inbox
uses to leave out what you did yourself, and a request assistant's tasks
keep `source: "request:<id>"`.

`followup` is the newest of them (by event), or null:

```
{kind: "task", slug, status, created, done}
{kind: "request", id, status: "waiting" | "answered" | "closed",
 created, replied, reply}
```

- A task: its status now; `created` is when it was filed; `done` is when
  it was last moved to done (null while it is not done). A done task with
  the finding still showing is the page's "File another task".
- A request: `waiting` until the PM replies (also while its assistant
  works on it, or after you wrote again); `answered` once the PM's reply
  is the newest word; `closed` when it was closed or withdrawn without a
  reply. `replied` is the PM's latest reply (`pm request reply` or `ack`;
  a close note does not count), `reply` the request's reply text, masked
  again as request text is shown, its first 240 characters.
- A deleted task or request drops out; an older follow-up then shows.
- `pm insights` prints it under the finding: `filed: SLUG, backlog`,
  `filed: SLUG, done on 28 Nov`, `asked: request #52, waiting for a
  reply`, `asked: request #49, answered on 28 Nov` or `asked: request #49,
  closed with no reply`.

### The window pref

The rebuilt page keeps its window in the global pref `board.insights` as
`{window}` (`sprint`, a number of sprints or `all`, as `window=` takes
it). The engine does not read the pref: `pm insights` and the API default
to 3 sprints whatever the page last chose.

## When something stands out

Cost, time, waits and the rework rate are compared with the project's own
history, never with a fixed limit:

- History is the earlier values of the same thing. For a sprint, it is
  every sprint that started before it. For a squad, it is that squad's
  earlier sprints. For a wait, it is every finished stretch in that
  status (all tasks, all time). For a request, it is every earlier wait
  for a PM reply.
- A value stands out when it is above the upper Tukey fence of that
  history, q3 + 1.5 x IQR. This is the usual rule for outliers, and it
  needs no tuning per project. Times and money are skewed (most tasks are
  quick, a few take days), so for them the fence is worked out on a log
  scale. They must also be at least twice the median: a history that
  barely varies has a fence just above its median, and "8% more than
  usual" is not worth a sentence. A rate (the rework share) is compared
  as it is, and must be at least 2 tasks more than the usual share would
  give.
- With fewer than 5 earlier values (`MIN_HISTORY`), nothing is compared.
  The finding is left out and a note says why.
- For time and money, an earlier value is an earlier started sprint that
  recorded some: worker-run time, or a cost (squad leads, the request
  assistant). A sprint with none is not a value (the scale is a log
  scale). Every sprint of the window is judged against the sprints before
  it, so with `--window all` the first 5 sprints can never be compared,
  and money recorded only in recent sprints leaves every older one
  uncompared. The note names the sprints and the measure: "Too little
  history to compare money in Sprint 16 to Sprint 18: fewer than 5 sprints
  before each of them recorded a cost." (both measures with the same
  sprints: "worker time and money", "any worker time or cost").
- The sentence gives the median as "usual", so the comparison can be
  checked by eye.
- An open sprint is counted until now ("so far"). It can only grow, so a
  sprint that already stands out is not a false alarm.

## Areas for QA bugs

A QA bug is a task labelled `qa` and `bug` that is not a parent (a parent
that groups bugs is not itself a bug) and was not closed as a duplicate.
Its area, in order:

1. its labels other than `qa`, `bug` and `from-user` (a bug counts under
   each one, as on the old page). Two labels that cover exactly the same
   bugs make one finding ("labelled board and header");
2. else its parent task, when the parent is not a QA task ("under the
   task masking");
3. else the tasks it is related to (`pm task relate`) that are not QA
   tasks.

A bug with none of these is counted in a note ("2 QA bugs have no label,
parent task or related task to group them by area."), so the PM knows to
label them.

What the data cannot support: the files a fix touched. `pm merge` records
the merge commit, not the files, and `pm review` records only how many
files changed. Grouping by files would mean running git for every bug on
every page load. That is too slow for the board, and it fails when a
branch is gone. Knowledge base attempts record `files`, but only when the
writer passes them. If files are wanted later, record them on the `merge`
event (an additive change to the event data, no migration).

## Time windows

`window` is `sprint` (the active sprint, else the last closed one), a
whole number N (the last N sprints that have started, the active one
included) or `all`. **The default is `3`**: one sprint is too short to
show anything coming back, and all time brings back problems solved long
ago. Planned sprints are never counted. With no sprint started yet, the
window is all time.

The window decides which history is talked about: bugs filed in it,
knowledge base attempts or outcomes in it, flakes last seen in it, runs
started in it, lead stops in it, and the sprints whose cost is compared.
History for comparisons is never cut by the window. A stuck task or
request is about now, whatever the window.

## Staying fast

`findings.load()` reads everything in one snapshot (`db.read_tx`) with a
fixed number of statements, whatever the size of the project (22 today):
the project, sprints, tasks (`db.list_tasks`, which batches deps,
sub-tasks and relations), squads, one read of the events it needs (status,
runs, squad stops, request messages; by `idx_events_kind`), the flaky
triage items and their task comments, requests and their messages (each
message's kind through `json_extract`, not its body), the knowledge base
switch, three knowledge base reads (entries, links, attempts with
their latest outcome), and the two follow-up reads (the `task_add` and
`request_add` events with an `insight`, joined to their task or request,
the request's reply with it). The rest is Python over those rows. The cap
of 5 per question is applied after the reads, so `--all` runs the same
statements (the test checks them word for word).
`tests/test_findings.py` counts the statements at two sizes and requires
them equal, as `tests/test_batch_reads.py` does. A 2,000-task project
takes about 0.2 s.

## What the data cannot say

- **Worker cost in money.** Worker runs record their time
  (`run_finish.seconds`) but not their cost. Money covers squad leads
  (`squad_exit`/`squad_stop` `cost_usd`) and the request assistant
  (`requests.cost_usd`) only. Worker cost is shown as time.
- **Who a task waited on in the past.** Owner changes are not replayed.
  A current wait is attributed by the task's owner and squad now, and the
  history it is compared with is by status only.
- **Why a lead ended early.** The stop event records the reason, not the
  tasks it left. "In progress with no lead" is the state now.
- **Every flaky sighting's time.** "Seen N times, last at T" keeps the
  count and the last time, not the times between. The trail has the
  times that are recorded (each item and task, and each "last at"), and
  `seen` the count.
- **Flaky counts across a fix.** A flaky task's "Seen N times" comment
  starts at 2 (its triage item was the first). Counts from items and tasks
  are added up with that in mind, but a sighting the PM did not file (run
  with `--no-triage`) is not counted.
- **Rework reasons.** The reason is the PM's verdict on a failed or
  abandoned run. A task moved back from review without a failed run gives
  no reason, and the sentence says none was written down.
