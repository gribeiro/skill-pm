# Needs you: someone asks, you pick, it moves on

Every item in Needs you is a question with choices, answered in place, in
the same form as Ask the PM's questions, the Roadmap dialogue and squad
threads: who asks, the question, two to four choices with a line each on
what they do (the recommended one first), your own words where they help.
You pick, you see what will happen, you send; the item leaves the list and
the answer goes back to whoever asked, who is told. Until they have read it
you can take it back.

Code: `pmtool/needs_ask.py` (the rules), `pmtool/needs_ask_cli.py`
(`pm task ask|answer|answers`), `pmtool/routes/needs_ask.py` (`/api/needs`),
the board's `needs.js`, `needs-rows.js`, `needs-ask.js`,
`needs-ask-data.js`, `css/830-needs-ask.css`. Tests:
`tests/test_needs_ask.py`, `tests/test_needs_ask_board.py`.

## 1. What lands in Needs you, and the question each asks

A task is in Needs you by the one rule `db.needs_you` (in review, owned by
`you`, or blocked by someone other than the PM). If the PM or a lead asked
a question on it with `pm task ask`, that question is shown. Otherwise pm
writes one from the task's state:

| kind | when | who asks | question | choices (what each does) |
|---|---|---|---|---|
| `review` | in review, with a branch | the PM (a launched squad's lead for its squad's task) | Merge this? | **Merge it** (the PM merges the branch and closes the task; owner `pm`, stays in review); **Send it back** (needs your words; back to a worker: `backlog`, owner `pm`); **Look at it first** (opens the task; sends nothing); **Drop the work** (you confirm first; the PM drops the branch and closes the task; owner `pm`); Other (your words; owner `pm`) |
| `review` | in review, no branch | as above | Is this done? | **Yes, close it** (`done`); **Not yet** (needs your words; `backlog`, owner `pm`); **Look at it first**; Other |
| `blocked` | blocked, owner not `pm` | the PM (or the lead) | the task's note (or "It's blocked and the note doesn't say why. What next?") | **Answer it** (your words; unblocked: `backlog`, owner `pm`); **Hand it back to the PM** (the PM decides; same move) |
| `escalation` | a supervisor task whose detail starts `From squad NAME:` and that the PM handed to you | the PM, for squad NAME | Squad NAME needs a decision: TITLE (its note or detail under it) | as `blocked` |
| `yours` | owned by `you`, not blocked or in review | the PM | This is yours: what next? | **Done** (`done`); **Hand it back to the PM** (words optional; `backlog`, owner `pm`); **Keep it** (nothing changes; the task leaves the list until it moves) |
| `ask` | `pm task ask` put a question on it | the PM, or squad NAME's lead | the question asked (1 to 3, each 2 to 4 choices, plus Other) | the asker's choices; answering sends the task back: owner `pm`, `blocked` becomes `backlog`, `review` stays |
| `squad` | a squad lead's open round (`pm squad ask`) | squad NAME's lead | its questions | its choices plus Other; the answer is the thread's answer (`pm squad answer`) |
| `request` | the assistant's questions on one of your requests (`pm request ask`) | the assistant, on your request #N | its questions | its choices plus Other; the request's answer (`POST /api/requests/.../answers`): the assistant goes on |

A choice that throws work away ("Drop the work") always asks you to confirm
first: the board shows the consequence and "Keep the work" / "Drop the
work"; the API answers 409 with `confirm` until `confirm: true`; the CLI
needs `--confirm`.

## 2. Asking: `pm task ask`

```
pm task ask SLUG --data '{"questions": [{"header": "Layout",
  "question": "Cards or a list for the inbox?",
  "options": [{"label": "Cards", "description": "Like the board"},
              {"label": "List", "description": "Denser: one line each"}]}]}'
```

The PM, or a squad's lead about a task of its own squad (PM-only command,
rule `pm-or-lead`). The same validation as the request questions
(`assistant.clean_questions`: 1 to 3 questions, 2 to 4 options, a header of
at most 12 characters, no "Other": the board adds it). Without choices it
is refused with what to give. The task moves to you (owner `you`,
`blocked` unless it is in `review`) and the question is an event
(`task_ask`, `{by, squad, questions, prev}`). A later `pm task ask`
replaces an unanswered question; once someone else moves the task (status
or owner), the question is closed.

## 3. Answering

On the board: the row, a choice button, its number key, or Enter opens the
question in place (one open at a time); number keys pick, Enter sends, Esc
closes. What you picked and typed survives polls. After sending, the row
leaves the list and its answer shows under the list: "Sent to the PM: Merge
it on Merge the nav. Not read yet" and Undo, then "Read" once its reader
read it (for 15 minutes). When nothing is left: "Nothing else needs you.
Your answers are on their way."

From a terminal: `pm task answer SLUG` shows the question and its numbered
choices; `pm task answer SLUG --choice N|LABEL [--text "..."] [--confirm]`
answers (repeat `--choice` for each question of a multi-question ask, or
`--data '{"answers": [...]}'`); `--undo` takes it back. Only the user
answers: an agent (the PM, a lead, a worker) is refused.

An answer is stored as a `task_answer` event (`{ask, kind, by, squad,
reader, question, answers, choice, text, words, said, keep, effect, prev,
message}`), a line in the task's notes ("Your answer to “Merge this?”:
Merge it", or "Your answer: <your words>" for a blocked task), and the move
the answer implies (table above), as one write. A task you answered leaves
the list until someone moves it, even when `db.needs_you` still holds (a
task in review): `kept` in `GET /api/needs`.

## 4. How the answer reaches whoever asked

- **The PM** (every question the PM asked, and the built-in ones on tasks
  outside a launched squad): `needs_pm` gets the kind `answers`, so `pm
  status`, `pm next`, `pm review`, `pm merge`, `pm run finish` lead with
  "Waiting on the PM, handle first: task rev: the user answered “Merge
  this?”: Merge it. Read the user's answers (pm task answers) and act on
  each" and `pm request wait` exits 0 with the same line, until the PM runs
  `pm task answers` (which prints them and logs `task_answer_read`; the
  user running it marks nothing) or moves the task (its status or owner:
  it acted on the answer; the board then shows it read). Tested from the PM's side in
  `TestDeliveryToThePM`: the PM's own `pm request wait --timeout 0` exit
  code and output, `pm status` and `pm next`'s first line.
- **A squad's lead** (a question the lead asked, and the built-in ones on
  its squad's tasks once it was launched): the answer is a message from you
  in the squad's thread ("About task wt (Squad work): Cards or a list? You
  answered: Cards"), so it reaches the lead as every message does
  (docs/squad-messages.md, section 12: the commands it runs lead with it,
  and a stopped lead is woken). It is read when the lead's read mark passes
  it. Tested from the lead's side in `TestDeliveryToALead`: the lead's own
  `pm next` prints it.
- **Keep it** reaches nobody: nothing changed.
- A squad round or a request is answered through its own path (the thread,
  the assistant's resume).

The board shows whether it was read. **Undo** (`POST /api/needs/<p>/undo`,
`pm task answer SLUG --undo`) puts the status, owner and notes back and
reopens a question that was asked, while the reader hasn't read it and
nobody moved the task since; a lead's thread then gets "Ignore my answer
about task SLUG: I took it back". Answers to a squad round or a request
can't be taken back (their threads are append-only).

## 5. API

`GET /api/needs?project=` (no project: all), `POST
/api/needs/<project>/answer` `{key, answers, confirm?, seen?}`, `POST
/api/needs/<project>/undo` `{key}`; shapes in README_AGENTS.md, JSON API.

## 6. Not done here

- `pm status` and `pm status --all` still count a task in review that you
  answered until the PM moves it (the board and the Inbox leave it out).
- The Roadmap dialogue's questions stay on the Roadmap page.
- How often each kind occurs was not measured: workers may not read the
  real database.
