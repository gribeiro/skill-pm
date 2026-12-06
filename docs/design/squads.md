# Squads page, revamped: what each squad does and what it needs from you

Sprint 20, task `squads-page-design`, the first task of the roadmap goal
"Squads page revamp: see at a glance what each squad does and what it
needs from you". It follows [direction.md](direction.md) and
[pass-2.md](pass-2.md) (tokens, flat panels, sentence case, one bold
element) and the form of [insights-2.md](insights-2.md): brief, plan, the
states and their words, a mock, the build.

**The mock:** [mocks/squads/index.html](mocks/squads/index.html). Open it
from a checkout (it links the board's own stylesheets). The dashed bar
switches the view and the mode; a squad's name opens its page. A hash opens
a state directly: `index.html#view=list|archived|squad|empty`,
`&squad=NAME` (for `view=squad`), `&confirm=stop:plugins` or
`&confirm=archive:theory` (the in-place confirms), `&mode=light|dark`,
`&bare=1` (no mock bar). The squads are in
[mocks/squads/data.js](mocks/squads/data.js): this project's four real
squads (qa, theory, design, plugins) plus three invented ones (release,
docs, mobile) so that every lead state is on one page, eight rows with the
supervisor's: the most this page is designed for.

Screenshots (from the mock, light and dark):

| | Light | Dark |
|---|---|---|
| The list, 1440 | [list-1440-light](shots/squads/list-1440-light.png) | [list-1440-dark](shots/squads/list-1440-dark.png) |
| The list, 390 (1.5x) | [list-390-light](shots/squads/list-390-light.jpg) | [list-390-dark](shots/squads/list-390-dark.jpg) |
| A squad's page (qa), 1440 | [squad-1440-light](shots/squads/squad-1440-light.png) | [squad-1440-dark](shots/squads/squad-1440-dark.png) |
| A squad's page (qa), 390 (2x) | [squad-390-light](shots/squads/squad-390-light.png) | [squad-390-dark](shots/squads/squad-390-dark.png) |

No view of the mock overflows sideways at 390 or 1440 px.

## 1. Brief

- **What the user said** (the roadmap goal): see at a glance what each
  squad does and what it needs from you; act from there (start, stop,
  resume, message, archive) without the command line; on desktop and
  phone, light and dark.
- **The real situation.** Four squads: a permanent QA squad that runs at
  each sprint's end (about $250 so far), a theory squad that wrote its
  paper and is finished, design, plugins. Leads are usually *stopped*.
  So "stopped" is the normal state, and the page must tell apart:
  stopped with nothing to do (fine), stopped with work again (act:
  resume), running, ended early with tasks still in progress (a
  problem), liveness unknown because the machine is overloaded (do not
  act), and waiting for you (the lead asked a question).
- **What the page does today** (`squads.js`, `css/070-squads.css`): a grid
  of cards, each with the squad's goal, a status pill (Idle, Running,
  Stopped), a progress bar over *all* sprints, six counts (needs you,
  escalations, in progress, ready, blocked, review), the running tasks, a
  Messages button and a quiet Archive. It answers "how many tasks are in
  which lane", which the squad's board already answers better, and does
  not answer the user's question: the status pill says "Stopped" in the
  warning colour for a finished squad and for one whose workers were cut
  off; "needs a resume", "ended early" and "can't check" are only in `pm
  squad ps`; nothing can be started, stopped or resumed.

## 2. The questions the page answers, in order

1. **Does any squad need me now, and for what?** (a question to answer, a
   lead to resume, a problem to look at). The page head's sentence names
   them; each such row carries a coloured rule and its one action.
2. **What is each squad doing?** Its lead's state in a word, and one
   sentence: what it works on, what is ready, or why it stopped.
3. **What is each squad for?** Its goal, under its name.
4. **How far is it in this sprint?** "2 of 5 done" and the board's band in
   small, or "No tasks in Sprint 21".
5. **Is anything waiting for me in its thread?** "Messages 2 new".
6. **What has it cost, and when did it last do something?** One quiet
   line: "Last active 2 h ago, $38 so far".

Not on the list: per-lane counts (the squad's board has them), pids,
session ids, logs, turns and refused commands (the squad's page has the
last two).

## 3. The list

### 3.1 Rows, not cards

The list is **one full-width row per squad**, as pass 2 proposed
(`squads-rows`, section 3.6), for these reasons, with 2 to 8 squads:

- **Triage is a scan down one column.** Each row's state word sits in the
  same column at the same x, so eight states are read in one downward
  glance; in a grid of cards the eye zig-zags and the states sit at three
  x positions.
- **Rows grow by text, not by height of the tallest neighbour.** A card
  grid aligns cards by row, so one long "ended early" sentence makes its
  neighbours tall and empty. A row is as tall as its own words.
- **Eight squads fit one 1440 x 900 screen, nearly** (the mock: eight
  rows, 1,290 px with the head, every row with a sentence of up to three
  lines); four squads, the real count, fit with room to spare. The old
  grid needed the same height for three cards in one row and gave the
  fourth a new row of mostly empty space.
- **The phone layout is the same element stacked**, no second design.

A row is still the element `article.squad-card[data-squad]` (the tests'
selector) with one more class, `sq-row`.

### 3.2 Order

**By name, always.** Not by urgency: the board polls every few seconds,
and a list re-sorted by state moves a row under the pointer or finger
while it is being clicked (a lead that starts running would jump from the
top to the middle). With at most eight rows, the coloured rules and the
head sentence make the rows that need you findable without moving them.
The supervisor's row ("No squad") stays last, on the sunken `--lane`
surface, as today.

### 3.3 Anatomy of a row (desktop, 1181 px and wider)

```
 1440
 Squads                                              1 archived squad not shown  [ ] Show archived
 design is waiting for you; qa and release need a resume. The other 4: 1 running,
 1 not started, 1 stopped with nothing to do, 1 can't be checked right now.

┃┌───────────┬──────────────────────────────────────┬──────────────┬──────────────────────────────┐
┃│[Waiting   │ design                               │ Sprint 21  2 of 5 done │ [Answer] [Messages 1 new]  Archive │
┃│ for you]  │ Board design passes: one look across │ ▬▬▬▬ ▬▬ ▬▬▬▬ │                              │
┃│ for 2 h   │ The lead asks: "Rows or cards for    │              │                              │
┃│           │ the Squads list?" Answering wakes it.│              │                              │
┃│           │ 1 task needs you  Last active 2 h ago  $38 so far   │                              │
 └───────────┴──────────────────────────────────────┴──────────────┴──────────────────────────────┘
 ┌───────────┬──────────────────────────────────────┬──────────────┬──────────────────────────────┐
 │[● Running]│ plugins                              │ Sprint 21  1 of 4 done │ [Messages 2 new]  Stop  Archive │
 │ for 25 min│ Plugin API and the Knowledge base …  │ ▬▬ ▬▬▬▬▬ ▬▬  │                              │
 │           │ Working on Plugin settings page and  │              │                              │
 │           │ Hook timeouts.                       │              │                              │
 │           │ Last active just now  $61 so far     │              │                              │
 └───────────┴──────────────────────────────────────┴──────────────┴──────────────────────────────┘
  ... one row per squad, by name ...
 ┌ (on --lane) ──────────────────────────────────────────────────────────────────────────────────┐
 │ Run by    │ No squad                             │ Sprint 21  5 of 12 done │                    │
 │ the PM    │ Tasks outside every squad, run by …  │ ▬▬ ▬▬ ▬ ▬ ▬▬▬▬▬ │                    │
 │           │ 2 tasks need you  1 task waits on the PM                                            │
 └───────────────────────────────────────────────────────────────────────────────────────────────┘
 ┃ = the 3 px rule of a row that asks you to act (purple, red or amber, by state)
```

Columns: state 9rem, the words (name, goal, sentence, meta) the rest,
sprint 12rem, actions 20rem (fixed, so the sprint column lines up from
row to row). From 641 to 1180 px the actions move under the words, left
aligned, and the sprint column narrows to 11rem.

Inside a row, top to bottom: the **name** (`--text-lg` semibold, a link
to the squad's page, as today); the **goal** (`--text-sm` `--muted`, at
most two lines, the whole of it in the squad's page head); the **state
sentence** (`--text-sm` `--fg`, task titles as the board's task links
that open the task's sheet); the **meta line** (`.meta-line`,
`--text-xs` `--muted` figures): "N tasks need you" (a `--needs-you` link to
the squad's board with Needs you on), for the supervisor "N tasks wait
on the PM" (amber), "Last active 2 h ago", "$38 so far".

### 3.4 Phone (640 px and less)

```
 390
 Squads
 design is waiting for you; qa and release
 need a resume. The other 4: 1 running, ...
 1 archived squad not shown  [ ] Show archived
┃┌─────────────────────────────────────┐
┃│ design                              │
┃│ [Waiting for you] for 2 h           │
┃│ The lead asks: "Rows or cards for   │
┃│ the Squads list?" Answering wakes   │
┃│ it up.                              │
┃│ Board design passes: one look ...   │
┃│ Sprint 21               2 of 5 done │
┃│ ▬▬▬▬▬▬ ▬▬▬ ▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬ │
┃│ 1 task needs you  Last active 2 h ago│
┃│ $38 so far                          │
┃│ [     Answer     ] [Messages 1 new] Archive │
┃└─────────────────────────────────────┘
 ┌─────────────────────────────────────┐
 │ plugins                             │
 │ [● Running] for 25 min              │
 │ Working on Plugin settings page and │
 │ Hook timeouts.                      │
 │ ...                                 │
 │ [Messages 2 new]   Stop   Archive   │
 └─────────────────────────────────────┘
```

One column: name, state and since on one line, the sentence, the goal,
the sprint, the meta line, the actions. The sentence comes before the
goal on a phone (it is what changes; the goal does not). The state's
action grows to fill the row's free width; every control is 44 px tall.
Seven squads plus the supervisor's are about 2,600 px tall at 390 px:
about three screens, each row readable alone.

## 4. The lead's states

One function decides the state, in this order (the first that holds
wins), so a row never shows two states:

1. **archived** (the squad is archived);
2. **waiting for you** (its lead's question is open: `questionFor(name)`);
3. **can't check now** (liveness `unknown`: `ps` failed or timed out);
4. **can't be woken** (the thread's `lead` is `unreachable`);
5. **a problem**: `stop_reason` is `ended_early`, `max_turns`, `budget` or
   `error`, with tasks left (`needs_resume`);
6. **has work again** (`needs_resume` for ready or in-progress tasks, no
   stop reason);
7. **starting, stopping, waking up** (a launch claim is held, a stop is
   under way, or a wake started);
8. **running** (liveness `alive`);
9. **not started** (no lead session ever);
10. **stopped** (nothing to do).

A question beats "can't check": answering is safe whatever the process
does (the answer is stored and the wake waits its turn). "Can't check"
beats the problem states because a stop reason read while the lead may
still be alive is not trustworthy.

### 4.1 The words, the one action, and what is not offered

The badge is a status badge (`.badge[data-tone]`, 4 px corners, soft fill,
strong text): **the word carries the meaning, the colour repeats it**.
Rows that ask you to act also get a 3 px rule on the left in the same
role's colour. "Since" is the line under the badge.

| State | Badge (tone) | Since | Sentence | The one action | Not offered, and why |
|---|---|---|---|---|---|
| Waiting for you | **Waiting for you** (`you`), rule `--needs-you` | for 2 h | The lead asks: "{the question's words}" Answering wakes it up. | **Answer** (primary): opens the thread at the question, its first choice focused | Resume (answering wakes the lead with the answer; a resume would start it without it) |
| Ended early | **Ended early** (`danger`), rule `--danger` | 40 min ago | The lead stopped while 2 tasks were in progress: {A} and {B}. Their workers were probably cut off. Resume tells the lead to look for unsaved work and restart them. | **Resume** (primary), with the recover message of `resume_cmd` | Stop (not running); Start (it has a session) |
| Turn limit | **Hit its turn limit** (`danger`) | 40 min ago | The lead stopped at its limit of {400} turns with {3} tasks left. Resume gives it another {400}. | **Resume** (primary) | as above |
| Budget | **Hit its budget** (`danger`) | 40 min ago | The lead stopped at its {$20} budget for one run, with {3} tasks left. Resume starts a new run with the same budget (a QA squad's: Resume starts a new run at the QA cap ({$60}), which only the user raises). | **Resume** (primary) | a bigger budget from the board (left out, section 13) |
| Error | **Stopped by an error** (`danger`) | 40 min ago | The lead's last run ended with an error, with {3} tasks left. `pm squad logs {name}` shows why; Resume tries again. | **Resume** (primary) | |
| Can't be woken | **Can't be woken** (`danger`) | 5 min ago | Your messages are waiting, but the lead could not be woken: {the wake notice's cause}. | **See why** (default): opens the thread at the notice | Resume when the cause is the folder (it can't help: the notice says what to do) |
| Has work again | **Has work again** (`amber`), rule `--escalation` | 2 days ago | The lead is stopped and {3} tasks are ready: {A}, {B} and {C}. (In progress with no live lead: "… and {1} task was left in progress: {D}; Resume tells the lead to look for unsaved work first.") | **Resume** (primary) | Stop |
| Starting | **Starting** (`progress`) | | The lead is starting. It reads the goal, its tasks and your messages first. | none | everything that changes the lead (a second start is refused by the launch claim anyway) |
| Stopping | **Stopping** (`progress`) | | The lead and its workers are stopping. | none | as above |
| Waking up | **Waking up** (`progress`) | | The lead was stopped; it is being woken up to read your message. | none | as above |
| Running | **Running** (`accent`, the pulsing dot) | for 25 min | Working on {A} and {B}. / Running, between tasks. | none in the action slot; **Stop** is a quiet button | Resume, Start (it runs) |
| Can't check now | **Can't check now** (neutral, dashed outline) | for 1 min | The computer is too busy to tell whether the lead is running (last known: {running}). Nothing to do: this page checks again by itself. | none | Stop, Resume, Start: each would act on a guess (the API refuses them too, section 11) |
| Not started | **Not started** (neutral) | | The lead has never run. {2} tasks are ready: {A} and {B}. Start it when you want the squad to work. | **Start** (default, not primary: starting costs money and the PM usually does it) | Resume (no session) |
| Stopped | **Stopped** (neutral) | 2 days ago | {Finished its tasks 2 days ago.} Nothing to do: no task of {Sprint 21} is ready. Writing to the squad wakes the lead. | none | Resume, Start: a lead with nothing ready would spend money and stop again. A message is the way to give it work. |
| Archived | **Archived** (neutral, dashed row) | 3 days ago | Its tasks, runs and thread stay readable. Its lead isn't started or woken until you restore it. | **Restore** (default) | everything else; Messages opens read only |

"Stopped" is **neutral**, not amber: it is the normal state of a lead
(today's pill draws it in `--warn` with an outline, which reads as a
warning on every finished squad). Amber is kept for "has work again",
red for the four problems.

### 4.2 Where each action lives

Every row has the same action group, in this order (also the keyboard
order): **the state's action** (when it has one) · **Messages** · **Stop**
(only while the lead runs) · **Archive** (quiet). All are visible
buttons; there is no "More" menu: pass 2 kept the Move button visible on
every card because hiding actions makes the keyboard and touch paths
less visible (pass-2.md section 7.5), and two quiet words cost little.

- **Message**: the Messages button opens the thread sheet, as today, on
  the list and on the squad's page. It is the only place for unread
  messages.
- **Answer**: the state's action; it opens the same thread at the
  question.
- **Start, Resume**: the state's action; no confirm (section 7).
- **Stop**: a quiet button while the lead runs; it opens a confirm in
  place.
- **Archive**: a quiet button at the end of every live row; the existing
  in-place confirm (`squad-archive-confirm.js`), unchanged.
- **Restore**: the action of an archived row (under "Archived", with
  Show archived on) and on an archived squad's page, as today.

## 5. Progress in the sprint

A squad's progress is **its tasks in the active sprint** (the board's
Sprint picker default), not all its tasks ever: the old bar over every
sprint made the QA squad, whose tasks are added at each sprint's end, look
finished all sprint and the theory squad look stalled at "12/13".

- Tasks in the sprint: the label "Sprint 21", the figures "2 of 5 done"
  and the board's band in small: 6 px, one segment per lane with tasks,
  sized by count, in the lanes' order with done filling in from the right
  (as the board's band, pass-2 decision 1), the status colours of the
  pipeline. Done duplicates are left out, as everywhere.
- **No tasks in the sprint: no bar.** The words "No tasks in Sprint 21"
  in `--muted`, nothing drawn: an empty track reads as "0 % done", which
  is wrong for a squad with nothing to do.
- No active sprint: the label "All tasks" over every open and done task.
- The band is `role="img"` named "Sprint 21: 2 of 5 done, 1 in review, 2
  not started", so it is not colour alone; the figures are text beside it.

## 6. Cost and turns

- **On the list:** one muted figure in the meta line, "$251 so far" (whole
  dollars from $10; cents under $10). That is the lead's runs summed, its
  workers included (they run inside its session). No colour, no bar, no
  arrow, no comparison with other squads, no rate per day: a figure the
  user can read when they want to, never a signal. The only time money is
  a state is when a run *stopped* at its budget, and then the state says
  so in words ("Hit its budget").
- **On the squad's page:** the lead panel's facts line, "Last active 2
  days ago", "$251.40 so far over 14 runs", "4,210 turns", "budget $30 a
  run" (or, while running, "this run $4.10 of its $20.00 budget"), and "2
  commands refused" when there were any (the refused commands' names in
  its tooltip; this is the spike's open risk 3: a lead that quietly works
  around refusals). Same muted style.
- Not shown: tokens, cost per task, the cost of each run (the CLI has
  them: `pm squad ps`).

## 7. Confirmations

In place under the row (or the squad page's lead panel), with the archive
confirm's look (`.sq-arch-confirm`: a sunken well, a `--warn` rule while
something would be lost), its warning first and focused when it opens, so
a screen reader hears it before the buttons; Esc or Cancel closes it and
puts focus back on the button that opened it; the action is the primary
button, last.

**Stop**, with tasks in progress:

> **Stop the lead of squad plugins?**
> - It is working on 2 tasks: Plugin settings page and Hook timeouts.
>   Their workers stop too, and work they haven't committed is lost.
>
> The tasks stay In progress. Resume starts the lead again and tells it to
> pick them up.
>
> [Cancel] [Stop the lead]

With nothing in progress: "Nothing is in progress, so no work is lost." /
"Resume, or a message to the squad, starts it again." While the state is
"Can't check now" the confirm is not reachable (no Stop button); a stop
refused because the check failed meanwhile says, in place: "! The
computer is too busy to check the lead right now; nothing was stopped. Try
again in a minute."

**Archive**: the existing confirm, unchanged ("Archive squad theory?",
"It leaves the Squads list and filters. Its tasks, runs and thread stay
readable. You can restore it.", the open items, "Stop the lead and
archive" / "Archive anyway" / "Archive").

**Start and Resume: no confirm.** They are what the state asks for, they
lose nothing, and Stop undoes them. The button shows "Starting…" and is
disabled until the POST answers; then the row is in "Starting". A refusal
(already running, archived meanwhile, busy) shows in place under the
actions in `--error` with "!" and the server's words.

## 8. Unread and questions: one place each

Today a lead's question shows in three places on the Squads page alone:
the card's Messages button ("Question for you" badge), and, on the board,
the Needs you strip and the crumb's button. The design:

- **The question is the state.** "Waiting for you" with the question's
  words in the sentence, and Answer. The "Question for you" badge leaves
  the Messages button wherever the state is shown (the Squads list and the
  squad's page). The Needs you strip on the Board keeps its row: that is
  the Board's list of everything waiting on you, not this page.
- **Unread is the Messages button.** "Messages 2 new", as today, the only
  place an unread count shows on this page.
- **Tasks that need you** (reviews, blocked on you) are not messages: one
  `--needs-you` link in the meta line, "1 task needs you", to the squad's
  board with Needs you on.

## 9. The squad's page

The squad's page stays **the squad's board** (`/squad/<name>`): its
tasks are what you work on there, and a separate page would be one more
place. Its head becomes the lead's place:

```
 1440
 Squads / qa  [Has work again]                         [Resume] [Messages]  Archive
 Test each sprint's work from your side, at the sprint's end
┃┌────────────────────────────────────────────────────────────────────────────────┐
┃│ Lead  stopped 2 days ago                                                        │
┃│ The lead is stopped and 3 tasks are ready: QA pass: the board, QA pass: the CLI │
┃│ and QA pass: squads.                                                            │
┃│ Last active 2 days ago  $251.40 so far over 14 runs  4,210 turns  budget $30 a  │
┃│ run  2 commands refused                                                         │
 └────────────────────────────────────────────────────────────────────────────────┘
 [the squad's board as today: sprint strip, Needs you, lanes, Activity]

 390
 Squads / qa [Has work again]
 [      Resume      ] [Messages]  Archive
 Test each sprint's work from your side, ...
┃┌───────────────────────────────────┐
┃│ Lead  stopped 2 days ago          │
┃│ The lead is stopped and 3 tasks   │
┃│ are ready: ...                    │
┃│ Last active 2 days ago  $251.40 … │
 └───────────────────────────────────┘
```

- The crumb head stays as it is today (Squads / name, the state badge
  beside the name, Messages at the right, the goal as the sentence),
  with the badge now the state of section 4 and the action group of 4.2
  at the right, Messages where it was.
- Under the head, the **lead panel**: a flat panel with the state's rule,
  "Lead" and since when, the state sentence at `--text-md`, and the facts
  line of section 6. The Stop and Archive confirms open inside it.
- On a phone the actions wrap under the title, as every page head's do.
- The archived squad's banner (`squad-archive-page.js`) stays and takes
  the lead panel's place.

## 10. Empty states

- **No squads** (heading `h3` under the page's `h2`, fixing the pass-2
  leftover): "No squads yet" / "A squad is a team with its own lead that
  works on one big goal while the PM runs the rest. The PM proposes
  squads when a goal is big enough to split off." / **Ask the PM about
  squads** (primary; opens Ask the PM with "Should part of this project
  be a squad?") / "Or from a terminal: `pm squad add NAME --goal … --scope
  GLOB`". No supervisor row.
- **All archived**: as today ("All 4 squads in this project are archived"
  / "Their tasks, runs and message threads stay readable. Turn on Show
  archived to list them, with Restore.").
- **All projects** in the Project picker: as today (squads are one
  project's).
- **A squad with no goal**: the goal line says "No goal set" in
  `--muted`, as today.

## 11. Data the page needs (what `/api/squads` adds)

`/api/squads` rows have `status`, `alive`, `stop_reason`,
`needs_resume`/`resume_reason`, the counts and the running tasks. They do
not have liveness `unknown` (`squads.lead_check()` returns `known`, but
`rollup()` drops it), the session totals (only `pm squad ps` reads them,
from the whole log), or the active sprint's counts (the page asks for
every sprint). The build adds, per squad row (`squads-page-data`):

| Field | From | Note |
|---|---|---|
| `liveness`: `alive` / `dead` / `unknown` | `lead_check()`'s `known` | as `pm squad ps` |
| `lead`: `{state, since, was}` | the precedence of section 4, steps 1 and 3 to 10, server side | the question (step 2) is added by the page from `squad-thread-data.js`, so its counts have one source |
| `sprint`: `{name, counts by lane, total, done}` | `rollup(sprint=None)` (the active sprint) | done duplicates out |
| `ready_titles`, `running` | the tasks | titles for the sentence |
| `last_active` | the lead log's mtime, else the squad's last event | |
| `spend`: `{cost_usd, runs, turns, denials, denied, run_cost_usd, budget}` | `session_totals()` per run, summed; cached by (log path, size, mtime) | the board polls: never read a whole log on every poll |
| `type`: `{name, origin, digest, default, usable, problem, acceptance, grants, ...}` | the pref `squad.<name>.type` (`squad_type_use.for_squads`, one statement for every squad) | in brief only: the type's text is a separate read, `GET /api/squad-types/<name>?project=...`, fetched when its disclosure opens (`squads-page-type`) |

The words live in one module, `static/squad-state.js` (state key, word,
tone, sentence parts, action), used by the list and the squad's page.

**As built** (`squads-page-data`; the contract is README_AGENTS.md, "The
lead's state"): the state keys are `archived`, `waiting` (never sent:
the page's), `unknown`, `unreachable`, `ended_early`, `max_turns`,
`budget`, `error`, `has_work`, `starting`, `stopping`, `waking`,
`running`, `not_started`, `stopped`; `since` is an ISO time or null.
Steps 5 and 6 also need a lead that ran before: a squad whose lead never
ran is "not started" with ready tasks too (its action is Start). The
rows also carry `sprint.ready`, `sprint.in_progress` and `sprint.empty`;
`ready_titles` are `{slug, title}`; `spend` adds `sessions`. Because
the order puts steps 5 and 6 above step 7, a Resume pressed on a row in
those states keeps that state until the lead is recorded running (about
a second; the button's own "Resuming…" covers it). Step 7 shows for a
Start, a Stop, a wake, and a Resume of a lead with nothing left to do.
`lead_controls.cap` stays set for a lead that stopped at a cap with
nothing left (its state is then `stopped`); the page shows the cap note
only in the `budget` and `max_turns` states.

## 12. What stays the same (muscle memory)

- The page is at `/squads`, under the same header link, with the same
  head ("Squads", one sentence, Show archived at the right).
- A squad's name opens its board; the board is still the squad's page;
  "Squads /" leads back.
- **Messages** is the same button with the same words ("Messages", "2
  new"), the same sheet, the same draft-keeping box; on the squad's page
  it stays at the right of the head.
- **Archive** is the same quiet word at the end of each squad, with the
  same in-place confirm; **Show archived**, the archived section and
  **Restore** are unchanged; Undo in the toast after archiving.
- The supervisor's row is last, on the sunken surface, "No squad".
- The status sits beside the name on the squad's page, as today.

Gone: the per-lane counts on each squad (on the squad's board), the
"Running" task list (now the sentence), the progress bar over every
sprint, "Open board" (the name is the link; one fewer control per row),
and "lead pid N".

## 13. Left out of this sprint, and why

- **A bigger budget or turn cap when resuming from the board.** Resume
  reuses the last run's caps; changing them is a setting with money
  attached and wants its own design. The CLI has it (`--budget`,
  `--max-turns`).
- **Creating a squad, editing its goal or scope.** The PM does this from
  a goal; the empty state's Ask the PM is the way in.
- **A log viewer.** "Stopped by an error" names `pm squad logs NAME`.
- **Cost history or charts.** One figure answers "what has it cost".
- **Reordering, pinning, bulk start or stop.** Eight rows at most.
- **Notifications** when a state changes (the Needs you strip and Inbox
  already carry the question; a desktop notification is a separate goal).
- **A "More" menu.** Not needed with two quiet buttons (4.2).

## 14. Copy

| Where | String |
|---|---|
| Page head sentence, something needs you | `{names} is/are waiting for you; {names} need(s) a resume. The other {N}: {n} running, {n} not started, {n} stopped with nothing to do, {n} can't be checked right now.` (parts with 0 left out; problem states count as "need a resume", "can't be woken" as "can't be woken") |
| Page head sentence, nothing needs you | `Nothing needs you. {N} squads: {n} running, {n} stopped with nothing to do.` |
| Archived line | `{N} archived squad(s) not shown` · `Show archived` (unchanged) |
| Badges | Waiting for you · Ended early · Hit its turn limit · Hit its budget · Stopped by an error · Can't be woken · Has work again · Starting · Stopping · Waking up · Running · Can't check now · Not started · Stopped · Archived |
| Since | `for 2 h` (waiting, running, can't check) · `40 min ago` (the others) · squad page: `Lead` + `waiting for 2 h` / `running for 25 min` / `stopped 40 min ago` / `never run` |
| Sentences | section 4.1 |
| Supervisor row | `No squad` · `Tasks outside every squad, run by the PM.` · `Run by the PM` |
| Meta line | `{n} task(s) need(s) you` · `{n} task(s) wait(s) on the PM` · `Last active {ago}` · `Never run` · `${n} so far` |
| Squad page facts | `Last active {ago}` · `${n.nn} so far over {n} runs` · `{n} turns` · `budget ${n} a run` · `this run ${a} of its ${b} budget` · `{n} command(s) refused` |
| Sprint | `Sprint 21` · `2 of 5 done` · `No tasks in Sprint 21` · `All tasks` |
| Buttons | Answer · Resume · Start · See why · Restore · Messages · Stop · Archive · Cancel · Stop the lead · Starting… · Resuming… |
| Button names (screen readers) | `Answer squad design` · `Resume squad qa` · `Start squad mobile` · `Messages with squad plugins, 2 new` (unchanged) · `Stop the lead of squad plugins` · `Archive squad theory` (unchanged) |
| Stop confirm | `Stop the lead of squad {name}?` · `It is working on {n} task(s): {titles}. Their workers stop too, and work they haven't committed is lost.` · `The tasks stay In progress. Resume starts the lead again and tells it to pick them up.` · (nothing in progress) `Nothing is in progress, so no work is lost.` · `Resume, or a message to the squad, starts it again.` |
| Toasts | `Starting the lead of squad {name}.` · `Resuming the lead of squad {name}.` · `Stopped the lead of squad {name}.` |
| Refusals, in place | `! The computer is too busy to check the lead right now; nothing was {started/stopped}. Try again in a minute.` · `! The lead of squad {name} is already running.` · `! Squad {name} is archived; restore it first.` |
| Announcements (`announce()`, polite) | `Squad {name}: waiting for you` · `Squad {name}: ended early` · `Squad {name}: running` (after Start or Resume) · `Squad {name}: stopped` (after Stop) |
| Empty | `No squads yet` · `A squad is a team with its own lead that works on one big goal while the PM runs the rest. The PM proposes squads when a goal is big enough to split off.` · `Ask the PM about squads` · `Or from a terminal:` |

## 15. Accessibility

- **Keyboard order** per row: name link, task links in the sentence, the
  "tasks need you" link, the state's action, Messages, Stop, Archive; rows
  by name. The confirm's warning takes focus when it opens; Esc closes it
  and focus returns to Stop or Archive.
- **Focus survives polls.** The rows are updated in place (only what
  changed), like `fillMeta`; when a state change removes the focused
  button (Resume becomes "Starting"), focus moves to the row's Messages
  button, never to the body.
- **Names.** Each row is an `article` labelled by the squad's name and
  described by its badge and sentence (`aria-describedby`), so a screen
  reader hears "qa, Has work again, The lead is stopped and 3 tasks are
  ready …". Buttons carry the squad's name (copy table). The band is
  `role="img"` with its figures in words.
- **Not by colour alone.** Every state is a word; the act rows' rule
  repeats it; "Can't check now" has a dashed outline; Running keeps its
  dot. A greyscale screenshot reads the same.
- **Contrast**, light and dark: the badge pairs are the chip family's
  (`002-chips.css`, already checked); new pairs named for
  `scripts/contrast_check.py`: `fg on card` and `muted on card` (row
  text), `you on card` (the needs link), `p1 on lane` (supervisor's
  escalation), `you`, `error`, `p1` and `border` `on card ui` (the rules
  and the band's not-started segment); all existing passing pairs.
- **Targets**: 24 px everywhere, 44 px on phones and touch screens.
- **Motion**: only the running dot pulses, and not under reduced motion.

## 16. What the implementation must keep

From the bug fixed today (`qa-bug-squad-card-unread-stays-after-reading`):

- **Counts come only through `squad-thread-data.js`**: `loadBrief()` for
  every squad's brief, `unreadFor(name)` and `questionFor(name)` to read
  it. The new state module reads the question from `questionFor()`, never
  from its own fetch, and the server's `lead.state` never includes the
  question.
- **Read marks only through `markRead()`.** No new code posts to
  `/read`.
- **Counts are fetched again** on `onRead()` (your mark was saved), on
  `squad_message` events, and when the tab is shown or focused again
  (`squad-thread-entry.js`'s `back()`); the redesigned rows repaint from
  that, not from a timer of their own.
- **A reply counts as read** only when the thread is open, the tab visible
  and the thread scrolled to its end (`squad-thread.js` `maybeRead`).
- **Your read mark is separate from the PM's and the lead's**: the page
  shows `unread.you` only.
- **Selectors the tests use**: `.squad-card[data-squad] .sq-card-btn` (the
  row keeps `squad-card` and `data-squad`; the Messages button keeps
  `sq-card-btn`), `#sq-thread`, `#sq-say`, `#sq-scroll` (the sheet is
  unchanged), `#squads-grid` (the list keeps the id), `.sq-arch-btn`.
  Tests that pin what changes and must be updated, by the task that
  changes it: `tests/test_squad_card_read.py` (selector kept; check it
  still passes), `tests/test_squad_msg_board.py` (asserts "Messages 3 new
  Question for you": the badge goes), `tests/test_copy_sheet.py` (the head
  sentence pattern `^\d+ squads?, \d+ open, `), `tests/qa/test_board_pages.py`
  ("2 squads" in `#squads-summary`: QA's, ask QA), `tests/test_squad_archive_board.py`
  and `tests/test_squad_archive.py` (Archive's place in the row),
  `tests/test_squads_escalations_ui.py` ("Waiting on the supervisor PM"
  becomes "N tasks wait on the PM"), `tests/test_design_page_heads_meta.py`
  and `tests/test_squads_list_board_on_top.py` (check). QA's
  `tests/qa/test_board_s19.py` is not on `main` yet (QA's branch); it uses
  `.squad-card[data-squad] .sq-card-btn`, which is kept.

## 17. Decisions for the user

1. **Rows, ordered by name.** *Recommendation: yes* (3.1, 3.2).
2. **No confirm for Start and Resume.** They cost money (the QA squad has
   cost about $250 over its runs). *Recommendation:* no confirm: the
   button says what it does and Stop undoes it. The alternatives: a
   one-line confirm that names the budget ("Resume qa? Up to $30 for this
   run."), or a confirm only for Start (the first run).
3. **The "Question for you" badge leaves the Messages button.**
   *Recommendation: yes* (section 8).

## 18. Build plan

In dependency order; each one worker. `squads-page-actions` is already
filed; the others are new.

1. **`squads-page-data`** (API, Python): `/api/squads` and
   `/api/squads/<p>/<name>` rows gain `liveness`, `lead {state, since,
   was}` (section 4's order without the question), `sprint` (the active
   sprint's counts by lane), `ready_titles`, `last_active` and `spend`
   (cached by log path, size and mtime); the page asks for the active
   sprint. *Done when:* `tests/test_squads_page_data.py` gets each state of
   4.1 (but the question) from a store with fake leads and exit records,
   `unknown` when `ps` fails, the spend of two runs summed, and a second
   call within the cache reading no log (counted); `pm squad ps` and `pm
   status --squads` unchanged.
2. **`squads-page-actions`** (filed: "Start, stop and resume a squad from
   the board: API and guards"). What this design expects of it: `POST
   /api/squads/<p>/<name>/launch|resume|stop` (page token), each refused
   with 409 and plain words while liveness is unknown, when archived, when
   already running (launch, resume) or under the launch claim; resume
   passes `resume_cmd`'s recover message when tasks were left in progress;
   each returns the squad's new row. Parallel with 1.
3. **`squads-list-rows`** (after 1 and 2): `static/squad-state.js` (the
   precedence, words and actions of section 4, the question from
   `questionFor()`), the list of section 3 in `squads.js` (rewritten,
   under 400 lines; the supervisor row; the head sentence), the action
   group with Start, Resume, Stop and its confirm, the archive confirm and
   Messages button kept in place, `css/876-squads-list.css` from the
   mock's `squads.css` (stylesheets stay under 900). *Done when:* every state of 4.1 renders with its
   words and only its action at 1440 and 1024 px, light and dark
   (`PM_BROWSER_TESTS=1`); Stop's confirm and a refused Resume work by
   keyboard; focus and an open confirm survive a poll; the tests of
   section 16 updated and `tests/test_squad_card_read.py` passing.
4. **`squad-page-head`** (after 3): the squad's board head of section 9:
   the state badge, the action group in the crumb, the lead panel with the
   facts line, the confirms inside it; the archived banner kept. *Done
   when:* the qa, plugins and design states of the mock render on
   `/squad/<name>` at 1440 and 1024, the head's Messages keeps its place
   and its unread count, and Resume from the head turns the panel to
   "Starting" after the POST.
5. **`squads-phone`** (after 3 and 4): the 640 px layouts of 3.4 and 9,
   44 px targets, the empty state of section 10. *Done when:* no
   horizontal overflow at 360, 390 and 640 px on `/squads` (every state,
   Show archived on, a confirm open) and on a squad's page, light and dark;
   each row's controls are the element under their own centre; the
   no-squads state shows Ask the PM working.

## 19. As built

Where the built pages (`squads.js`, `squad-page-head.js`,
`css/876-squads-list.css`, `css/877-squad-page-head.css`) differ from this
note:

- **Stylesheets** are numbered 876 and 877, not 9xx (stylesheets stay
  under 900).
- **The squad page's lead panel** has no sprint progress: the sprint strip
  right under it has it. Its sentence wraps at 90ch (the list's at 72ch).
- **Since, on the squad page**, for "Can't be woken": "couldn't be woken
  5 min ago" (section 14 lists no wording for it).
- **Data the server did not have, worded around until
  `squads-rows-wake-cause-and-turn-cap` added it** (no new statement: the
  squads read already loads each fact):
  - the wake's cause: `wake_failed` `{at, why, cause}`, the thread notice's
    `why`, short (the launch's "squad X wasn't launched: " head, the
    command to run and where a log is left out; a folder cause in a few
    words, as the thread's top line says it; at most 200 characters). The
    sentence: "Your messages are waiting, but the lead could not be woken:
    {why}. See why opens the thread at the notice that says what to do."
  - the stored turn cap: `lead_controls.max_turns` (the state file's
    `max_turns`, from the last launch or resume). The sentence: "The lead
    stopped at its limit of 400 turns with 3 tasks left. Resume gives it
    another 400."; the cap note: "The lead stopped at its turn cap (400
    turns). Raise it from a terminal, then resume." with `pm squad resume
    NAME --max-turns 800` (twice the cap: a command Copy can run as it is).
  - when a squad finished its tasks: `sprint.finished`, the newest
    `updated` of its active-sprint tasks once every one is done. The store
    keeps no "done at" time, so a done task edited later moves it. The
    sentence: "Finished its tasks of Sprint 21 2 days ago."

  Each sentence keeps the old words when its fact is missing (a state file
  from before the cap was stored, a wake event with no `why`).
- **A lead stopped by you** (`thread-header-for-held-lead`): a message to
  it is stored and wakes nobody (docs/squad-messages.md 12.9). The row's
  `held` turns the Stopped sentence's "Writing to the squad wakes the
  lead." into "You stopped the lead, so a message is stored and doesn't
  wake it."; the thread's top line says "The lead was stopped by you and
  stays stopped: your messages are stored; resume it to have it read
  them.", and the line under a message sent to it shows under every
  message it hasn't read, after a reload too.
- **"1 task needs you"** sets Needs you before the route changes; Needs
  you is still on once the squad's board has loaded and after a poll (the
  URL carries it as `d=`), checked in Chrome.
- **Phone (640 px and less)** was a plain stack until `squads-phone`; it
  is now section 3.4's row (name; state and since on one line; sentence;
  goal; sprint; meta; actions) with the state's action growing to the
  row's free width, and section 9's head (actions on their own line under
  the title, the state's action growing the same way, the panel's padding
  12 px). Controls are 44 px tall on phones and on touch screens of any
  width (`pointer: coarse`), "Ask the PM about squads" included; the name
  and "1 task needs you" links are 24 px.
- **The refused commands' names** (section 6, "in its tooltip") are also
  a tap away: "2 commands refused" is a button that shows "Refused: ..."
  on a line under the facts, and hides it again (`aria-expanded`); a
  tooltip alone can't be reached by touch. Above 640 px with a mouse it
  is drawn exactly as the plain words it replaced; on a phone or touch
  screen it is 44 px tall with a dotted underline.
- **The empty states** are the board's centred `.empty` boxes: "No squads
  yet" with Ask the PM, and "All 2 squads in this project are archived"
  with Show archived in the page head above it.
- **The squad's type** (`squads-page-type`; `squad-type.js`,
  `squad-type-words.js`, `css/878-squad-type.css`): a quiet tag (the chip
  family's neutral `.tag`, no colour of its own) with the type's name
  beside the squad's name on the list, left out for `build` (every squad
  that names no type is `build`: on every row it would be noise); on the
  squad's page "Type NAME" always, at the end of the lead panel's top line,
  a button (`aria-expanded`) that opens the type's facts (where it comes
  from, the digest, short with Copy, your acceptance, what it delivers,
  how it is reviewed, what it asks for) and its Lead, Worker and Done when
  text as plain text, fetched once per digest from
  `GET /api/squad-types/<name>?project=...`. A type not accepted, changed since you
  accepted it, or asking for a tool the squad wasn't granted gets a line
  in `--error` where refusals show, with `pm squad type accept NAME` or
  `pm squad grant SQUAD web` and Copy (the board can't accept or grant); a
  type whose status is unknown gets a line with `pm squad type show NAME`.
  The disclosure is on the squad's page only (the spike's follow-up 7).
- **Start and Resume know the type** (`lead-controls-know-the-type`): when
  the type would make the launch refuse (not accepted, changed, broken, a
  grant missing), or when the checkout is unknown for a type the
  repository could override, `lead_controls.type_refusal` `{reason, why,
  missing}` says so (from the row's `type`: its `problem` and
  `grants.missing`, no read of its own) and `can_start`/`can_resume` are
  false. The state and its action stay (a refused action is shown, not
  removed: section 7): Start or Resume is drawn disabled (`aria-disabled`),
  its title "Its type stops it: the line under the actions says what to
  run in a terminal", and `aria-describedby` points at the type's first
  line in `--error` (its command and Copy), so there is no second line. A
  click or Enter posts nothing and announces that line. Messages and Stop
  are not about the type. The routes keep their own refusal. A message to
  such a stopped lead: the wake is refused the same way (a `squad_wake`
  that failed, its `why` naming the grant), and "Can't be woken" says it.
- **Repository overrides and the summary:** the squad rows and type
  disclosure use the project's checkout to resolve types. When the board
  cannot find it, the row gives `type.usable: null` and refusal reason
  `type_unknown` for types other than `build`. The summary names squads
  waiting for acceptance or a tool grant using the reason on the card.
- **Small leftovers** (`squads-rows-small-leftovers`): a lead you stopped
  is "Stopped" even when a wake had failed before (the thread's top line
  says the same), not "Can't be woken"; a lead you stopped with nothing
  ready offers Resume, not as the primary ("Resume has it read your
  messages."), as the thread's top line says to resume it; the budget cap
  note's command is twice the stored cap (`--budget 40` for $20), as the
  turn cap's; a squad that never ran and whose type stops a start says
  "Its type stops it from starting: the line under the actions says what
  to run in a terminal." instead of "Start it when you want the squad to
  work".
- **One command for the cap** (`failed-wake-notice-names-a-runnable-command`):
  the row's cap note and the thread's failed-wake notice get their command
  from one function, `squad_reach.raise_cap_command(name, caps, budget,
  max_turns)`: twice each stored cap (`pm squad resume web --budget 40`
  for $20, `--max-turns 800` for 400 turns, both flags when both are
  asked), the name shell-quoted when it needs it. When the stored value
  is unknown it gives none, and no placeholder is shown: the row says
  "The lead stopped at its budget cap. From a terminal, run pm squad
  resume web with a higher --budget." with no Copy. The thread draws the
  notice's command (its `command`) in place in the sentence with the
  row's Copy (`command()` of squad-lead-actions.js).
