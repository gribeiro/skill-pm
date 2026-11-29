# Insights, rebuilt: design note

Sprint 24, task `insights-design`, for roadmap goal 6 ("Rework the Insights
page completely: what to fix and what to do about it, not statistics").
This is the layout to approve before the build task starts. It follows the
frontend-design plugin's process (plan, review the plan against the brief,
build a mock, critique it) and the rules in [direction.md](direction.md) and
[pass-2.md](pass-2.md). The findings engine it shows is
[docs/insights.md](../insights.md) (`pmtool/findings.py`).

**The mock:** [mocks/insights/index.html](mocks/insights/index.html). Open
it from a checkout (it links the board's own stylesheets in
`pmtool/static/`), for example `open docs/design/mocks/insights/index.html`.
The dashed bar on top switches the state (today's real findings, all three
questions, nothing stands out, after acting), the mode, and the traces on
or off (decision 1). The window buttons work; resize the window under 640
px for the phone layout. Buttons and links say in a toast what they would
do. A hash opens a state directly:
`index.html#state=rich&window=3&mode=dark&traces=on` (`&bare=1` hides the
mock bar).

## 1. Brief

- **Subject.** The project's own history read back as a few plain
  sentences: what keeps going wrong, where the work gets stuck, what it
  cost. Not statistics: "Cycle time averaged 47 minutes" is never said.
- **Audience.** The developer who runs the board, at a sprint's end or
  when something feels off; the PM reads the same findings from `pm
  insights`.
- **Job.** Read a finding, check the tasks behind it, act on it in one
  click (file a task, ask the PM), and see afterwards that it was acted on.
- **What the user said.** "Kind of useless right now, a lot of
  meaningless statistics. I like the bug and flaky tests one." Then: "Let's
  rework the page completely." The approved goal: the old panels go, not
  even behind Details; every finding is one sentence with links and a
  button; a question with nothing to say is hidden; no findings at all is
  one line.
- **The truth to design for.** Today's real output for this project (28
  Nov 2026, last 3 sprints): five findings, all of one kind (`came_back`),
  each a 200-character sentence with 5 to 10 task links and a knowledge
  base entry; one question has content, two have none; one note ("16 QA
  bugs have no label, parent task or related task to group them by area").

## 2. Plan

### 2.1 Tokens and type roles

No new tokens; the default theme's values and roles, so every theme
reaches the page.

| Role | Token | Where |
|---|---|---|
| Page | `--bg` `#f3f4f1` / `#151a17` | under everything |
| Panel | `--card` `#ffffff` / `#222924`, 1 px `--line`, `--radius-lg`, `--shadow-panel` (flat) | one per question |
| Claim | `--fg` `#1d2420` / `#e4e9e4` | the claim, question headings, links |
| Detail and evidence | `--muted` `#5f6a63` / `#9aa59d` | the rest of the sentence, labels, captions, notes |
| Wrong now | `--danger` (`--error`) `#b4352a` / `#ef7b6f` | the 3 px rule of a high finding; failed marks; flakes after a fix |
| Waiting on you | `--needs-you` (`--you`) `#7a3fb0` / `#c9a2ef` | the rule and bar of a finding that waits on you (the board's one violet meaning) |
| Worked, fixed | `--accent` `#2f6b4f` / `#7cc39d` | worked marks, fixed bugs, the fix line; the window's current choice |
| Partly, open, more than usual | `--p1` `#8f5d12` / `#e2b05a` | mixed marks, open bugs, the "now" bar of a wait or a cost |
| No outcome, usual | `--border` `#7c857e` / `#6f7a72` | marks with no outcome yet, the "usual" bar |

| Type role | Size | Treatment |
|---|---|---|
| Page title "Insights" | `--text-2xl` 20 px | semibold, `--tracking-tight` (the page-head pattern) |
| Page sentence | `--text-md` 14 px | regular, `--muted` |
| Question heading | `--text-xl` 18 px (16 px under 1024) | semibold, `--fg`, in the margin, sticky |
| Finding sentence | `--text-lg` 16 px, line height 1.5, at most 70ch (14 px on a phone) | the claim semibold `--fg`, the detail regular `--muted` |
| Evidence | `--text-sm` 13 px labels; slugs in `--font-mono` `--text-xs` | `--muted` labels, `--fg` underlined links |
| Trace caption | `--text-2xs` 11 px, `--font-figures` tabular | `--muted` |
| Notes, closing line | `--text-xs` / `--text-sm` | `--muted` |

### 2.2 Layout concept

A page of sentences, read like an answer sheet: the three questions run
down the left margin as headings, each question's findings sit beside it
in one flat panel, and every finding has the same anatomy, left to right
and top to bottom: **trace | claim, detail | evidence ... action**.
Left-aligned, one reading column of at most 70 characters for the
sentences.

```
 1440
 ServicePM  Board Roadmap Squads [Insights] Knowledge     Project servicepm ▾  Inbox 17 ...
 ───────────────────────────────────────────────────────────────────────────────────────────
 Insights                                                  [This sprint|Last 3 sprints|All sprints]
 5 things worth a look in the last 3 sprints (Sprint 16 to Sprint 18).

 What keeps        ┌─────────────────────────────────────────────────────────────────────┐
 going wrong       ┃ ●✕●○✕          The problem "Board requests hidden from the PM by a  │
 (sticky)          ┃ 5 attempts,    list filter" has needed 5 attempts (2 failed,        │
                   ┃ oldest first   2 worked); the latest, on 28 Nov, failed: "pm ..."   │
                   ┃                Knowledge base board-requests-hidden-from-pm         │
                   ┃                Tasks cli-fixes-s12, request-wait-…, … and 2 more [File a task]
                   ├─────────────────────────────────────────────────────────────────────┤
                   │ ●✕●✕●●✕●◐      The problem "Board header overflows at widths ..."  │
                   │ ...                                                   [File a task]│
                   ├─────────────────────────────────────────────────────────────────────┤
                   │ 16 QA bugs have no label, parent task or related task ... (note)    │
                   └─────────────────────────────────────────────────────────────────────┘
                   Where the work gets stuck and what it cost: nothing stands out.

   ┃ = 3 px rule, high severity only (brick; violet when it waits on you)
   trace column 128 px | sentence column up to 70ch | action at the end of the evidence row
```

```
 390
 Board  Squads [Insights]  ⏷  ∿                 ●
 ─────────────────────────────────────────────────
 Insights
 5 things worth a look in the last 3 sprints
 (Sprint 16 to Sprint 18).
 [ This sprint | Last 3 sprints | All sprints ]   full width, 44 px

 What keeps going wrong
 ┌───────────────────────────────────────────────┐
 ┃ The problem "Board requests hidden from the   │  claim first
 ┃ PM by a list filter" has needed 5 attempts    │
 ┃ (2 failed, 2 worked); the latest, on 28 Nov,  │
 ┃ failed: "pm request wait and needs_pm ..."    │
 ┃ ●✕●○✕  5 attempts, oldest first              │  the trace under it
 ┃ Knowledge base board-requests-hidden-from-pm  │
 ┃ Tasks cli-fixes-s12, request-wait-causes,     │
 ┃ the-pm-can-miss-… and 2 more                  │
 ┃ [            File a task            ]         │  full width, 44 px
 ├───────────────────────────────────────────────┤
 │ ...                                           │
 └───────────────────────────────────────────────┘
 Where the work gets stuck and what it cost:
 nothing stands out.
```

From 641 to 1023 px the question heading moves above its panel (16 px)
and the finding keeps its trace column.

### 2.3 Principles (what makes this page itself)

1. **The sentence is the unit, and it stays one sentence.** The engine's
   sentences have one shape: a claim, then "; " and the detail. The claim
   is set semibold in `--fg`, the detail in regular `--muted`, in the
   same paragraph. The eye gets the claim; a reader gets one sentence.
2. **Evidence is drawn small, once.** Each finding has one trace in the
   margin: its evidence in order (attempts, flakes around a fix, bugs
   open and fixed, worker runs, lead stops) or "now against usual" (a
   wait, a cost). It is what makes "came back" visible: ●✕●✕●●✕●◐ is a
   problem that keeps returning, at a glance, before a word is read. This
   is the one bold element.
3. **Severity is a rule, not a pill.** High (wrong or waiting now): a
   3 px rule on the left, brick, or violet when it waits on you. Medium:
   nothing. Low (history worth knowing): the claim steps back to
   `--muted` regular. Ranking does the rest: the engine already orders by
   severity and score.
4. **Quiet everywhere else.** No tiles, no icons per kind, no counts on
   the headings, no chart axes. Flat panels as on every other page.

### 2.4 A finding, in detail

Reading order (DOM, keyboard and screen reader): claim, trace, evidence,
action. Visually the trace sits to the left of the claim at 641 px and
up; it is an image with a full text label and holds nothing focusable, so
the focus order still matches what you see (links, then the button).

- **Markup.** Each question is a `<section aria-labelledby>` with an `h3`;
  its findings are an `<ol>` (they are ranked) of `<li>`s; the claim is a
  `<p>` with an id; the trace is `role="img"` with an `aria-label` such
  as "5 attempts, oldest first: worked, failed, worked, no outcome yet,
  failed."; a high finding's sentence starts with hidden words "Wrong
  now:" or "Waiting on you:", so the rule is not colour or shape alone.
- **Evidence.** One line per kind, a muted word and then links: Knowledge
  base (the entry, `/kb#entry=SLUG`), Tasks (each opens the task's sheet
  over this page, as Activity does), Triage (`#41`), Request (`#31`),
  Squad (its board). The first 3 of each kind show; the rest fold behind
  "and N more", a button (`aria-expanded`) that shows them inline, moves
  focus to the first one it showed and becomes "fewer". The engine's
  evidence order is kept (see 5.4: newest first).
- **Action.** One button, the engine's: "File a task" or "Ask the PM", a
  default button (not primary: five green buttons would be a wall),
  `aria-describedby` the claim so it is never just "File a task" out of
  context. File a task opens the board's New task dialog filled in with
  the action's title, detail, labels and priority; Ask the PM opens the
  board's Ask the PM box with the question filled in. Nothing is sent
  until you confirm there.
- **After acting** (the finding stays where it is: the problem is still
  true; what changes is the action row):
  - a task was filed and is open: "Filed as `SLUG` on 29 Nov." and the
    task's status badge (the board's chip: Backlog, In progress, In review,
    Blocked); no button.
  - that task is done and the finding still shows: "`SLUG` was done on 28
    Nov, and this still shows." and a "File another task" button.
  - the PM was asked and has not replied: "You asked the PM on 29 Nov
    (request #52); waiting for a reply."
  - the PM replied: "The PM answered request #49 on 28 Nov:" and the
    reply's first 240 characters as a quote (2 px `--line` rule, as a
    card's note), the request linked for the rest.

### 2.5 The traces, per kind

| Kind | Trace | Caption |
|---|---|---|
| `came_back` | one mark per attempt, oldest first, the last 9: ● worked (accent), ✕ failed (danger), ◐ partly (p1), ○ no outcome (border) | "9 attempts, oldest first" |
| `flaky_test` | a line with a dot per flake; a vertical accent line at the fix; dots before it muted, after it danger | "2 flakes after the fix" (or "5 flakes" with no fix) |
| `bug_area` | one mark per bug in filing order: ● fixed, ○ open (p1), ○ open P0 (danger, thicker) | "4 bugs, 2 open" |
| `sent_back` | one mark per worker run: ✕ failed, – abandoned, ● passed, ○ running | "4 worker runs" |
| `lead_stopped` | ✕ per early stop | "3 early stops" |
| `rework_rate` | (same as bugs: a mark per task that ran, filled when it needed more than one run) | "6 of 10 reworked" |
| `stuck_task`, `stuck_request` | two bars on one linear scale: now (violet when on you, else p1), usual (border) | "Waiting 2 d, usual 3 h" |
| `sprint_*`, `squad_*` | the same two bars | "31 h, usual 9 h" / "$14, usual $3.10" |

Shapes differ by outcome, so no mark is told apart by colour alone. The
bars are linear on purpose: "16 times the usual" should look like it.

### 2.6 What happens to the bugs and flaky tests panel

The user liked it because it was about real problems, not averages. Its
successor says more in less room:

- a flaky test that **came back after its fix** is a high finding with
  the fix drawn in its trace (the old panel listed test names and a
  status);
- bugs are **grouped by the area they hit** (label, parent, related task)
  with the open ones named in the sentence and drawn in the trace (the
  old panel counted bugs per sprint and a median time to fix);
- problems that needed **many attempts**, from the knowledge base, which
  the old page never looked at, and tasks **sent back** with the PM's
  reason;
- each with the one action that moves it: file the task, or ask the PM.

## 3. States

| State | What shows | Mock |
|---|---|---|
| Findings (today) | page sentence, the questions with findings, notes in their panel, the closing line for the hidden questions | `#state=today` |
| All three questions | three panels, every severity, every trace family | `#state=rich` |
| Nothing stands out | the title, the window control and one line, with a button to widen the window; notes under it, small | `#state=none` with `window=sprint`, `3`, `all` |
| After acting | the action rows replaced as in 2.4 | `#state=acted` |
| Loading (first time, or a new window) | the head; the page sentence reads "Looking through the last 3 sprints…"; the previous findings stay until the new ones arrive | not mocked |
| Error | the board's own notice band ("Could not load …", it retries); the last findings stay | not mocked |
| All projects | "Insights are per project. Pick one in the Project menu." under the title | not mocked |
| A poll | re-renders only when the payload changed (by finding id); an open "and N more" and the focus survive | (build) |

**The closing line (decision 2).** A question with nothing to say has no
section. But the page says, in one muted line after the last panel, what
it looked at and found nothing for: "Where the work gets stuck and what
it cost: nothing stands out." Without it, a page that answers one of three
promised questions reads as broken or unfinished, and you cannot tell "we
looked and it is fine" from "this part is not built". When a hidden
question could not be looked at fully, its note joins that line: "What it
cost: nothing stands out. Too little history to compare time and money:
fewer than 5 earlier sprints."

**Notes.** A note is not a finding. A note about a question shown sits at
the foot of that question's panel in `--text-xs` muted ("16 QA bugs have
no label ..."); a note about a hidden question joins the closing line;
with no findings at all, notes sit small under the one line. They never
get a heading of their own.

**The window.** A quiet segmented control at the right of the title
(full width under the sentence on a phone): This sprint, Last 3 sprints
(the default, as the engine's), All sprints; kept in the global pref
`board.insights` (`{window}`), so it follows you. "Nothing stands out"
for each:

- This sprint: "Nothing stands out in Sprint 18." [Look at the last 3 sprints]
- Last 3: "Nothing stands out in the last 3 sprints (Sprint 16 to Sprint 18)." [Look at all sprints]
- All: "Nothing stands out in all sprints." (no button)
- No sprint started yet (the engine's window is all time): "Nothing stands out so far."

Stuck findings are about now in every window, so they do not change with
it; the control says nothing about that (it would be a label for a
detail).

## 4. Copy

Every string the page adds; the findings' sentences, evidence and action
titles come from the engine as they are.

| Where | String |
|---|---|
| Page title | Insights |
| Page sentence | `N thing(s) worth a look in {window.label}.` |
| Page sentence, loading | `Looking through {window.label}…` |
| Window control (group name "Time window") | This sprint · Last 3 sprints · All sprints |
| Question headings | the engine's titles: What keeps going wrong · Where the work gets stuck · What it cost |
| No findings | `Nothing stands out in {window.label}.` / `Nothing stands out so far.` |
| Widen button | Look at the last 3 sprints · Look at all sprints |
| Closing line | `{Title} and {title}: nothing stands out.` / `{Title}: nothing stands out.` (+ ` {note}`) |
| All projects | Insights are per project. Pick one in the Project menu. |
| Evidence labels | Knowledge base · Task / Tasks · Triage · Request / Requests · Squad / Squads |
| Fold | `and N more` / `fewer` |
| Hidden severity words | Wrong now: · Waiting on you: |
| Trace captions | see 2.5 |
| Trace labels (screen readers) | `5 attempts, oldest first: worked, failed, ….` · `Flakes on 16 Nov, …; fixed on 24 Nov by SLUG, 2 flakes since.` · `Bugs in the order QA filed them: fixed, open, ….` · `4 worker runs, oldest first: failed, ….` · `3 early stops in the window` · `Waiting 2 d so far, against 3 h usually.` · `31 h this time, against 9 h usually.` |
| Actions | File a task · Ask the PM · File another task |
| After filing | `Filed as SLUG on 29 Nov.` + status badge |
| Filed task done | `SLUG was done on 28 Nov, and this still shows.` |
| Asked, waiting | `You asked the PM on 29 Nov (request #52); waiting for a reply.` |
| Answered | `The PM answered request #49 on 28 Nov:` + the reply's start |
| Toasts (the board's) | `Task filed: SLUG` (with Open) · `Sent to the PM` |
| Error | the board's notice: `Could not load the findings: {reason}. Trying again.` |
| Shortcut help (existing G then N) | Insights: what keeps going wrong, where work gets stuck, what it cost |

## 5. Review of the plan against the brief

The plugin's second step: where the first draft was the default for any
"insights" page, and what changed.

| First draft | Why it was a default | Revised to |
|---|---|---|
| Three cards side by side, one per question, a big count on top ("5 things go wrong") | The stock dashboard: big number, small label, three equal cards, whatever the content; with today's data two cards would be empty or hidden and one would hold five long sentences in a third of the width | Questions as margin headings, findings in a reading column; no counts on headings |
| A severity pill (High / Medium / Low) on every finding and an icon per kind (bug, flake, clock, coin) | Badges and icons say the same thing on every row and become wallpaper; the brief named both | High gets one rule (brick, or violet when it waits on you), low steps back to muted, medium has nothing; no icons, the trace carries the kind |
| Bold the whole sentence, or split it into a title and a paragraph | A title over a paragraph breaks "one plain sentence"; all-bold has no hierarchy | Claim semibold `--fg`, detail regular `--muted`, one paragraph (first tried: both `--fg`, which read as five slabs of bold in the screenshot; the detail went muted) |
| Actions in a right-hand column, aligned with the first line | Looks tidy, but the button comes visually before the evidence while it comes after it for the keyboard | The action ends the evidence row: claim, evidence, action in both orders |
| All task links shown | Ten mono slugs make a paragraph longer than the sentence | First 3, then "and N more" inline |
| Notes in a "Notes" box at the bottom | A heading for small print; it reads as a fourth section | A note sits with its question (panel foot, or the closing line) |
| A primary (green) button per finding | Five accent buttons compete with the board's one primary per form | Default buttons; the primary is in the dialog they open |
| Sparkline charts per finding | A chart per row is the statistics the user rejected | The trace: only the evidence the sentence names, in order, no axes |
| An empty state with an illustration and a paragraph | The empty-state default; the goal says one line | One line, and a button to widen the window |

The bold element after the review is the trace; everything else is the
board's existing vocabulary (panels, chips, buttons, the needs-you
violet, the alert rule).

## 6. Decisions taken here

1. **One action per finding, the engine's suggestion.** Offering both
   File a task and Ask the PM on every row doubles the buttons and the
   choice; the other route is one click away (the task sheet or `C`).
2. **A finding stays in place after you act.** It is still true; the
   action row says what was done. Moving acted findings to a "being
   handled" group would reorder the page under you and hide the reply.
3. **The window is a global pref** with the engine's default (3 sprints).
4. **Task links open the task sheet over the page**, so you return to
   the findings with Esc.
5. **Sentences at 16 px** (14 on a phone): this page is read, not
   glanced at; the board's 14 px is for cards.
6. **No dismiss.** Not in the goal. The engine's ids are stable, so a
   later "Hide this" can key on them.

## 7. For you to decide

1. **The trace.** Keep the small drawing of each finding's evidence
   (attempts, flakes around a fix, bugs, runs, now against usual)?
   *Recommendation: yes.* It is what makes "came back" visible at a
   glance, and the flaky-test trace is the clearest improvement on the
   panel you liked. It needs a small engine addition (`evidence.trail`,
   5.4). Without it the page is sentences only (the mock's "Traces: Off").
2. **The closing line for questions with nothing to say.** One muted line
   ("Where the work gets stuck and what it cost: nothing stands out.") or
   nothing at all? *Recommendation: the line.* It is not a section, and
   it tells "looked and found nothing" from "not looked at".
3. **After acting, stay or move.** The finding stays in its place with
   what was done (filed task and its status, or the PM's reply), or moves
   to the bottom of its question? *Recommendation: stay.* Its rank is
   about the problem, which is still there; the reply is read where the
   question was asked.

## 8. What the build needs from the engine and the payload

All additive; no migration.

1. **`followup` per finding** (the after-acting state). The page files a
   task with `source: "insight:<finding id>"` on the task's add event (as
   the roadmap does with `roadmap:<id>`) and asks the PM with the same
   `source` on the `request_add` event. The engine then returns, per
   finding, the newest one: `{kind: "task", slug, status, created, done}`
   or `{kind: "request", id, status: waiting|answered, created, replied,
   reply}` (the PM's latest reply, first 240 characters, masked as
   requests are). `pm insights` prints it under the finding ("filed:
   SLUG, backlog" / "asked: request #52, waiting"). A done task with the
   finding still holding is how "File another task" appears.
2. **`evidence.trail`** (decision 1): `came_back`: the attempts' outcomes
   and dates in order (already loaded); `flaky_test`: the sightings' dates
   and the fix (date, task), plus the window's start and end; `bug_area`:
   each bug open or fixed, and P0; `sent_back`: each run's outcome;
   `lead_stopped`: each stop's date and reason; waits and costs need
   nothing (`counts` has the value and the usual).
3. **`claim` and `detail`** (the sentence's two halves, `sentence` kept
   as their join), so the page does not split on "; " itself. Every kind
   has that shape today except `rework_rate` (it uses ": ") and
   `lead_stopped` without tasks left (one clause: all claim).
4. **Evidence order:** `evidence.tasks` most relevant first (for
   `came_back`, the newest attempt's task first), since the page shows 3.
5. **Notes as objects** `{question, text}`, so a note sits with its
   question; `pm insights` keeps printing `note: TEXT`.
6. **Window pref.** `board.insights` gains `window` (`sprint`, `3`,
   `all`); the old `range` and `by` keys go with the old page.

## 9. For the build task

- Replace `insights.js`, `insights-view.js`, `insights-charts.js`,
  `insights-geom.js`, `insights-over.js` and the body of
  `css/540-insights.css` (keep its header-link rules: where the Insights
  link shows is unchanged). `GET /api/insights` and the old tests go with
  the page; `pm stats` stays.
- The mock's `insights.css` is written as the real stylesheet would be
  (tokens only, contrast comments); `mock.js` shows the rendering rules
  but is not the module to ship (the build uses `el()`, the board's
  dialogs, `announce()` and the poll).
- "Compare sprints in Insights" under the sprint strip should become
  "See what stands out in Insights" or go: the page no longer compares
  sprints.
- Check at 390, 1024 and 1440, light and dark, with `PM_BROWSER_TESTS=1`;
  the "and N more" button is an inline control in a line of links (WCAG
  2.5.8's inline exception), every other control is 24 px, 44 px on touch.

## 10. Screenshots

Taken from the mock with headless Chrome (1440 x 900 at 1x, 390 x 844 at
2x, light and dark, full page) for each state; they are in the task
report, not in the repo. Before: `scripts/board_shots.py --path /insights`
on the demo board shows the old page (four KPI tiles and six chart panels).
