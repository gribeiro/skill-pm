# Insights findings

`pm insights` and `GET /api/insights/findings` (code: `pmtool/findings.py`)
turn the project's history into a short list of findings a person can act
on. They replace the statistics of the old Insights page (cycle time per
sprint, tasks done, first-pass rate, runs by model, slowest tasks, the
breakdown table), which stay served by `GET /api/insights` until the new
page lands. The page renders exactly what this returns.

A finding is one plain sentence that says what happened, with the evidence
behind it (task slugs, a knowledge base entry, triage items, requests,
squads, counts) and one suggested action. "Cycle time averaged 47 minutes"
is a statistic and is never returned. If nothing stands out, nothing is
returned.

## The payload

```
{project, generated, window: {kind, sprints, since, label, phrase},
 questions: [{id, title, findings: [...]}],
 findings: [...], notes: [...]}
```

- `questions` holds only the questions with something to say, in a fixed
  order: `wrong` "What keeps going wrong", `stuck` "Where the work gets
  stuck", `cost` "What it cost". An empty list means the page should say
  so in one line (`pm insights` prints "Nothing stands out in ...").
- `findings` is the same findings in one ranked list.
- `notes` says what could not be looked at, such as too little history or
  the knowledge base being off. They are not findings. The page can show
  them small or leave them out.

A finding:

```
{id, kind, question, sentence, severity, rank, score,
 evidence: {tasks: [slug], kb: [entry slug], triage: [item id],
            requests: [request id], squads: [name], sprints: [name],
            counts: {...}},
 action: {kind: "file_task", label: "File a task", title, detail, labels,
          priority}
       | {kind: "ask_pm", label: "Ask the PM", question}}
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
  numbers the result from 1. There are at most 5 findings per question.
- Every key of `evidence` is always present. Lists may be empty.
  `evidence.tasks` is what the page links. A task slug can be one whose
  task was deleted since (knowledge base links are not checked).
- `action` is always set. `file_task` carries a title, detail and labels
  to prefill the new-task form. `ask_pm` carries a question to prefill
  "Ask the PM".

## The kinds

| kind | question | when | example sentence | action |
|---|---|---|---|---|
| `bug_area` | wrong | 2 or more QA bugs filed in the window share an area (below) | QA found 3 bugs labelled security in the last 3 sprints; 2 are still open: b1 and b3. | file a task to look for one cause (open bugs), or to add tests (all fixed) |
| `came_back` | wrong | a knowledge base problem with an attempt or outcome in the window whose latest attempt failed or only partly worked (with more than one attempt), or with a failed attempt, or with 3 or more attempts | The problem "Secret masking keeps slipping" has needed 7 attempts (3 failed, 2 mixed, 2 worked); the latest, on 27 Nov, failed: "Rewrite the scanner per field". | file a task for a lasting fix; ask the PM whether it holds if the latest worked |
| `flaky_test` | wrong | a test seen flaky more than once, last seen in the window, still open in triage, still an open task, or seen again after its task was done | The test tests.test_serve.T.test_port has flaked 4 times, last on 28 Nov; it is in triage, not a task yet. | file a task (in triage, or back after a fix); ask the PM to schedule its task |
| `sent_back` | wrong | a task that needed 3 or more worker runs (sent back more than once), one of them started in the window | The task header-overflow needed 4 worker runs (3 failed); the last reason it was sent back: "Tests fail at 390 px". | ask the PM what keeps it from passing, or whether its brief should change |
| `rework_rate` | wrong | a sprint in the window whose share of tasks that needed more than one run stands out against earlier sprints, by at least 2 tasks | In Sprint 24, 6 of 10 tasks needed more than one worker run, against about 2 in 10 in a usual sprint: a, b, c, d and 2 more. | ask the PM |
| `stuck_task` | stuck | open tasks whose time in progress, in review or blocked stands out against every finished stretch in that status, grouped by who they wait on | The task export-pdf has been in review for 2 days, waiting on you; a task usually spends about 1 hour in review. | ask the PM |
| `stuck_request` | stuck | requests waiting on the PM (the rule of `request_waiting.py`) for longer than the PM's earlier replies took | Request #12 ("Add a dark mode to the export page") has waited 6 hours for the PM; the PM usually replies within 12 minutes. | ask the PM |
| `lead_stopped` | stuck | a squad lead that stopped before its work was done (ended early, the turn or budget cap, an error) twice or more in the window, or once with tasks still in progress and no lead running now | The qa squad's lead ended early twice in Sprint 24; 2 tasks are in progress with no lead running now: qa-s24 and qa-fix. | ask the PM to resume (stuck now); file a task to find out why |
| `sprint_time`, `sprint_money` | cost | a sprint in the window whose worker-run time or money stands out against the earlier sprints | Sprint 24 has used 31 hours of worker time so far, against about 9 hours in a usual sprint; a, b and c took 12 hours of it. | ask the PM |
| `squad_time`, `squad_money` | cost | a squad whose time or money in a sprint stands out against its own earlier sprints, when the sprint as a whole did not already say it | The ui squad has used 3 hours of worker time in Sprint 24 so far, against about 1 hour in its usual sprint. | ask the PM |

The thresholds above that are counts, not comparisons ("2 or more bugs", "3
or more runs", "more than once", "twice or more") follow from the
question. One bug, one rework or one flake can happen to any task. The
second one is a pattern.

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
  The finding is left out and a note says why ("Too little history to
  compare time and money: fewer than 5 earlier sprints.").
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
fixed number of statements, whatever the size of the project (20 today):
the project, sprints, tasks (`db.list_tasks`, which batches deps,
sub-tasks and relations), squads, one read of the events it needs (status,
runs, squad stops, request messages; by `idx_events_kind`), the flaky
triage items and their task comments, requests and their messages (each
message's kind through `json_extract`, not its body), the knowledge base
switch, and three knowledge base reads (entries, links, attempts with
their latest outcome). The rest is Python over those rows.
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
- **Flaky counts across a fix.** A flaky task's "Seen N times" comment
  starts at 2 (its triage item was the first). Counts from items and tasks
  are added up with that in mind, but a sighting the PM did not file (run
  with `--no-triage`) is not counted.
- **Rework reasons.** The reason is the PM's verdict on a failed or
  abandoned run. A task moved back from review without a failed run gives
  no reason, and the sentence says none was written down.
