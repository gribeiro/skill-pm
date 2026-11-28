# QA Sprint 14: CLI: planner mode edge cases, sprint delete, README split, CLI leftovers (qa-s14-cli)

- Main tested: `8606b5e` (Merge squad/qa into main; contains
  request-planner-mode `24d7bd5`, leftovers-s13 `92ddf3f`, board-fixes-s13
  `7f4ccb3`, leftovers-s14 `ebb17f8`, readme-split-humans-agents `5a08ea7`).
  Branch `pm/qa-s14-cli` from `squad/qa` (= `8606b5e` + qa-s14-tidy); only QA
  files changed. Main moved on to `421ba0d` (leftovers-s15, kb) while this
  ran; the code paths of the three bugs below are unchanged there
  (`git log 8606b5e..main` on `request_goal.py`, `request_cli.py`,
  `assistant.py`, `requests.js`: only `dca4978`, the next line after an
  Undo whose sprint stays).
- How: every check runs the worktree's `bin/pm` in a subprocess with a
  throwaway `PM_DB`, `PM_HOME`, `HOME` and git repo (the tests/qa `S10Case`
  fixture). Servers are `pm serve --port 0` on that DB, never 8765 or the
  real DB; board-API calls (the request card, Inbox, Undo, `DELETE
  /api/sprints/...`) go to that QA-only server with its own page token. The
  request assistant is `tests/fake_assistant.py` behind a `claude` name;
  `scripts/qa/s14_fake_goal.py` is a QA fake that records whatever result
  it is told to (malformed JSON, an empty goal title, a task filed before
  the goal). Activity-feed sentences come from the real feed.js /
  feed-rows.js / requests.js in Node on `/api/events`.
- New: `tests/qa/test_cli_sprint14.py`, helpers `scripts/qa/s14_cli_lib.py`,
  `scripts/qa/s14_fake_goal.py`, the exploratory `scripts/qa/s14_cli_probe.py`
  (prints what pm says; `python3 scripts/qa/s14_cli_probe.py Probe.<name>`).
- `pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s14-cli`
  (scripts/check.sh): PASS (compile, changelog, logo, tests, smoke), 382 s.

## Module result

`python3 scripts/qa/run_modules.py OUTDIR test_cli_sprint14.py`: 53 tests,
OK, expected failures 3 (the three bugs below), 929 s (the machine was
shared with the other QA workers; an earlier, quieter run took 350 s). The
slowest class is `Python39` (product tests under `/usr/bin/python3`).

## Pass/fail per delivered task

| Task | Result | Notes |
| --- | --- | --- |
| request-planner-mode | **FAIL** (P1 + 2 x P2 filed; done definition holds) | Main case passes as written (below). Bugs: qa-bug-goal-plan-takes-other-requests-tasks (P1), qa-bug-goal-close-sprint-no-tasks (P2), qa-bug-goal-withdraw-wording (P2). |
| leftovers-planner-mode | PASS | (1) `pm sprint delete` exists, and Undo after a plan deletes the empty sprint made for it; (2) the Inbox item of a planned goal carries `sprint` for its Open sprint link (the link itself is the board's, qa-s14-board); (3) the server refuses a goal while a task the request's assistant filed (`PM_REQUEST`, `source: request:N`) is still there, through a real fake-assistant run and by hand. |
| leftovers-s14 / pm sprint delete | PASS | Every case below. |
| leftovers-s14 / argparse-errors-echo-values | PASS | 8 extra usage-error shapes, text and `--json`, Python 3.15 and `/usr/bin/python3` (3.9). Limit seen: `--pasword hunter2` (a misspelt name with a low-entropy value) is shown, as designed. |
| readme-split-humans-agents | PASS | README.md 95 lines, no tables, links README_AGENTS.md on line 5; every `README_AGENTS.md#anchor` resolves; all 77 commands of SKILL.md's CLI table (`pm <word> [<word>]`, the cells' `\|` read as text) and the planner-mode commands (`pm request close/ack/reply/show/list/result`, `pm sprint delete`) are in README_AGENTS.md. |
| leftovers-s13 / leftovers-cli-fixes-s12 | PASS | (1) `pm qa plan` lists a reopened duplicate and leaves out a done one; (2) a `--no-assistant` result (tasks, answer, goal) is worded "Result filed ..." / "handed to the PM to plan", never "closed"; (3) settings-milestones.js's comment lists `/move`. |
| leftovers-s13 / python-39-planted-keys-test | PASS | `test_text_mask.TestAgentPaths.test_planted_keys_are_found_nowhere`, `test_leftovers_s13.Python39`, `.CommentAddWithAuthorFirst` and `test_usage_mask` pass under `/usr/bin/python3` (3.9); the planner-mode and sprint-delete commands run there too. README says "Python 3.9 or newer". |
| qa-bug-status-counts-done-duplicates (re-test) | PASS | Head line "2 done (1 closed as duplicate)" (singular), `duplicates` in `--json`, `pm status --all` and `--sprint` of a closed sprint; README_AGENTS.md names the lane rule. |
| burnup-duplicate-reopened-after-close (re-test) | PASS | By its own steps: after `g` is reopened the closed sprint's burn-up says completed 1 (the retro's done), scope 6. |

## request-planner-mode: the done definition, step by step

With `tests/fake_assistant.py` as `claude` on a temp DB (`PlannerMainCase`):

- `pm request add "Make the board work offline [goal]"` ends with phase
  `done`, status `new`, label "Handed to the PM to plan", a goal (title,
  outcome, 3 outline items, 1 constraint) and no tasks (none in `pm task
  list` either).
- `pm status --json`: `requests_waiting_on_pm` lists it with reason "goal to
  plan as a sprint, not acknowledged" and the goal; `goals_to_plan` has it
  with `acknowledged: false`. Text: "Goals to plan as a sprint: #1 ...".
  After `pm request ack` it leaves `requests_waiting_on_pm` and stays in
  `goals_to_plan` as `acknowledged: true` ("(acknowledged)" in the text).
- SKILL.md *Plan a goal request* steps 1-5 (ack, `pm sprint add` with the
  goal title as goal, three `pm task add --sprint --label from-user --dep`,
  reply, `pm request close --status planned --sprint`): `pm sprint list`
  shows the new planned sprint with 3 tasks while `Now` stays active; `pm
  request show --json` has `plan.sprint`, `plan.task_slugs` (in filing
  order), `new_sprint: true`; the request leaves `goals_to_plan`.
- The board's request card data (`/api/requests` of our own server) names
  the sprint and lists the tasks with `exists` and `sprint`; the Inbox item
  has `sprint` and "Planned as a sprint: ..."; the Activity feed has one
  "handed to the PM to plan" row and one "Request 1 planned as sprint
  Offline: 2 tasks" row, no "closed as" row.
- An ordinary small request still files one backlog task in the active
  sprint, labelled from-user, with no goal and no plan.

## Edge cases checked (pass unless a bug is named)

- Goal results (`pm request result`, 21 refused shapes, 8 accepted): a
  string, list, `false`, `0` or `[]` goal is refused ("goal must be an
  object"); `{}`, `null` and `""` mean no goal (then "understood is
  missing"); empty, blank or non-string title; title of 121 characters
  (120 is accepted); outline of 16 items, a non-string item, an object, an
  item over 300 characters; 11 constraints; outcome over 1000; an unknown
  field; tasks with a goal. A refused result leaves no result message and
  the request as it was. Accepted: whitespace collapsed, a string outline
  becomes a list, empty outline items dropped, `null` parts become empty,
  `understood` made from the title. A goal with instructions or an answer
  is defined, not refused: it waits as a goal ("goal to plan as a sprint,
  instruction for the PM").
- A very long (120-character) title in `pm status`, `pm request list` and
  as a sprint goal: shown in full.
- A key in every goal field (title, outcome, outline, constraints) is masked
  in `pm request show/list`, `pm status`, `pm log`, `/api/requests`,
  `/api/events`, `/api/inbox` and the DB rows (request_messages, events).
- The assistant records a malformed goal (`scripts/qa/s14_fake_goal.py`):
  an empty title, empty output, not JSON, `[]`, a string goal, non-string
  outline items: each `pm request result` is refused, the run ends
  `failed` ("no usable answer"), waits on the PM, can be retried and is not
  in `goals_to_plan`. A nudged run that then records a good goal ends as a
  goal. A task filed and then a goal: refused on the server ("you filed
  sneaky for this request"); the stray task stays unlinked in
  `from_user_unstarted`.
- `[goalbare]` (empty outline): no outline lines; `[goalboth]` and
  `[goalhidden]` end as a goal with no task left.
- `pm request close`: an unknown sprint ("add it first with pm sprint add"),
  a closed sprint, `--sprint` with `declined`/`answered`, an empty or blank
  name: refused both ways, nothing recorded. Only tasks filed since the
  request are linked (an older task in the same sprint and a task in
  another sprint are not); an existing sprint is "existing" (`new_sprint:
  false`). `--task`: in the given order, repeats once, a task in another
  sprint refused ("task 'other' is in Now, not G"), an unknown one refused,
  a task filed before the request accepted when named. The active sprint is
  accepted (SKILL.md keeps that for urgent goals). Closing twice: the
  latest plan wins, `task_slugs` keep both plans' tasks, a plain close
  after it keeps the plan. Declined before and after planning: out of
  `goals_to_plan` and waiting, tasks left where they are. `--sprint` on an
  ordinary request records a plan too (defined). Old requests without a
  goal load with `goal`/`plan` null.
- **qa-bug-goal-close-sprint-no-tasks (P2):** a sprint with none of the
  goal's tasks is accepted: "closed request #1 as planned: sprint Empty, no
  tasks", label "Planned as sprint Empty", and the goal leaves
  `goals_to_plan`, so it is never planned.
- Undo (board API on our server): before the PM wrote, the goal is
  withdrawn (declined, "Withdrawn", not waiting, not in `goals_to_plan`);
  after an ack it stays open with "the user withdrew the goal" and the PM
  closes it declined (SKILL.md step 6). After the plan, Undo drops the
  untouched tasks, deletes the empty sprint made for it (`sprint_deleted`,
  a `sprint_delete` event with `plans: [1]`, "(sprint deleted, made for
  this request)"), and the request waits again ("the user undid filed
  tasks"); a sprint that existed before stays; a started task is kept and
  so is its sprint.
- **qa-bug-goal-withdraw-wording (P2):** withdrawn before the PM wrote, the
  next line is the answer text "The PM sees it on its next check too. Ask
  something else if you need more." (`WITHDRAWN_NEXT` is only used once the
  PM replied) and the feed reads "You undid the tasks of request 1" and
  "Request 1 closed".
- **qa-bug-goal-plan-takes-other-requests-tasks (P1):** two goals planned
  into one sprint (SKILL.md step 2 allows an existing planned sprint): the
  second close links the first goal's tasks too ([a1, a2, b1]), and Undo on
  the second request drops a1 and a2; request 1 still says "Planned as
  sprint X" with both tasks "(dropped)" and nothing waits on the PM.
  `--task` avoids it.

## pm sprint delete

Pass: an empty planned sprint (text "deleted sprint E", `--json` `{sprint,
goal, plans}`, name trimmed), one in a milestone (the milestone keeps its
other sprints), the name reusable afterwards, a `sprint_delete` event
`{sprint, goal, position, plans}` with the sprint's earlier events kept and
`pm log` showing it. Refused both ways, nothing changed: closed, active,
with a task, with only an archived task ("archived ones count"), with a
sprint update, unknown, empty name, wrong case. Tasks moved out first: then
it goes and the task keeps its history. A sprint a goal was planned into:
refused naming the request ("use --force"); `--force` deletes it, the plan
shows "sprint deleted", and a new sprint with the old name is named by the
plan again. API on our server: 404 unknown, 400 with tasks, 409 planned
into, 403 without the page token, 200, `?force=1`.

## Not done / notes

- The board side of these (the request card's rendering, the Inbox's Open
  sprint link, the strip's "Delete sprint", the sprint_delete feed row in
  sprint-delete.js) is qa-s14-board's; here only the data they read.
- `next` is empty for every closed request (`assistant.NEXT` has no
  `closed` entry), goals included ("next: " with nothing after it in `pm
  request show`). Older than planner mode; not filed.
- `goals_to_plan[].since` is the request's `updated`, so an ack moves it.
- Triage #63: SKILL.md step 6 still says the sprint made for a declined
  goal "stays, so close or reuse it" (it can be deleted now), and its CLI
  table has no `pm sprint delete` or `pm request` rows.
