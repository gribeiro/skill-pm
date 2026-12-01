# QA Sprint 19: the real squad-message run (squad-msg-real-run)

Task `squad-msg-real-run` (Sprint 19, roadmap goal 1, "Talk to a squad").
The run took place on 2026-11-29. This page was written on 2026-12-01
from the record, for `qa-bug-squad-msg-real-run-not-written-up`. Nobody
ran anything again to write it.

**Sources.** Only these:

- the task itself (its detail, notes and events, as `pm task show` gives
  them);
- its run list;
- the QA squad's message thread (`pm squad thread qa`);
- this repository (`git log`, [docs/squad-messages.md](../../squad-messages.md),
  [sprint-19.md](../sprint-19.md) and the other pages in this folder).

The PM exported them read-only on 2026-12-01. All times are UTC, as the
thread gives them. Where the record does not hold something, this page
says so. It does not estimate or fill it in.

## What the task asked for

From the task's detail: the PM launches a real squad on a small real
task. It sends the squad a message that changes what it should do, and
checks that the lead answers in the thread and the squad changes course.
Then it does the same with the lead stopped. It records what happened,
the cost, and every problem as a task. Done when: "the run is written up
in docs/qa/ and problems are filed".

## How it was run

No squad was launched for this task alone. The PM used the QA squad
(`qa`), whose lead was already running Sprint 18's QA pass
(`qa-sprint-18`). The task's run list holds no runs (0 runs, 0 s): no
worker ran it. The checks were the PM's messages in the QA squad's thread.
The task went from backlog straight to done on 2026-11-29 at 15:14:13
(events #4700 and #4701), with this note:

> Seen live with the QA lead: a message to a running lead answered in
> 59 s; a message to a stopped lead woke it and it answered in the
> thread (#20, #21, 2026-11-29), and the PM was nudged for each lead
> message (needs_pm.squads). Not seen live: a lead's question to the
> user (no lead asked one).

How a message reaches a lead is in
[docs/squad-messages.md](../../squad-messages.md), section 12: a running
lead sees new messages at the top of the `pm` commands it runs between
tasks (12.1); a stopped lead is woken with the messages in its resume
prompt (12.2); the PM is told of a lead's new messages through
`needs_pm`'s `squads` kind (12.7).

## Part 1: a message to a running lead

| Time | Who | What the thread shows |
| --- | --- | --- |
| 02:24:40 | PM, message #1 | A change of order: do part (1), the delivery of nudges, first, and start it with squad messages. Reply in one or two lines. The message says it is also the live check that a running lead reads its thread between tasks. |
| 02:25:39 | lead, message #2 | "Read (message 1, seen between tasks after planning)." The lead changes its plan: `qa-s18-nudges` runs first and alone, starting with the Sprint 19 squad messages; the other five QA sub-tasks start only after it lands. |
| 02:25:51 | PM, message #3 | The live check passed: the reply came 59 s after message #1, and it woke the PM 4 s later. The PM corrects one point: "first" means the nudges worker starts first, not that the others wait for it to land. |
| 02:36:18 | lead, message #4 | "Understood": it starts `guard-server` and `roadmap` alongside the nudges worker (3 workers at most), then the others as slots free. |
| 03:11:13 | lead, message #5 | Nudges and guard-server are both merged into `squad/qa`. |

**Result: seen.** The lead read the message between tasks, answered in
the thread 59 s later, and changed what the squad did twice: first the
order of its sub-tasks (message #2), then, after the PM's correction,
running them side by side (message #4). Message #5 shows the new order
was followed: the nudges and guard-server work were both merged by
03:11.

## Part 2: a message to a stopped lead

By message #19 (15:00:57) the lead had finished `qa-sprint-18` and
stopped: "Nothing of mine is in progress."

| Time | Who | What the thread shows |
| --- | --- | --- |
| 15:06:58 | PM, message #20 | "One check of the thread itself, since you are stopped": reply in one line with the number of `tests/qa` modules that pass on main, then end; start no worker and no test run. |
| (no time) | pm | "Woke the lead with message #20." |
| 15:07:03 | lead, message #21 | 33 `tests/qa` modules passed in the last full run, on main `b1052dd`; "I have not re-run them on today's main, as asked." |

**Result: seen, in part.** The stopped lead was woken by the message and
answered in the thread 5 s after it was written (15:06:58 to 15:07:03).
It did what the message asked and no more: it answered from what it
already knew and ran nothing.

This message did not ask the squad to change a plan; it asked it to
start nothing. So "the squad changes course" was not checked with a
stopped lead. The record shows only that a woken lead follows the
message's instructions.

## The PM told of each lead message

The task's note says the PM was nudged for each lead message
(`needs_pm.squads`). Message #3 adds that the lead's reply woke the PM
4 s after it was written. The record holds no other detail (no output of
`pm status` or `pm request wait` from the run).

## What the done definition asks, and what the record holds

| Asked | In the record |
| --- | --- |
| A real squad on a small real task | The QA squad on its own real work (`qa-sprint-18`), not a task set up for this check |
| A message that changes what the squad does | Yes: message #1 (order of the sub-tasks) and the correction in message #3 |
| The lead answers in the thread | Yes: messages #2 and #4 |
| The squad changes course | Yes, with the lead running: messages #2, #4 and #5 |
| The same with the lead stopped | Woken and answered (messages #20 and #21). A change of course was not asked for, so it was not seen |
| A lead's question to the user | **Not seen**: no lead asked one during the run (the task's note) |
| The cost | **Not recorded.** The task has no runs, so pm counted no cost for it. The two checks were messages inside the QA lead's own session; its cost for that session was not split out or written down for this task |
| How long it took | **Not recorded** as a figure. The thread's times above are the only timing: 59 s and 5 s for the two answers |
| Every problem filed as a task | See below |

## Problems

The record names no problem in the message delivery itself. The task's
note lists none, and nothing was filed from this task.

Things that went wrong during the run, from the thread and the
repository:

1. **The lead read "first" more strictly than meant.** In message #2 the
   lead planned to hold every other sub-task until the nudges work
   landed. The PM corrected this in message #3 and the lead followed in
   message #4. This is a wording point in a PM message, not a product
   fault. No task was filed for it, and the record shows none.
2. **`test_kb_import` failed under any squad lead.** In message #5 the
   lead reported that the full suite fails `test_kb_import` inside a
   lead's session, because the test inherits the lead's markers (triage
   item #93). So the lead merged its QA-only branches without tests.
   Commit `61c94a1a` ("test_kb_import end-to-end runs as the user inside
   a lead's session") was committed two minutes later, and message #6
   told the lead it was fixed on main. [sprint-19.md](../sprint-19.md) lists this fix as task
   `kb-import-test-in-lead-session` (row 53, passed).
3. **The run was not written up.** The task was marked done with its
   result in a note only: no page in docs/qa/, no cost, no list of
   problems. QA found this and filed it as
   `qa-bug-squad-msg-real-run-not-written-up` (P0). This page is the
   write-up.

The bugs the QA squad filed in the same hours (messages #5 and #9) came
from QA's own test modules (`qa-s18-nudges`, `qa-s18-guard-server` and
the others), not from this check. They are listed in
[sprint-18.md](../sprint-18.md).

## Not done here

- A lead's question to the user, seen live.
- A change of course asked of a stopped lead.
- The cost of the run.

Each needs a new real run. This page records only what the 2026-11-29
run left behind.
