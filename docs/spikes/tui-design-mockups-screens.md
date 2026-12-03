# pm tui design: every mockup

The companion of [the spike](tui-design-mockups.md) (task `tui-design-mockups`): what `pm tui` draws today, and every screen of the three designs (Board, an opened task, Ask the PM with a question waiting on you and the compose box, Roadmap, the `?` help) at exactly 80x24 and 160x45, plus each Board at 80x24 without colour and without Unicode. The colour legends name what is coloured, bold or reversed; section 2 of the spike gives the palette, the marks and the ASCII stand-ins, and section 6 the actions and keys. Content is the seeded demo project of `scripts/board_shots.py`; ages are illustrative. Every mockup block was checked to be exactly its stated width and height.

## Today

The seeded project is `scripts/board_shots.py`'s `seed()` and `seed_roadmap()` (sprint "Board polish" with 29 tasks, 12 of them waiting on you, 4 runs open, a roadmap with 4 goals and a dialogue), plus one structured question on a task, one comment and two requests (one waiting on your answer to the assistant). The rows below are `tui_render.render(state, width, height, colour=False)` exactly as returned, from `main` for Board and Roadmap and from `pm/tui-ask` for Ask the PM. With colour on, the only difference is the first row (black on cyan, bold) and the last row (black on white).

Board, 80x24:

```text
SkillPM | Board | demo

Sprint: Board polish
Needs you (12) [1/12]
> Empty-state copy (2) | Waiting on a decision from you.
Running now (4) [1/4]
  #1 since 2026-12-03T04:18:22Z | Phone layout for lanes
Blocked (7) [1/7]
  Search tasks by title
In progress 5  Review 5  Done 7
Backlog (5) [1/5]
  Worker model per squad
  Retro summary when a sprint closes, with carried and rework counts (2)
  Sprint picker on the board (2)
  Retro summary when a sprint closes, with carried and rework counts
  Faster ready-task query (2)
↑↓ Move   ←→ Lanes   Enter Open   s Sprint   p Project   v Task
Squads, Insights, Knowledge, Settings  pm serve --status





Live   ? Help   q Quit
```

Board, 160x45 (lanes side by side from 112 columns):

```text
SkillPM | Board | demo

Sprint: Board polish
Needs you (12) [1/12]
> Empty-state copy (2) | Waiting on a decision from you.
Running now (4) [1/4]
  #1 since 2026-12-03T04:18:22Z | Phone layout for lanes
Blocked (7) [1/7]
  Search tasks by title
Backlog (5) [1/5]                      | In progress (5) [1/5]                  | Review (5) [1/5]                      | Done (7) [1/7]
  Worker model per squad               |   Validate squad scopes (2)            |   Migrate legacy sprint notes         |   Event log pagination
  Retro summary when a sprint closes,  |   Board favicon                        |   Dark theme tokens                   |   Status --all summary
  Sprint picker on the board (2)       |   Phone layout for lanes (2)           |   Priority badge contrast             |   Merge conflict hint (2)
  Retro summary when a sprint closes,  |   Validate squad scopes                |   Migrate legacy sprint notes (2)     |   Run history in the task detail
  Faster ready-task query (2)          |   Card drag between lanes (2)          |   Owner filter                        |   Long titles wrap cleanly on narrow
                                       |                                        |                                       |   Merge conflict hint
                                       |                                        |                                       |   Run history in the task detail (2)
↑↓ Move   ←→ Lanes   Enter Open   s Sprint   p Project   v Task
Squads, Insights, Knowledge, Settings  pm serve --status

























Live   ? Help   q Quit
```

Enter on the Needs-you row (the answer form), then `v` on a task (the detail), then `?`:

```text
SkillPM | Board | demo

Empty-state copy (2)
Question 1/1
Waiting on a decision from you.

1 [ ] Answer it | Write your answer in the box; the PM goes on with it.
2 [ ] Hand it back to the PM | The PM decides without you and goes on.

Your words

Lines 1–9 of 9
Number Choose  e Your words  ←→ Question  Enter Send  Esc Back










Live   ? Help   q Quit
```

```text
SkillPM | Board | demo

Retro summary when a sprint closes, with carried and rework counts
t06-retro-summary-when-a-spr | Backlog

Detail
Demo task 6.

Notes
No notes.

Thread
you | 2026-12-03T04:18:22Z
Keep the carried count, drop the chart.
Lines 1–12 of 12
↑↓ Scroll   Esc Back







Live   ? Help   q Quit
```

```text
SkillPM | Board | demo

Keyboard shortcuts
  b   Board
  a   Ask the PM
  r   Roadmap
  ?   Toggle help
  Esc Close help
  q   Quit














Live   ? Help   q Quit
```

Roadmap, and its dialogue (`d`):

```text
SkillPM | Roadmap | demo

> 1. #1 [planned] Phone layout polish | Sprint Phones (planned)
  2. #2 [approved] Offline reading
  3. #3 [proposed] Edits made offline
  4. #4 [proposed] Shared boards for small teams
↑↓ Select   Enter Goal   v Vision
p Approve   x Remove   m Move   z Undo
d Dialogue  w Write  f Answer  h Removed














Live   ? Help   q Quit
```

```text
SkillPM | Roadmap | demo

Product owner
Message 4 of 4
  owner (2026-12-03T04:18:22Z): I proposed four goals in order, phones first,
and one suggestion of mine. I left out a server rewrite: nothing in your vision
needs it.
↑↓ Read  ←→ Messages  Esc Goals
w Write   f Answer   s Start or retry














Live   ? Help   q Quit
```

Ask the PM (branch `pm/tui-ask`): the list, a request opened, then `e` to answer:

```text
SkillPM | Ask the PM | demo

n New request   Enter Open
↑/↓ Select request
> #2  Why did the run on t05 fail twice yesterday?
  Waiting on your answer
  #1  Add a dark theme to the terminal app as well
  Waiting <1 min | No PM check yet















Live   ? Help   q Quit
```

```text
SkillPM | Ask the PM | demo

↑/↓ Scroll   Esc Requests   e Answer
#2  Waiting on your answer
You asked
Why did the run on t05 fail twice yesterday?
Assistant questions
1. Look at both failed runs or only the last one?















Live   ? Help   q Quit
```

```text
SkillPM | Ask the PM | demo

←/→ Question   1–4 Choose   o Other
Ctrl+G Send answers   Esc Cancel
↑/↓ Scroll   Ctrl+B/R Switch screen
Question 1 of 1 | Choose one
Look at both failed runs or only the last one?
1 [ ] Both — Compare the two transcripts
2 [ ] Last only — Faster
Other













Live
```

## Design A: Panes

### Board

80x24. Focus on Needs you, first question selected; its choices are on the right.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2          demo › Board polish  ● live 
╔═ Needs you 12 ═══════════════════════╗┌─ Needs you · tui-layout-choice ──────┐
║› Pick the terminal app's layout… asks║│ Pick the terminal app's layout before│
║  Priority badge contrast       merge?║│ the design pass starts               │
║  Owner filter                  merge?║│ Blocked · P1 · you · Board polish    │
║  Keyboard shortcuts for lanes… decide║│                                      │
║  Empty-state copy (2)          decide║│ The PM asks, 12m ago:                │
║  Board favicon                  yours║│ Which layout should the terminal app │
║  Validate squad scopes          yours║│ use?                                 │
╚══════════════════════════ 1 of 12 ↓ ═╝│                                      │
┌─ Board polish · 29 tasks ────────────┐│  1 ( ) Panes                         │
│▾ In progress 5                       ││        List left, detail right       │
│  ▶ P0 Validate squad scopes (2)    ● ││  2 ( ) Columns                       │
│  ▶ P1 Board favicon                ● ││        Four lanes side by side       │
│    … 3 more                          ││  3 ( ) Table                         │
│▾ Review 5                            ││        One dense table               │
│  ◆ P0 Migrate legacy sprint notes    ││  e     Your own words…               │
│    … 4 more                          ││                                      │
│▸ Blocked 7                           ││ Nothing is sent until you press      │
│▸ Backlog 5                           ││ Enter.                               │
│▸ Done 7                              ││                                      │
│                                      ││                                      │
└───────────────────────── Space Fold ─┘└──────────────────────────────────────┘
 ↑↓ Move  Tab Pane  1-3 Choose  e Words  Enter Send  / Filter  n Ask PM  ? Keys 
```

Colour: `[b Board]` reverse and bold; `•1` and `•2` magenta bold; "demo › Board polish" dim; `● live` green (yellow while reconnecting, red when stopped). The Needs you pane's double border and title bold, "Needs you 12" magenta. The `›` row reverse video across the pane. Kind words (asks, merge?, decide, yours) dim. Marks: `▶` blue, `◆` magenta, `✖` red, `○` dim, `●` green. Group headings bold, "… 2 more" dim. On the right: the question bold, option numbers bold, a picked option `(•)` green. Key bar: keys bold, words plain.

The same Board with no colour and no Unicode:

```text
 [b Board]  a Ask the PM *1   r Roadmap *2          demo > Board polish  @ live 
+= Needs you 12 =======================++- Needs you - tui-layout-choice ------+
#> Pick the terminal app's layout~ asks#| Pick the terminal app's layout before|
#  Priority badge contrast       merge?#| the design pass starts               |
#  Owner filter                  merge?#| Blocked - P1 - you - Board polish    |
#  Keyboard shortcuts for lanes~ decide#|                                      |
#  Empty-state copy (2)          decide#| The PM asks, 12m ago:                |
#  Board favicon                  yours#| Which layout should the terminal app |
#  Validate squad scopes          yours#| use?                                 |
+========================== 1 of 12 v =+|                                      |
+- Board polish - 29 tasks ------------+|  1 ( ) Panes                         |
|v In progress 5                       ||        List left, detail right       |
|  + P0 Validate squad scopes (2)    @ ||  2 ( ) Columns                       |
|  + P1 Board favicon                @ ||        Four lanes side by side       |
|    ~ 3 more                          ||  3 ( ) Table                         |
|v Review 5                            ||        One dense table               |
|  * P0 Migrate legacy sprint notes    ||  e     Your own words~               |
|    ~ 4 more                          ||                                      |
|> Blocked 7                           || Nothing is sent until you press      |
|> Backlog 5                           || Enter.                               |
|> Done 7                              ||                                      |
|                                      ||                                      |
+------------------------- Space Fold -++--------------------------------------+
 ^v Move  Tab Pane  1-3 Choose  e Words  Enter Send  / Filter  n Ask PM  ? Keys 
```

Still told apart: the focused pane by its `=` border; the selected row by reverse video and `>`; status by `o + * x v`, needs you by `!`, a running task by `@`; priority by its text, P0, P1 or P2; the current screen by `[ ]` in the tab bar.

160x45. Every Needs-you question fits; a Running now pane; the tasks pane gains owner and squad columns; the merge question's options sit on one row each with what they do.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2                                                                                          demo › Board polish  ● live 
╔═ Needs you 12 ═════════════════════════════════════════╗┌─ Needs you · Priority badge contrast ──────────────────────────────────────────────────────────────┐
║  Pick the terminal app's layout before the design… asks║│ Priority badge contrast                                                t23-priority-badge-contrast │
║› Priority badge contrast                         merge?║│ Review · P1 · you · Board polish · web · perf · branch pm/t23-priority-badge-contrast              │
║  Owner filter                                    merge?║│                                                                                                    │
║  Keyboard shortcuts for lanes (2)                decide║│ The PM asks, 4m ago: Merge this?                                                                   │
║  Empty-state copy (2)                            decide║│  1 ( ) Merge it          The PM merges pm/t23-priority-badge-contrast into main and closes the ta… │
║  Board favicon                                    yours║│  2 ( ) Send it back      Back to a worker with what to change. Say what in the box.                │
║  Validate squad scopes                            yours║│  3     Look at it first  Opens the task and its changes. Nothing is sent.                          │
║  Retro summary when a sprint closes, with carrie… yours║│  4 ( ) Drop the work     Throws away the unmerged commits on pm/t23-priority-badge-contrast and c… │
║  gc dry-run output                               decide║│  e     Your own words…                                                                             │
║  Empty-state copy                                decide║│                                                                                                    │
║  Faster ready-task query (2)                      yours║│ ─ Detail ───────────────────────────────────────────────────────────────────────────────────────── │
║  Auto-push pause banner (2)                      decide║│ Demo task 23.                                                                                      │
╚════════════════════════════════════════════ all shown ═╝│                                                                                                    │
┌─ Running now · 4 runs, 3 slots ────────────────────────┐│ ─ Runs 1 ───────────────────────────────────────────────────────────────────────────────────────── │
│  ● Validate squad scopes (2)            #1 opus · 6 min││ #1  opus  finished ok  2026-12-03 04:18  1 commit on pm/t23-priority-badge-contrast                │
│  ● Board favicon                        #1 opus · 6 min││                                                                                                    │
│  ● Card drag between lanes (2)          #1 opus · 6 min││ ─ Thread ───────────────────────────────────────────────────────────────────────────────────────── │
│  ● Phone layout for lanes (sprint Late… #1 opus · 6 min││ No comments yet.                                                                                   │
│                                                        ││                                                                                                    │
└────────────────────────────────────────────────────────┘│                                                                                                    │
┌─ Board polish · 29 tasks · 7 done ─────────────────────┐│                                                                                                    │
│▾ In progress 5                                         ││                                                                                                    │
│  ▶ P0 Validate squad scopes (2)          pm          ● ││                                                                                                    │
│  ▶ P1 Board favicon                      you    web  ● ││                                                                                                    │
│  ▶ P1 Phone layout for lanes (2)         pm     web    ││                                                                                                    │
│  ▶ P2 Validate squad scopes              you    core   ││ ┌─ Comment ──────────────────────────────────────────────────────────────────────────────────────┐ │
│  ▶ P2 Card drag between lanes (2)        worker core ● ││ │c  Write a comment… (Enter posts, Ctrl+O new line)                                              │ │
│▾ Review 5                                              ││ │                                                                                                │ │
│  ◆ P0 Migrate legacy sprint notes        pm            ││ └────────────────────────────────────────────────────────────────────────────────────────────────┘ │
│  ◆ P1 Dark theme tokens                  pm     web    ││                                                                                                    │
│  ◆ P1 Priority badge contrast            you    web    ││                                                                                                    │
│  ◆ P1 Migrate legacy sprint notes (2)    pm     web    ││                                                                                                    │
│  ◆ P2 Owner filter                       you    core   ││                                                                                                    │
│▾ Blocked 7                                             ││                                                                                                    │
│  ✖ P0 Search tasks by title              pm            ││                                                                                                    │
│  ✖ P0 Empty-state copy (2)               worker        ││                                                                                                    │
│    … 5 more                                            ││                                                                                                    │
│▾ Backlog 5                                             ││                                                                                                    │
│  ○ P0 Worker model per squad             worker        ││                                                                                                    │
│  ○ P0 Retro summary when a sprint close… pm            ││                                                                                                    │
│  ○ P1 Sprint picker on the board (2)     pm     web    ││                                                                                                    │
└────────────────────────────────── s Sprint  p Project ─┘└────────────────────────────────────────────────────────────────────────────────────────────────────┘
 ↑↓ Move  Tab Next pane  1-4 Choose  e Your words  Enter Send  z Take back  S Status  P Priority  c Comment  / Filter  n Ask the PM  ? All keys  q Quit         
```

Colour as at 80x24. "Running now · 4 runs, 3 slots" heading bold; each run's `●` green (red if it failed). Option 4 ("Drop the work") red, because it asks to throw work away and confirms first. Section rules (`─ Detail ─`) dim.

### An opened task

80x24: Enter on a task zooms the detail to the full width. The task's own Needs-you question is on top.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2          demo › Board polish  ● live 
╔═ t06-retro-summary-when-a-spr ═══════════════════════════════════════════════╗
║ Retro summary when a sprint closes, with carried and rework counts           ║
║ Backlog · P2 · you · Board polish · core · bug · ux +3                       ║
║                                                                              ║
║ The PM asks, 1d ago: This is yours: what next?                               ║
║  1 ( ) Done                    Moves it to Done; the PM hears about it.      ║
║  2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.       ║
║  3 ( ) Keep it                 It stays with you and leaves this list until… ║
║                                                                              ║
║ ─ Detail ─────────────────────────────────────────────────────────────────── ║
║ Demo task 6.                                                                 ║
║                                                                              ║
║ ─ Notes ──────────────────────────────────────────────────────────────────── ║
║ No notes.                                                                    ║
║                                                                              ║
║ ─ Thread 1 ───────────────────────────────────────────────────────────────── ║
║ you · 2026-12-03 04:18                                                       ║
║ Keep the carried count, drop the chart.                                      ║
║                                                                              ║
║ ─ Runs ───────────────────────────────────────────────────────────────────── ║
║ No runs yet.                                                                 ║
╚═════════════════════════════════════════════════════════ Lines 1-19 of 21 ↓ ═╝
 ↑↓ Scroll  1-3 Choose  S Status  P Priority  A Owner  c Comment  Esc Back  ? … 
```

Colour: the double border bold; meta line dim except "Backlog" (default) and "P2" (dim); "The PM asks" magenta; option numbers bold; section rules dim; "you" in the thread bold.

160x45: the list stays on the left; the task pane has focus; `S` opened the status menu; a comment is being typed.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2                                                                                          demo › Board polish  ● live 
┌─ Board polish · 29 tasks · 7 done ─────────────────────┐╔═ Task · t06-retro-summary-when-a-spr ══════════════════════════════════════════════════════════════╗
│▾ In progress 5                                         │║ Retro summary when a sprint closes, with carried and rework counts                                 ║
│  ▶ P0 Validate squad scopes (2)          pm          ● │║ t06-retro-summary-when-a-spr · Backlog · P2 · you · Board polish · core · bug · found-by-worker · …║
│  ▶ P1 Board favicon                      you    web  ● │║                                                                                                    ║
│  ▶ P1 Phone layout for lanes (2)         pm     web    │║ The PM asks, 1d ago: This is yours: what next?                                                     ║
│  ▶ P2 Validate squad scopes              you    core   │║  1 ( ) Done                    Moves it to Done; the PM hears about it┌─ Move to ──────────────┐   ║
│  ▶ P2 Card drag between lanes (2)        worker core ● │║  2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.│ b  Backlog  (now)      │   ║
│▾ Review 5                                              │║  3 ( ) Keep it                 It stays with you and leaves this list │ i  In progress         │   ║
│  ◆ P0 Migrate legacy sprint notes        pm            │║  e     Your own words…                                                │ r  Review              │   ║
│  ◆ P1 Dark theme tokens                  pm     web    │║                                                                       │ d  Done                │   ║
│  ◆ P1 Priority badge contrast            you    web    │║ ─ Detail ─────────────────────────────────────────────────────────────│ x  Blocked             │── ║
│  ◆ P1 Migrate legacy sprint notes (2)    pm     web    │║ Demo task 6.                                                          │ Esc Cancel             │   ║
│  ◆ P2 Owner filter                       you    core   │║                                                                       └────────────────────────┘   ║
│▾ Blocked 7                                             │║ ─ Notes ────────────────────────────────────────────────────────────────────────────────────────── ║
│  ✖ P0 Search tasks by title              pm            │║ No notes.                                                                                          ║
│  ✖ P0 Empty-state copy (2)               worker        │║                                                                                                    ║
│  ✖ P1 Keyboard shortcuts for lanes (2)   you    web    │║ ─ Thread 1 ─────────────────────────────────────────────────────────────────────────────────────── ║
│  ✖ P1 Pick the terminal app's layout be… you           │║ you · 2026-12-03 04:18                                                                             ║
│  ✖ P2 Empty-state copy                   worker core   │║ Keep the carried count, drop the chart.                                                            ║
│  ✖ P2 gc dry-run output                  you    core   │║                                                                                                    ║
│  ✖ P2 Auto-push pause banner (2)         worker core   │║ ─ Runs ─────────────────────────────────────────────────────────────────────────────────────────── ║
│▾ Backlog 5                                             │║ No runs yet.                                                                                       ║
│  ○ P0 Worker model per squad             worker        │║                                                                                                    ║
│  ○ P0 Retro summary when a sprint close… pm            │║                                                                                                    ║
│  ○ P1 Sprint picker on the board (2)     pm     web    │║                                                                                                    ║
│› ○ P2 Retro summary when a sprint close… you    core   │║                                                                                                    ║
│  ○ P2 Faster ready-task query (2)        you    core   │║                                                                                                    ║
│▸ Done 7                                                │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║ ┌─ Comment as you ───────────────────────────────────────────────────────────────────────────────┐ ║
│                                                        │║ │Also keep the rework count.│                                                                    │ ║
│                                                        │║ │                                                                                                │ ║
│                                                        │║ │Enter posts   Ctrl+O New line   Esc Keeps the draft                                             │ ║
│                                                        │║ └────────────────────────────────────────────────────────────────────────────────────────────────┘ ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
└────────────────────────────────── s Sprint  p Project ─┘╚════════════════════════════════════════════════════════════════════════════════════════════════════╝
 ↑↓ Scroll  S Status  P Priority  A Owner  c Comment  1-3 Choose  e Your words  z Take back  Esc Back to the list  ? All keys                                   
```

Colour: the menu box bold border over the pane; its current value "(now)" dim; the key letters bold. The comment box's text cursor `│` is the terminal's cursor (shown, blinking) while you type.

### Ask the PM

80x24: request #2 waits on your answer to the assistant; its choices are in the conversation pane. The "Ask the PM" box under it is where `n` puts you.

```text
  b Board  [a Ask the PM •1]  r Roadmap •2                         demo  ● live 
╔═ Requests 2 ═══════════════════╗┌─ #2 · Why did the run on t05 fail… ────────┐
║› #2 Why did the run on t05 fai…║│ #2 · Waiting on your answer · asked 9 min …│
║    Waiting on your answer      ║│                                            │
║                                ║│ You asked                                  │
║  #1 Add a dark theme to the te…║│   Why did the run on t05 fail twice yester…│
║    Waiting 2 min | No PM check…║│                                            │
║                                ║│ The assistant asks (round 1 of 3)          │
║                                ║│   Look at both failed runs or only the last│
║                                ║│   one?                                     │
║                                ║│                                            │
║                                ║│  1 ( ) Both                                │
║                                ║│         Compare the two transcripts        │
║                                ║│  2 ( ) Last only                           │
║                                ║│         Faster                             │
║                                ║│  o     Other…                              │
║                                ║│                                            │
║                                ║└────────────────────────────────────────────┘
║                                ║┌─ Ask the PM ───────────────────────────────┐
║                                ║│ n  Ask the PM something new…               │
║                                ║│                                            │
║                                ║│ Enter sends · Ctrl+O new line              │
╚════════════════════════ n New ═╝└────────────────────────────────────────────┘
 ↑↓ Move  Tab Pane  1-2 Choose  o Other  Enter Send  n New request  ? Keys      
```

Colour: "Waiting on your answer" magenta; "The assistant asks" bold; `•1` badge magenta; the compose box's placeholder text dim.

160x45: writing a new request; the compose box has focus.

```text
  b Board  [a Ask the PM •1]  r Roadmap •2                                                                                                         demo  ● live 
┌─ Requests 2 · 1 waits on you ──────────────────────────┐┌─ #2 · Why did the run on t05 fail twice yesterday? ────────────────────────────────────────────────┐
│› #2  Why did the run on t05 fail twice yesterday?    9m││ #2 · Waiting on your answer · asked 9 min ago                                                      │
│       Waiting on your answer                           ││                                                                                                    │
│                                                        ││ You asked                                                                                          │
│  #1  Add a dark theme to the terminal app as well    2m││   Why did the run on t05 fail twice yesterday?                                                     │
│       Waiting 2 min | No PM check yet                  ││                                                                                                    │
│                                                        ││ The assistant asks (round 1 of 3)                                                                  │
│                                                        ││   Look at both failed runs or only the last one?                                                   │
│                                                        ││                                                                                                    │
│                                                        ││  1 ( ) Both       Compare the two transcripts                                                      │
│                                                        ││  2 ( ) Last only  Faster                                                                           │
│                                                        ││  o     Other…                                                                                      │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        ││                                                                                                    │
│                                                        │└────────────────────────────────────────────────────────────────────────────────────────────────────┘
│                                                        │╔═ Ask the PM · new request ═════════════════════════════════════════════════════════════════════════╗
│                                                        │║ Show me the failing step of each run, and tell me whether the                                      ║
│                                                        │║ retry would have passed on main.│                                                                  ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║                                                                                                    ║
│                                                        │║ Enter Send   Ctrl+O New line   Esc Keep the draft and leave                                        ║
│                                                        │║                                                                                                    ║
└────────────────────────────────── ↑↓ Move  Enter Open ─┘╚═════════════════════════════════════════════════════════════════════════════════════ 142 of 16000 ═╝
 Typing: Enter Send  Ctrl+O New line  Esc Leave (draft kept)  ·  outside the box: ↑↓ Move  1-2 Choose  o Other  n New  b/a/r Screens  ? All keys                
```

Colour: the compose box's double border bold; its counter dim, yellow above 90 % of the limit.

### Roadmap

80x24: proposed goal #3 selected, its detail and the product owner's last message on the right, the vision under the list.

```text
  b Board   a Ask the PM •1  [r Roadmap •2]                        demo  ● live 
╔═ Goals 4 · 2 to approve ═══════════╗┌─ Goal #3 ──────────────────────────────┐
║▾ Proposed 2                        ║│ Edits made offline                     │
║› 3. Edits made offline   to approve║│ #3 · position 3 · proposed             │
║  4. Shared boards for s… to approve║│                                        │
║▾ Approved 1                        ║│ Goal                                   │
║  2. Offline reading       PM saw it║│   Edits wait and merge when the server │
║▾ Planned 1                         ║│   is back.                             │
║  1. Phone layout pol… Sprint Phones║│                                        │
║▸ Removed 1                         ║│ Why                                    │
║                                    ║│   Suggestion: the next step after      │
║                                    ║│   reading offline.                     │
║                                    ║└────────────────── p Approve  x Remove ─┘
╚════════════════════════════════════╝┌─ Product owner · idle ─────────────────┐
┌─ Vision ───────────────────────────┐│ Product owner                          │
│ In the next three months: the      ││   I proposed four goals in order,      │
│ board works offline, it is         ││   phones first, and one suggestion of  │
│ comfortable on a phone, and a      ││   mine. I left out a server rewrite:   │
│ small team can share it.           ││   nothing in your vision needs it.     │
│                                    ││                                        │
│                                    ││ w  Write to the product owner…         │
│                                    ││                                        │
└─────────────────────────── e Edit ─┘└──────────────────────────── 4 of 4 ←→ ─┘
 ↑↓ Move  p Approve  x Remove  m Move  w Write  d Dialogue  Tab Pane  ? Keys    
```

Colour: "to approve" magenta (it waits on you); "PM saw it" green; "Sprint Phones" dim; "Proposed", "Approved", "Planned" headings bold; "Product owner · idle" dim ("working" blue, "failed" red).

160x45: goals, the selected goal and the whole dialogue side by side.

```text
  b Board   a Ask the PM •1  [r Roadmap •2]                                                                                                        demo  ● live 
╔═ Goals 4 · 2 to approve ═════════════════════════╗┌─ Goal #3 · Edits made offline ─────────────────┐┌─ Product owner · idle ─────────────────────────────────┐
║▾ Proposed 2                                      ║│ Edits made offline                             ││ You                                                    │
║› 3. Edits made offline                 to approve║│ #3 · position 3 · proposed                     ││   Phones matter most: I check the board on the train.  │
║  4. Shared boards for small teams      to approve║│                                                ││                                                        │
║▾ Approved 1                                      ║│ Goal                                           ││ Product owner                                          │
║  2. Offline reading                     PM saw it║│   Edits wait and merge when the server is back.││   Asks: Offline for reading only, or for edits too?    │
║▾ Planned 1                                       ║│                                                ││   (Reading first / Edits too)                          │
║  1. Phone layout polish             Sprint Phones║│ Why                                            ││                                                        │
║▸ Removed 1                                       ║│   Suggestion: the next step after reading      ││ You                                                    │
║                                                  ║│   offline.                                     ││   Answered: Reading first                              │
║                                                  ║│                                                ││                                                        │
║                                                  ║│ Not approved yet: the PM plans only            ││ Product owner                                          │
║                                                  ║│ approved goals.                                ││   I proposed four goals in order, phones first, and    │
╚═════════════════════════════════ m Move  z Undo ═╝│                                                ││   one suggestion of mine. I left out a server rewrite: │
┌─ Vision ─────────────────────────────────────────┐│ p  Approve                                     ││   nothing in your vision needs it.                     │
│ In the next three months: the board works        ││ x  Remove (kept in Removed)                    ││                                                        │
│ offline, it is comfortable on a phone, and a     ││ m  Move up, down or to a position              ││                                                        │
│ small team can share it.                         ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                │└──────────────────────────────────── Messages 1-4 of 4 ─┘
│                                                  ││                                                │┌─ Write ────────────────────────────────────────────────┐
│                                                  ││                                                ││ w  Write to the product owner…                         │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││                                                        │
│                                                  ││                                                ││ Enter Send · Ctrl+O New line · s Start or retry        │
│                                                  ││                                                ││                                                        │
└───────────────────────────────────────── e Edit ─┘└────────────────────────────────────────────────┘└────────────────────────────────────────────────────────┘
 ↑↓ Move  Enter Goal  p Approve  u Unapprove  x Remove  m Move  z Undo  w Write  f Answer  s Start or retry  e Edit vision  h Removed  Tab Pane  ? All keys     
```

### Help

80x24: `?` opens the keys of the screen you are on over it; the key bar keeps showing how to close.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2          demo › Board polish  ● live 
╔═ Needs you 12 ═══════════════════════╗┌─ Needs you · tui-layout-choice ──────┐
║› Pick the terminal app's layout… asks║│ Pick the terminal app's layout before│
║  Prior╔═ Keys · Board ═══════════════════════════════════════════════╗       │
║  Owner║ Everywhere                     Board                         ║ish    │
║  Keybo║   b a r   Switch screen          ↑↓ j k  Move                ║       │
║  Empty║   Tab     Next pane              Enter   Open / send         ║       │
║  Board║   n       Ask the PM             1-9     Choose an answer    ║al app │
║  Valid║   /       Filter the list        e       Your own words      ║       │
╚═══════║   ?       These keys             z       Take back answer    ║       │
┌─ Board║   q       Quit                   S P A   Status/prio/owner   ║       │
│▾ In pr║                                  c       Comment             ║       │
│  ▶ P0 ║ Ask the PM and Roadmap list      s p     Sprint, project     ║       │
│  ▶ P1 ║ their own keys here when         Space   Fold a group        ║       │
│    … 3║ you press ? on them.                                         ║       │
│▾ Revie║                                                              ║       │
│  ◆ P0 ║ Esc or ? Close                                               ║       │
│    … 4║                                                              ║       │
│▸ Block║                                                              ║s      │
│▸ Backl║                                                              ║       │
│▸ Done ╚══════════════════════════════════════════════════════════════╝       │
│                                      ││                                      │
└───────────────────────── Space Fold ─┘└──────────────────────────────────────┘
 Esc Close   ? Close                                                            
```

160x45: all screens' keys in one box.

```text
 [b Board]  a Ask the PM •1   r Roadmap •2                                                                                          demo › Board polish  ● live 
╔═ Needs you 12 ═════════════════════════════════════════╗┌─ Needs you · Priority badge contrast ──────────────────────────────────────────────────────────────┐
║  Pick the terminal app's layout before the design… asks║│ Priority badge contrast                                                t23-priority-badge-contrast │
║› Priority badge contrast                         merge?║│ Review · P1 · you · Board polish · web · perf · branch pm/t23-priority-badge-contrast              │
║  Owner filter                                    merge?║│                                                                                                    │
║  Keyboard shortcuts for lanes (2)                decide║│ The PM asks, 4m ago: Merge this?                                                                   │
║  Empty-state c╔═ All keys ═══════════════════════════════════════════════════════════════════════════════════════════════════════════════════╗closes the ta… │
║  Board favicon║ Everywhere                     Board                          Ask the PM                     Roadmap                         ║               │
║  Validate squa║   b a r   Switch screen          ↑↓ j k  Move                   n       New request            p u     Approve/unapprove     ║               │
║  Retro summary║   Tab     Next pane              Enter   Open / send            1-4 o   Choose, other          x       Remove a goal         ║ontrast and c… │
║  gc dry-run ou║   n       Ask the PM             1-9     Choose an answer       Enter   Send                   m z     Move, undo move       ║               │
║  Empty-state c║   /       Filter the list        e       Your own words         Ctrl+O  New line               w f     Write, answer         ║               │
║  Faster ready-║   ?       These keys             z       Take back answer       R       Retry failed one       s       Start or retry        ║────────────── │
║  Auto-push pau║   q       Quit                   S P A   Status/prio/owner      z       Drop its new tasks     e       Edit the vision       ║               │
╚═══════════════║                                  c       Comment                                               h R     Removed, restore      ║               │
┌─ Running now ·║                                  s p     Sprint, project                                                                     ║────────────── │
│  ● Validate sq║                                  Space   Fold a group                                                                        ║               │
│  ● Board favic║                                                                                                                              ║               │
│  ● Card drag b║ The key bar at the bottom always shows the keys for the pane you are in. Writes that cannot be                               ║────────────── │
│  ● Phone layou║ taken back (merge, drop the work, remove a goal) ask you first.                                                              ║               │
│               ║                                                                                                                              ║               │
└───────────────║ Esc or ? Close                                                                                                               ║               │
┌─ Board polish ║                                                                                                                              ║               │
│▾ In progress 5║                                                                                                                              ║               │
│  ▶ P0 Validate║                                                                                                                              ║               │
│  ▶ P1 Board fa╚══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════╝               │
│  ▶ P1 Phone layout for lanes (2)         pm     web    ││                                                                                                    │
│  ▶ P2 Validate squad scopes              you    core   ││ ┌─ Comment ──────────────────────────────────────────────────────────────────────────────────────┐ │
│  ▶ P2 Card drag between lanes (2)        worker core ● ││ │c  Write a comment… (Enter posts, Ctrl+O new line)                                              │ │
│▾ Review 5                                              ││ │                                                                                                │ │
│  ◆ P0 Migrate legacy sprint notes        pm            ││ └────────────────────────────────────────────────────────────────────────────────────────────────┘ │
│  ◆ P1 Dark theme tokens                  pm     web    ││                                                                                                    │
│  ◆ P1 Priority badge contrast            you    web    ││                                                                                                    │
│  ◆ P1 Migrate legacy sprint notes (2)    pm     web    ││                                                                                                    │
│  ◆ P2 Owner filter                       you    core   ││                                                                                                    │
│▾ Blocked 7                                             ││                                                                                                    │
│  ✖ P0 Search tasks by title              pm            ││                                                                                                    │
│  ✖ P0 Empty-state copy (2)               worker        ││                                                                                                    │
│    … 5 more                                            ││                                                                                                    │
│▾ Backlog 5                                             ││                                                                                                    │
│  ○ P0 Worker model per squad             worker        ││                                                                                                    │
│  ○ P0 Retro summary when a sprint close… pm            ││                                                                                                    │
│  ○ P1 Sprint picker on the board (2)     pm     web    ││                                                                                                    │
└────────────────────────────────── s Sprint  p Project ─┘└────────────────────────────────────────────────────────────────────────────────────────────────────┘
 Esc Close   ? Close                                                                                                                                            
```

Colour: the box's double border bold; section headings bold; keys bold. The content comes from the same table as the key bar, so the two can never disagree.

## Design B: Lanes

### Board

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                              demo 
 Board polish  █████░░░░░░░░░░░░░░░ 7/29 done · 4 running · 7 blocked           
╔═ ◉ Needs you 12 ═════════════════════════════════════════════════════════════╗
║ Pick the terminal app's layout before the design pass starts — Which layout… ║
║    1 Panes   2 Columns   3 Table   e Your words   Enter Send                 ║
╚═══════════════════════════════════════════════════════ [ ] Question 1 of 12 ═╝
  Backlog 5 │▌In progress 5▐│ Review 5 │ Done 7 │ Blocked 7                     
› ▶ P0 Validate squad scopes (2)                                                
        pm · ● run 1 · 6 min                                                    
                                                                                
  ▶ P1 Board favicon                                                            
        you · web · ● run 1 · 6 min · ◉ needs you                               
                                                                                
  ▶ P1 Phone layout for lanes (2)                                               
        pm · web                                                                
                                                                                
  ▶ P2 Validate squad scopes                                                    
        you · core · ◉ needs you                                                
                                                                                
  ▶ P2 Card drag between lanes (2)                                              
        worker · core · ● run 1 · 6 min                                         
                                                                                
                                                                                
 ←→ Lane  ↑↓ Card  Enter Open  < > Move card  1-3 Answer  [ ] Question  ? Keys  
```

Colour: the tab `▌Board▐` reverse and bold; the band's bar green for done, dim for the rest; "4 running" green, "7 blocked" red. The strip's double border and "◉ Needs you 12" magenta bold; choice numbers bold. The current lane tab reverse. Card marks and priorities as in A; the selected card's first line reverse; meta line dim, its "● run 1" green and "◉ needs you" magenta.

No colour and no Unicode:

```text
 SkillPM  [Board]   Ask the PM 1    Roadmap 2                              demo 
 Board polish  #####............... 7/29 done - 4 running - 7 blocked           
+= ! Needs you 12 =============================================================+
# Pick the terminal app's layout before the design pass starts - Which layout~ #
#    1 Panes   2 Columns   3 Table   e Your words   Enter Send                 #
+======================================================= [ ] Question 1 of 12 =+
  Backlog 5 |[In progress 5]| Review 5 | Done 7 | Blocked 7                     
> + P0 Validate squad scopes (2)                                                
        pm - @ run 1 - 6 min                                                    
                                                                                
  + P1 Board favicon                                                            
        you - web - @ run 1 - 6 min - ! needs you                               
                                                                                
  + P1 Phone layout for lanes (2)                                               
        pm - web                                                                
                                                                                
  + P2 Validate squad scopes                                                    
        you - core - ! needs you                                                
                                                                                
  + P2 Card drag between lanes (2)                                              
        worker - core - @ run 1 - 6 min                                         
                                                                                
                                                                                
 <> Lane  ^v Card  Enter Open  < > Move card  1-3 Answer  [ ] Question  ? Keys  
```

Still told apart: the current tab and lane by `[ ]`; the strip by its `=` border; the selected card by reverse video and `>`; status and priority as in A.

160x45:

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                                                                                                              demo 
 Sprint Board polish  ██████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done  ·  4 running (3 slots)  ·  7 blocked  ·  5 in review  ·  s Sprint  p Project      
╔═ ◉ Needs you 12 ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
║ › Pick the terminal app's layout before the design pass starts — Which layout should the terminal app use?                                           12m ago ║
║   Priority badge contrast — Merge this?                                                                                                               4m ago ║
║   Owner filter — Merge this?                                                                                                                          1h ago ║
║                                                                                                                                                              ║
║    1 Panes   2 Columns   3 Table   e Your words   Enter Send                                                                                                 ║
╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════ [ ] Question 1 of 12 ═╝
 Blocked 7 ▸ ✖ Search tasks by title  ✖ Empty-state copy (2)  ✖ Keyboard shortcuts for lanes (2)  ✖ Pick the terminal app's layout before the design pass start…
┌─ ○ Backlog 5 ────────────────────────┐╔═ ▶ In progress 5 ════════════════════╗┌─ ◆ Review 5 ─────────────────────────┐┌─ ✓ Done 7 ───────────────────────────┐
│  ○ P0 Worker model per squad         │║› ▶ P0 Validate squad scopes (2)      ║│  ◆ P0 Migrate legacy sprint notes    ││  ✓ P0 Event log pagination           │
│        worker                        │║        pm · ● run 1 · 6 min          ║│        pm                            ││        worker                        │
│                                      │║                                      ║│                                      ││                                      │
│  ○ P0 Retro summary when a sprint    │║  ▶ P1 Board favicon                  ║│  ◆ P1 Dark theme tokens              ││  ✓ P0 Status --all summary           │
│        closes, with carried and rewo…│║        you · web · ● run 1 · 6 min ·…║│        pm · web                      ││        pm                            │
│        pm                            │║                                      ║│                                      ││                                      │
│                                      │║  ▶ P1 Phone layout for lanes (2)     ║│  ◆ P1 Priority badge contrast        ││  ✓ P0 Merge conflict hint (2)        │
│  ○ P1 Sprint picker on the board (2) │║        pm · web                      ║│        you · web · ◉ needs you       ││        worker                        │
│        pm · web                      │║                                      ║│                                      ││                                      │
│                                      │║  ▶ P2 Validate squad scopes          ║│  ◆ P1 Migrate legacy sprint notes (… ││  ✓ P1 Run history in the task detail │
│  ○ P2 Retro summary when a sprint    │║        you · core · ◉ needs you      ║│        pm · web                      ││        you · web                     │
│        closes, with carried and rewo…│║                                      ║│                                      ││                                      │
│        you · core · ◉ needs you      │║  ▶ P2 Card drag between lanes (2)    ║│  ◆ P2 Owner filter                   ││  ✓ P1 Long titles wrap cleanly on    │
│                                      │║        worker · core · ● run 1 · 6 m…║│        you · core · ◉ needs you      ││        narrow screens without…       │
│  ○ P2 Faster ready-task query (2)    │║                                      ║│                                      ││        pm · web                      │
│        you · core · ◉ needs you      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││  ✓ P2 Merge conflict hint            │
│                                      │║                                      ║│                                      ││        worker · core                 │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││  ✓ P2 Run history in the task detail │
│                                      │║                                      ║│                                      ││        (2)                           │
│                                      │║                                      ║│                                      ││        you · core                    │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
│                                      │║                                      ║│                                      ││                                      │
└──────────────────────────────────────┘╚══════════════════════════════════════╝└──────────────────────────────────────┘└──────────────────────────────────────┘
 ←→ Lane  ↑↓ Card  Enter Open  < > Move card to the next lane  S P A Status, priority, owner  1-3 Answer  [ ] Question  / Filter  n Ask the PM  ? All keys      
```

Colour: the focused lane's double border bold, its heading mark in the lane's colour (blue `▶`, magenta `◆`, green `✓`, dim `○`). Blocked line: `✖` red.

### An opened task

80x24: the sheet covers the board.

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                              demo 
 B╔═ Task ═══════════════════════════════════════════════════════════════════╗  
╔═║ Retro summary when a sprint closes, with carried and rework counts       ║═╗
║ ║ t06-retro-summary-when-a-spr · Backlog · P2 · you · Board polish · core  ║ ║
║ ║                                                                          ║ ║
╚═║ ◉ The PM asks, 1d ago: This is yours: what next?                         ║═╝
  ║  1 ( ) Done                    Moves it to Done; the PM hears about it.  ║  
› ║  2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.   ║  
  ║  3 ( ) Keep it                 It stays with you and leaves this list u… ║  
  ║                                                                          ║  
  ║ ─ Detail ─────────────────────────────────────────────────────────────── ║  
  ║ Demo task 6.                                                             ║  
  ║                                                                          ║  
  ║ ─ Notes ──────────────────────────────────────────────────────────────── ║  
  ║ No notes.                                                                ║  
  ║                                                                          ║  
  ║ ─ Thread 1 ───────────────────────────────────────────────────────────── ║  
  ║ you · 2026-12-03 04:18                                                   ║  
  ║ Keep the carried count, drop the chart.                                  ║  
  ║                                                                          ║  
  ║                                                                          ║  
  ║                                                                          ║  
  ╚═══════════════════════════════════════════════════════ Lines 1-18 of 21 ═╝  
 ↑↓ Scroll  1-3 Choose  S Status  P Priority  c Comment  Esc Close  ? Keys      
```

160x45: the sheet takes the right 76 columns; the lanes stay visible on the left.

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                                                                                                              demo 
 Sprint Board polish  ██████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done  ·  4 r╔═ Task ═══════════════════════════════════════════════════════════════════╗
╔═ ◉ Needs you 12 ══════════════════════════════════════════════════════════════════║ Retro summary when a sprint closes, with carried and rework counts       ║
║ › Pick the terminal app's layout before the design pass starts — Which layout shou║ t06-retro-summary-when-a-spr · Backlog · P2 · you · Board polish · core  ║
║   Priority badge contrast — Merge this?                                           ║                                                                          ║
║   Owner filter — Merge this?                                                      ║ ◉ The PM asks, 1d ago: This is yours: what next?                         ║
║                                                                                   ║  1 ( ) Done                    Moves it to Done; the PM hears about it.  ║
║    1 Panes   2 Columns   3 Table   e Your words   Enter Send                      ║  2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.   ║
╚═══════════════════════════════════════════════════════════════════════════════════║  3 ( ) Keep it                 It stays with you and leaves this list u… ║
 Blocked 7 ▸ ✖ Search tasks by title  ✖ Empty-state copy (2)  ✖ Keyboard shortcuts f║                                                                          ║
┌─ ○ Backlog 5 ────────────────────────┐╔═ ▶ In progress 5 ════════════════════╗┌─ ◆║ ─ Detail ─────────────────────────────────────────────────────────────── ║
│  ○ P0 Worker model per squad         │║› ▶ P0 Validate squad scopes (2)      ║│  ◆║ Demo task 6.                                                             ║
│        worker                        │║        pm · ● run 1 · 6 min          ║│   ║                                                                          ║
│                                      │║                                      ║│   ║ ─ Notes ──────────────────────────────────────────────────────────────── ║
│  ○ P0 Retro summary when a sprint    │║  ▶ P1 Board favicon                  ║│  ◆║ No notes.                                                                ║
│        closes, with carried and rewo…│║        you · web · ● run 1 · 6 min ·…║│   ║                                                                          ║
│        pm                            │║                                      ║│   ║ ─ Thread 1 ───────────────────────────────────────────────────────────── ║
│                                      │║  ▶ P1 Phone layout for lanes (2)     ║│  ◆║ you · 2026-12-03 04:18                                                   ║
│  ○ P1 Sprint picker on the board (2) │║        pm · web                      ║│   ║ Keep the carried count, drop the chart.                                  ║
│        pm · web                      │║                                      ║│   ║                                                                          ║
│                                      │║  ▶ P2 Validate squad scopes          ║│  ◆║ ─ Runs ───────────────────────────────────────────────────────────────── ║
│  ○ P2 Retro summary when a sprint    │║        you · core · ◉ needs you      ║│   ║ No runs yet.                                                             ║
│        closes, with carried and rewo…│║                                      ║│   ║                                                                          ║
│        you · core · ◉ needs you      │║  ▶ P2 Card drag between lanes (2)    ║│  ◆║ ─ Labels ─────────────────────────────────────────────────────────────── ║
│                                      │║        worker · core · ● run 1 · 6 m…║│   ║ bug · found-by-worker · needs design · perf · ux                         ║
│  ○ P2 Faster ready-task query (2)    │║                                      ║│   ║                                                                          ║
│        you · core · ◉ needs you      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║                                                                          ║
│                                      │║                                      ║│   ║ ┌─ Comment as you ─────────────────────────────────────────────────────┐ ║
│                                      │║                                      ║│   ║ │ Also keep the rework count.│                                         │ ║
│                                      │║                                      ║│   ║ │                                                                      │ ║
│                                      │║                                      ║│   ║ │                                                                      │ ║
│                                      │║                                      ║│   ║ │ Enter Post   Ctrl+O New line   Esc Keep the draft                    │ ║
│                                      │║                                      ║│   ║ └──────────────────────────────────────────────────────────────────────┘ ║
└──────────────────────────────────────┘╚══════════════════════════════════════╝└───╚══════════════════════════════════════════════════════════════════════════╝
 ↑↓ Scroll  1-3 Choose  e Your words  S Status  P Priority  A Owner  c Comment  z Take back  Esc Close the sheet  ? All keys                                    
```

Colour: the sheet's double border bold; the lanes behind it dim (A_DIM over the whole area) so the sheet reads as the top layer.

### Ask the PM

80x24: one request at a time, as a chat thread; `[` and `]` change request; the compose box is always at the bottom.

```text
 SkillPM   Board   ▌Ask the PM 1▐   Roadmap 2                              demo 
 ‹ [  #2 Why did the run on t05 fail twice yesterday?   1 of 2  ] ›             
 Waiting on your answer                                                         
 You · 9 min ago                                                                
   Why did the run on t05 fail twice yesterday?                                 
                                                                                
 ┌─ The assistant asks · round 1 of 3 ────────────────────────────────────────┐ 
 │ Look at both failed runs or only the last one?                             │ 
 │  1 ( ) Both                                                                │ 
 │  2 ( ) Last only                                                           │ 
 │  o     Other…                                                              │ 
 │                                                                            │ 
 └─────────────────────────────────────────────────── 1-2 Choose  Enter Send ─┘ 
                                                                                
                                                                                
                                                                                
                                                                                
                                                                                
┌─ Ask the PM ─────────────────────────────────────────────────────────────────┐
│ Ask the PM something new…                                                    │
│                                                                              │
│ Enter Send · Ctrl+O New line                                                 │
└──────────────────────────────────────────────────────────────────────────────┘
 [ ] Request  1-2 Choose  o Other  Enter Send  n Write  ↑↓ Scroll  ? Keys       
```

160x45: the request list on the left, the thread and compose box on the right.

```text
 SkillPM   Board   ▌Ask the PM 1▐   Roadmap 2                                                                                                              demo 
┌─ Requests 2 ─────────────────────────────┐┌─ #2 · Why did the run on t05 fail twice yesterday? ──────────────────────────────────────────────────────────────┐
│› #2 Why did the run on t05 fail twice …  ││  Waiting on your answer · asked 9 min ago                                                                        │
│    Waiting on your answer                ││                                                                                                                  │
│                                          ││  You · 9 min ago                                                                                                 │
│  #1 Add a dark theme to the terminal a…  ││    Why did the run on t05 fail twice yesterday?                                                                  │
│    Waiting 2 min | No PM check yet       ││                                                                                                                  │
│                                          ││  ┌─ The assistant asks · round 1 of 3 ────────────────────────────────────────────────────────────────────────┐  │
│                                          ││  │ Look at both failed runs or only the last one?                                                             │  │
│                                          ││  │  1 ( ) Both       Compare the two transcripts                                                              │  │
│                                          ││  │  2 ( ) Last only  Faster                                                                                   │  │
│                                          ││  │  o     Other…                                                                                              │  │
│                                          ││  └─────────────────────────────────────────────────────────────────────────────────── 1-2 Choose  Enter Send ─┘  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││                                                                                                                  │
│                                          ││ ╔═ Ask the PM ═════════════════════════════════════════════════════════════════════════════════════════════════╗ │
│                                          ││ ║ Show me the failing step of each run, and tell me whether the retry                                          ║ │
│                                          ││ ║ would have passed on main.│                                                                                  ║ │
│                                          ││ ║                                                                                                              ║ │
│                                          ││ ║                                                                                                              ║ │
│                                          ││ ║ Enter Send   Ctrl+O New line   Esc Keep the draft                                                            ║ │
│                                          ││ ║                                                                                                              ║ │
│                                          ││ ╚═══════════════════════════════════════════════════════════════════════════════════════════════ 142 of 16000 ═╝ │
└──────────────────────────── [ ] Request ─┘└──────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
 Typing: Enter Send  Ctrl+O New line  Esc Leave the box (draft kept)  ·  outside: [ ] Request  1-2 Choose  o Other  n Write  R Retry  ? All keys                
```

Colour: the assistant's question card border magenta (it waits on you); "You" bold; compose box placeholder dim.

### Roadmap

80x24: state tabs (Proposed, Approved, Planned, Removed) with goal cards; the dialogue is a drawer at the bottom (`d` opens it full height).

```text
 SkillPM   Board    Ask the PM 1   ▌Roadmap 2▐                             demo 
 Vision: In the next three months: the board works offline, it is comfortable   
 on a phone, and a small team can share it.                                     
 ▌Proposed 2▐│ Approved 1 │ Planned 1 │ Removed 1                               
 › #3 Edits made offline                                                        
     Edits wait and merge when the server is back.                              
     p Approve · x Remove                                                       
                                                                                
   #4 Shared boards for small teams                                             
     Two or three people work on one board.                                     
     p Approve · x Remove                                                       
                                                                                
                                                                                
                                                                                
                                                                                
                                                                                
                                                                                
┌─ Product owner · idle ───────────────────────────────────────────────────────┐
│ Product owner                                                                │
│   I proposed four goals in order, phones first, and one suggestion of mine.  │
│   I left out a server rewrite: nothing in your vision needs it.              │
│ w Write  f Answer  d Open the dialogue                                       │
└───────────────────────────────────────────────────────────────────── d Open ─┘
 ←→ State  ↑↓ Goal  p Approve  x Remove  m Move  w Write  d Dialogue  ? Keys    
```

160x45: three columns of goal cards and the dialogue.

```text
 SkillPM   Board    Ask the PM 1   ▌Roadmap 2▐                                                                                                             demo 
 Vision: In the next three months: the board works offline, it is comfortable on a phone, and a small team can share it.                                        
╔═ Proposed 2 ═══════════════════════╗┌─ Approved 1 ───────────────────────┐┌─ Planned 1 ────────────────────────┐┌─ Product owner · idle ─────────────────────┐
║› #3 Edits made offline             ║│  #2 Offline reading                ││  #1 Phone layout polish            ││ You                                        │
║    Edits wait and merge when the   ║│    The board opens and reads       ││    Every view is comfortable at 390││   Phones matter most: I check the board on │
║    server is back.                 ║│    without the server.             ││    px.                             ││   the train.                               │
║    p Approve · x Remove            ║│    PM saw it: after Phones         ││    Sprint Phones (planned)         ││                                            │
║                                    ║│                                    ││                                    ││ Product owner                              │
║  #4 Shared boards for small teams  ║│                                    ││                                    ││   Asks: Offline for reading only, or for   │
║    Two or three people work on one ║│                                    ││                                    ││   edits too?  (Reading first / Edits too)  │
║    board.                          ║│                                    ││                                    ││                                            │
║    p Approve · x Remove            ║│                                    ││                                    ││ You                                        │
║                                    ║│                                    ││                                    ││   Answered: Reading first                  │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││ Product owner                              │
║                                    ║│                                    ││                                    ││   I proposed four goals in order, phones   │
║                                    ║│                                    ││                                    ││   first, and one suggestion of mine. I     │
║                                    ║│                                    ││                                    ││   left out a server rewrite: nothing in    │
║                                    ║│                                    ││                                    ││   your vision needs it.                    │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││                                            │
║                                    ║│                                    ││                                    ││ ┌─ Write ────────────────────────────────┐ │
║                                    ║│                                    ││                                    ││ │ Write to the product owner…            │ │
║                                    ║│                                    ││                                    ││ │                                        │ │
║                                    ║│                                    ││                                    ││ │ Enter Send · Ctrl+O New line           │ │
║                                    ║│                                    ││                                    ││ └────────────────────────────────────────┘ │
╚════════════════════════════════════╝└────────────────────────────────────┘└────────────────────────────────────┘└───────────────────────── s Start or retry ─┘
 ←→ Column  ↑↓ Goal  Enter Open  p Approve  u Unapprove  x Remove  m Move  z Undo  w Write  f Answer  e Edit vision  h Removed  ? All keys                      
```

Colour: "p Approve · x Remove" on proposed cards magenta; "PM saw it" green; "Sprint Phones (planned)" dim.

### Help

A page of its own instead of an overlay.

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                              Keys 
 Keys · press a key to try it, Esc to go back                                   
                                                                                
   Everywhere                                                                   
     b a r   Switch screen                                                      
     Tab     Next pane                                                          
     n       Ask the PM                                                         
     /       Filter the list                                                    
     ?       These keys                                                         
     q       Quit                                                               
                                                                                
   Board                                                                        
     ←→ ↑↓   Lane, card                                                         
     Enter   Open the card                                                      
     < >     Move the card a lane                                               
     1-9 e   Answer, your words                                                 
     [ ]     Previous, next question                                            
     S P A   Status, priority, owner                                            
     c z     Comment, take back                                                 
                                                                                
   Ask the PM and Roadmap: ↓ scroll for more                                    
                                                                                
                                                                                
 ↑↓ Scroll  Esc Back  q Quit                                                    
```

```text
 SkillPM  ▌Board▐   Ask the PM 1    Roadmap 2                                                                                                              Keys 
 Keys · press a key to try it, Esc to go back                                                                                                                   
                                                                                                                                                                
   Everywhere                              Board                                   Ask the PM                              Roadmap                              
     b a r   Switch screen                   ←→ ↑↓   Lane, card                      n       New request                     p u     Approve/unapprove          
     Tab     Next pane                       Enter   Open the card                   1-4 o   Choose, other                   x       Remove a goal              
     n       Ask the PM                      < >     Move the card a lane            Enter   Send                            m z     Move, undo move            
     /       Filter the list                 1-9 e   Answer, your words              Ctrl+O  New line                        w f     Write, answer              
     ?       These keys                      [ ]     Previous, next question         R       Retry failed one                s       Start or retry             
     q       Quit                            S P A   Status, priority, owner         z       Drop its new tasks              e       Edit the vision            
                                             c z     Comment, take back                                                      h R     Removed, restore           
                                                                                                                                                                
   Every compose box: Enter sends, Ctrl+O starts a new line, Esc leaves and keeps the draft.                                                                    
   Writes that cannot be taken back (merge, drop, remove a goal) ask you first.                                                                                 
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
 Esc Back  q Quit                                                                                                                                               
```

## Design C: Command table

### Board

80x24: the table, the question bar for the selected row, a command being typed.

```text
 SkillPM demo  Board polish ████░░░░░░░░░░░░ 7/29  ◉ 12  ● 4  ✖ 7               
 <b>oard <a>sk•1 <r>oadmap•2   <:> command  </> filter  <?> keys                
───────────── tasks(Board polish)[29]  sort:needs,status,priority ──────────────
  ! ST   PRI OWNER  TITLE                                                  AGE R
›◉ BLKD P1 you    Pick the terminal app's layout before the design pass s… 12m  
 ◉ REV  P1 you    Priority badge contrast                                   4m  
 ◉ REV  P2 you    Owner filter                                              1h  
 ◉ BLKD P1 you    Keyboard shortcuts for lanes (2)                          2h  
 ◉ BLKD P0 worker Empty-state copy (2)                                      3h  
 ◉ PROG P1 you    Board favicon                                             6m ●
 ◉ PROG P2 you    Validate squad scopes                                     1h  
 ◉ BACK P2 you    Retro summary when a sprint closes, with carried and re…  1d  
 ◉ BLKD P2 you    gc dry-run output                                         1d  
 ◉ BLKD P2 worker Empty-state copy                                          1d  
 ◉ BACK P2 you    Faster ready-task query (2)                               1d  
 ◉ BLKD P2 worker Auto-push pause banner (2)                                1d  
   PROG P0 pm     Validate squad scopes (2)                                 6m ●
   PROG P2 worker Card drag between lanes (2)                               6m ●
   PROG P1 pm     Phone layout for lanes (2)                                1h  
  … 14 more  (PgDn)                                                             
 ◉ Pick the terminal app's layout before the design pass starts: Which layout s…
   <1> Panes  <2> Columns  <3> Table  <e> your words  <enter> open              
:ne▏eds        Tab completes :needs                                             
 <board> <tasks>                                12 need you · 4 running         
```

Colour: the meter bar green and dim; `◉ 12` magenta, `● 4` green, `✖ 7` red. The table title line dim with its name bold. Column headings bold. `◉` magenta; ST in its status colour (BLKD red, REV magenta, PROG blue, BACK dim, DONE green); P0 red, P1 yellow, P2 dim; AGE dim; `●` green. The selected row reverse. Question bar: `◉` and the question magenta, `<1>` keys bold. Command line: typed text default, the completion hint dim.

No colour and no Unicode:

```text
 SkillPM demo  Board polish ####............ 7/29  ! 12  @ 4  x 7               
 <b>oard <a>sk*1 <r>oadmap*2   <:> command  </> filter  <?> keys                
------------- tasks(Board polish)[29]  sort:needs,status,priority --------------
  ! ST   PRI OWNER  TITLE                                                  AGE R
>! BLKD P1 you    Pick the terminal app's layout before the design pass s~ 12m  
 ! REV  P1 you    Priority badge contrast                                   4m  
 ! REV  P2 you    Owner filter                                              1h  
 ! BLKD P1 you    Keyboard shortcuts for lanes (2)                          2h  
 ! BLKD P0 worker Empty-state copy (2)                                      3h  
 ! PROG P1 you    Board favicon                                             6m @
 ! PROG P2 you    Validate squad scopes                                     1h  
 ! BACK P2 you    Retro summary when a sprint closes, with carried and re~  1d  
 ! BLKD P2 you    gc dry-run output                                         1d  
 ! BLKD P2 worker Empty-state copy                                          1d  
 ! BACK P2 you    Faster ready-task query (2)                               1d  
 ! BLKD P2 worker Auto-push pause banner (2)                                1d  
   PROG P0 pm     Validate squad scopes (2)                                 6m @
   PROG P2 worker Card drag between lanes (2)                               6m @
   PROG P1 pm     Phone layout for lanes (2)                                1h  
  ~ 14 more  (PgDn)                                                             
 ! Pick the terminal app's layout before the design pass starts: Which layout s~
   <1> Panes  <2> Columns  <3> Table  <e> your words  <enter> open              
:ne|eds        Tab completes :needs                                             
 <board> <tasks>                                12 need you - 4 running         
```

Still told apart: the selected row by reverse and `>`; status by the ST words; priority by its text; needs you by `!`.

160x45: more columns (squad, slug) and the split under the table.

```text
 SkillPM  demo  ·  sprint Board polish  ███████░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done                              <b> board  <a> ask the PM •1  <r> roadmap •2  
 ◉ needs you 12   ● running 4 (3 slots)   ✖ blocked 7   ◆ review 5   ▶ in progress 5   ○ backlog 5             <:> command  </> filter  <enter> open  <?> keys  
 board on http://127.0.0.1:8765/  ·  last event 4 s ago                                                                     <1-9> answer the selected question  
───────────────────────────────────────────────────── tasks(Board polish)[29]  sort:needs,status,priority ──────────────────────────────────────────────────────
  ! ST   PRI OWNER  SQD   SLUG                          TITLE                                                                                            AGE RUN
 ◉ BLKD P1  you          tui-layout-choice             Pick the terminal app's layout before the design pass starts                                       12m   
›◉ REV  P1  you    web   t23-priority-badge-contrast   Priority badge contrast                                                                             4m   
 ◉ REV  P2  you    core  t18-owner-filter              Owner filter                                                                                        1h   
 ◉ BLKD P1  you    web   t29-keyboard-shortcuts-for-l  Keyboard shortcuts for lanes (2)                                                                    2h   
 ◉ BLKD P0  worker       t34-empty-state-copy-2        Empty-state copy (2)                                                                                3h   
 ◉ PROG P1  you    web   t17-board-favicon             Board favicon                                                                                       6m  ●
 ◉ PROG P2  you    core  t12-validate-squad-scopes     Validate squad scopes                                                                               1h   
 ◉ BACK P2  you    core  t06-retro-summary-when-a-spr  Retro summary when a sprint closes, with carried and rework counts                                  1d   
 ◉ BLKD P2  you    core  t24-gc-dry-run-output         gc dry-run output                                                                                   1d   
 ◉ BLKD P2  worker core  t09-empty-state-copy          Empty-state copy                                                                                    1d   
 ◉ BACK P2  you    core  t36-faster-ready-task-query   Faster ready-task query (2)                                                                         1d   
 ◉ BLKD P2  worker core  t39-auto-push-pause-banner-2  Auto-push pause banner (2)                                                                          1d   
   PROG P0  pm           t37-validate-squad-scopes-2   Validate squad scopes (2)                                                                           6m  ●
   PROG P2  worker core  t27-card-drag-between-lanes   Card drag between lanes (2)                                                                         6m  ●
   PROG P1  pm     web   t32-phone-layout-for-lanes-2  Phone layout for lanes (2)                                                                          1h   
   REV  P0  pm           t13-migrate-legacy-sprint-no  Migrate legacy sprint notes                                                                         2h   
   REV  P1  pm     web   t08-dark-theme-tokens         Dark theme tokens                                                                                   2h   
   REV  P1  pm     web   t38-migrate-legacy-sprint-no  Migrate legacy sprint notes (2)                                                                     3h   
   BLKD P0  pm           t19-search-tasks-by-title     Search tasks by title                                                                               5h   
   BACK P0  worker       t16-worker-model-per-squad    Worker model per squad                                                                              1d   
   BACK P0  pm           t31-retro-summary-when-a-spr  Retro summary when a sprint closes, with carried and rework counts (2)                              1d   
────────────────────────────────────────────── t23-priority-badge-contrast  (split: Tab to focus, Enter to zoom) ───────────────────────────────────────────────
 Priority badge contrast                                                                    │ Detail                                                            
 Review · P1 · you · Board polish · web · perf · branch pm/t23-priority-badge-contrast      │   Demo task 23.                                                   
                                                                                            │ Runs                                                              
 ◉ The PM asks, 4m ago: Merge this?                                                         │   #1 opus ok 04:18 · 1 commit                                     
 1 ( ) Merge it          The PM merges pm/t23-priority-badge-contrast into main and closes …│ Thread                                                            
 2 ( ) Send it back      Back to a worker with what to change. Say what in the box.         │   No comments yet.                                                
 3     Look at it first  Opens the task and its changes. Nothing is sent.                   │ Commands here                                                     
 4 ( ) Drop the work     Throws away the unmerged commits on pm/t23-priority-badge-contrast…│   :move review|done|backlog…  :comment TEXT                       
 <e> your words   <z> take back after sending                                               │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
                                                                                            │                                                                   
:move ▏                                                                                                                                                         
 <board> <tasks> <t23-priority-badge-contrast>                                                            12 need you · 4 runs open, 1 of them in sprint Later  
```

### An opened task

80x24: Enter shows the task's description full screen (a pager, as `k9s describe`); `:comment` is being typed.

```text
 SkillPM demo  Board polish ████░░░░░░░░░░░░ 7/29  ◉ 12  ● 4  ✖ 7               
 <b>oard <a>sk•1 <r>oadmap•2   <:> command  </> filter  <?> keys                
───────────────── describe(task t06-retro-summary-when-a-spr) ──────────────────
 Retro summary when a sprint closes, with carried and rework counts             
                                                                                
 status    Backlog      priority  P2                                            
 owner     you          squad     core                                          
 sprint    Board polish  labels    bug, found-by-worker, +3                     
                                                                                
 ◉ The PM asks, 1d ago: This is yours: what next?                               
   <1> Done   <2> Hand it back to the PM   <3> Keep it                          
                                                                                
 DETAIL                                                                         
   Demo task 6.                                                                 
 NOTES                                                                          
   No notes.                                                                    
 THREAD (1)                                                                     
   you · 2026-12-03 04:18: Keep the carried count, drop the chart.              
 RUNS                                                                           
   No runs yet.                                                                 
                                                                                
                                                                                
:comment Also keep the rework count.▏                                           
 <board> <tasks> <t06-retro-summary-when-a-spr>         Esc back · S P A · c    
```

160x45: two columns, with the task's history and the commands that work on it.

```text
 SkillPM  demo  ·  sprint Board polish  ███████░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done                              <b> board  <a> ask the PM •1  <r> roadmap •2  
 ◉ needs you 12   ● running 4 (3 slots)   ✖ blocked 7   ◆ review 5   ▶ in progress 5   ○ backlog 5             <:> command  </> filter  <enter> open  <?> keys  
 board on http://127.0.0.1:8765/  ·  last event 4 s ago                                                                     <1-9> answer the selected question  
───────────────────────────────────────────────────────── describe(task t06-retro-summary-when-a-spr) ──────────────────────────────────────────────────────────
 Retro summary when a sprint closes, with carried and rework counts             │ THREAD (1)                                                                    
                                                                                │   you · 2026-12-03 04:18                                                      
 status    Backlog        priority  P2     owner  you                           │   Keep the carried count, drop the chart.                                     
 sprint    Board polish   squad     core   slug   t06-retro-summary-when-a-spr  │                                                                               
 labels    bug, found-by-worker, needs design, perf, ux                         │ RUNS                                                                          
                                                                                │   No runs yet.                                                                
 ◉ The PM asks, 1d ago: This is yours: what next?                               │                                                                               
  1 ( ) Done                    Moves it to Done; the PM hears about it.        │ HISTORY                                                                       
  2 ( ) Hand it back to the PM  The PM picks it up. Say why in the box.         │   04:18  added by pm to Board polish                                          
  3 ( ) Keep it                 It stays with you and leaves this list until s… │   04:18  owner pm → you                                                       
   <e> your words                                                               │   04:18  PM asked: This is yours: what next?                                  
                                                                                │                                                                               
 DETAIL                                                                         │ COMMANDS ON THIS TASK                                                         
   Demo task 6.                                                                 │   :move backlog|in_progress|review|done|blocked                               
                                                                                │   :priority P0|P1|P2                                                          
 NOTES                                                                          │   :owner you|pm|worker                                                        
   No notes.                                                                    │   :comment TEXT                                                               
                                                                                │   :sprint NAME                                                                
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
                                                                                │                                                                               
:move d▏one     done                                                                                                                                            
 <board> <tasks> <t06-retro-summary-when-a-spr>                                        ↑↓ scroll  / search  Esc back  S P A status, priority, owner  c comment  
```

Colour: section names (DETAIL, THREAD) bold; field names dim; command names bold.

### Ask the PM

80x24: a table of requests, the assistant's question for the selected one, and the new-request editor open at the bottom.

```text
 SkillPM demo  Board polish ████░░░░░░░░░░░░ 7/29  ◉ 12  ● 4  ✖ 7               
 <b>oard <a>sk•1 <r>oadmap•2   <:> command  </> filter  <?> keys                
─────────────────────── requests(demo)[2]  sort:waiting ────────────────────────
  ! ID  STATUS                      AGE  REQUEST                                
›◉ #2  Waiting on your answer       9m  Why did the run on t05 fail twice yeste…
   #1  Waiting 2 min | No PM check  2m  Add a dark theme to the terminal app as…
                                                                                
                                                                                
                                                                                
───────────────────── #2 the assistant asks (round 1 of 3) ─────────────────────
 Look at both failed runs or only the last one?                                 
   <1> Both — Compare the two transcripts                                       
   <2> Last only — Faster        <o> other   <enter> send                       
                                                                                
                                                                                
                                                                                
╔═ new request (n) ════════════════════════════════════════════════════════════╗
║ Show me the failing step of each run, and tell me                            ║
║ whether the retry would have passed on main.▏                                ║
║                                                                              ║
║                                                                              ║
║ Enter Send · Ctrl+O New line · Esc Keep draft                                ║
╚══════════════════════════════════════════════════════════════════════════════╝
 <ask> <requests>                                     1 waits on you            
```

```text
 SkillPM  demo  ·  sprint Board polish  ███████░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done                              <b> board  <a> ask the PM •1  <r> roadmap •2  
 ◉ needs you 12   ● running 4 (3 slots)   ✖ blocked 7   ◆ review 5   ▶ in progress 5   ○ backlog 5             <:> command  </> filter  <enter> open  <?> keys  
 board on http://127.0.0.1:8765/  ·  last event 4 s ago                                                                     <1-9> answer the selected question  
─────────────────────────────────────────────────────────────── requests(demo)[2]  sort:waiting ────────────────────────────────────────────────────────────────
  ! ID   STATUS                              AGE   REQUEST                                                                                                      
›◉ #2   Waiting on your answer               9m   Why did the run on t05 fail twice yesterday?                                                                  
   #1   Waiting 2 min | No PM check yet      2m   Add a dark theme to the terminal app as well                                                                  
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
─────────────────────────────────────────────────── #2 Why did the run on t05 fail twice yesterday?  (split) ───────────────────────────────────────────────────
 You asked, 9 min ago                                                                     │╔═ new request (n) ═════════════════════════════════════════════════╗
   Why did the run on t05 fail twice yesterday?                                           │║ Show me the failing step of each run, and tell me whether         ║
                                                                                          │║ the retry would have passed on main.▏                             ║
 The assistant asks (round 1 of 3)                                                        │║                                                                   ║
   Look at both failed runs or only the last one?                                         │║                                                                   ║
                                                                                          │║                                                                   ║
  1 ( ) Both       Compare the two transcripts                                            │║ Enter Send · Ctrl+O New line · Esc Keep draft                     ║
  2 ( ) Last only  Faster                                                                 │║                                                                   ║
  <o> other      <enter> send the answer                                                  │╚════════════════════════════════════════════════════ 142 of 16000 ═╝
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
                                                                                          │                                                                     
:                                                                                                                                                               
 <ask> <requests> <#2>                                                                                R retry  z drop its untouched tasks  ? keys               
```

### Roadmap

```text
 SkillPM demo  Board polish ████░░░░░░░░░░░░ 7/29  ◉ 12  ● 4  ✖ 7               
 <b>oard <a>sk•1 <r>oadmap•2   <:> command  </> filter  <?> keys                
──────────────── goals(demo)[4]  removed:1  product owner: idle ────────────────
    POS ID STATE     TITLE                          SPRINT   PM                 
     1  #1 planned   Phone layout polish            Phones   seen               
     2  #2 approved  Offline reading                -        seen               
›    3  #3 proposed  Edits made offline             -        -                  
     4  #4 proposed  Shared boards for small teams  -        -                  
                                                                                
────────────────────────── goal #3 Edits made offline ──────────────────────────
  goal  Edits wait and merge when the server is back.                           
  why   Suggestion: the next step after reading offline.                        
                                                                                
──────────────────────── product owner, message 4 of 4 ─────────────────────────
  I proposed four goals in order, phones first, and one suggestion of mine. I   
  left out a server rewrite: nothing in your vision needs it.                   
                                                                                
                                                                                
                                                                                
                                                                                
                                                                                
                                                                                
:approve 3▏                                                                     
 <roadmap> <goals>   p approve · x remove · m move · w write                    
```

```text
 SkillPM  demo  ·  sprint Board polish  ███████░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done                              <b> board  <a> ask the PM •1  <r> roadmap •2  
 ◉ needs you 12   ● running 4 (3 slots)   ✖ blocked 7   ◆ review 5   ▶ in progress 5   ○ backlog 5             <:> command  </> filter  <enter> open  <?> keys  
 board on http://127.0.0.1:8765/  ·  last event 4 s ago                                                                     <1-9> answer the selected question  
──────────────────────────────────────────────────────── goals(demo)[4]  removed:1  product owner: idle ────────────────────────────────────────────────────────
    POS  ID   STATE      TITLE                                    SPRINT          PM                                                                            
      1  #1   planned    Phone layout polish                      Phones          Planned as sprint Phones                                                      
      2  #2   approved   Offline reading                          -               Seen by the PM (Planning this as a sprint after Phones.)                      
›     3  #3   proposed   Edits made offline                       -               -                                                                             
      4  #4   proposed   Shared boards for small teams            -               -                                                                             
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
──────────────────────────────────────────────── goal #3 Edits made offline  │  dialogue with the product owner ────────────────────────────────────────────────
 Edits made offline                                                   │ YOU                                                                                     
 #3 · position 3 · proposed                                           │   Phones matter most: I check the board on the train.                                   
                                                                      │ PRODUCT OWNER                                                                           
 GOAL                                                                 │   Asks: Offline for reading only, or for edits too?  (Reading first / Edits too)        
   Edits wait and merge when the server is back.                      │ YOU                                                                                     
 WHY                                                                  │   Answered: Reading first                                                               
   Suggestion: the next step after reading offline.                   │ PRODUCT OWNER                                                                           
                                                                      │   I proposed four goals in order, phones first, and one suggestion of mine. I left out  
 VISION                                                               │   a server rewrite: nothing in your vision needs it.                                    
   In the next three months: the board works offline, it is           │                                                                                         
   comfortable on a phone, and a small team can share it.             │   <w> write  <f> answer questions  <s> start or retry                                   
                                                                      │                                                                                         
   <p> approve  <x> remove  <m> move  <z> undo                        │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
                                                                      │                                                                                         
:approve 3▏                                                                                                                                                     
 <roadmap> <goals> <#3>                                                                                y confirm on the next line before it writes              
```

Colour: STATE proposed magenta, approved green, planned dim; PM "seen" green.

### Help

```text
 SkillPM demo  Board polish ████░░░░░░░░░░░░ 7/29  ◉ 12  ● 4  ✖ 7               
 <b>oard <a>sk•1 <r>oadmap•2   <:> command  </> filter  <?> keys                
───────────────────────────────── help(board) ──────────────────────────────────
KEYS                                COMMANDS                                    
  <b a r>    Board, Ask, Roadmap      :needs        Rows that need you          
  <↑↓ j k>   Move                     :running      Rows with a run open        
  <PgUp/Dn>  Page                     :blocked      Blocked rows                
  <Enter>    Open (describe)          :sprint NAME  Another sprint              
  <Tab>      Focus the split          :project NAME Another project             
  <1-9 e>    Answer, your words       :move STATUS  Move the selected task      
  <S P A>    Status, priority, owner  :priority P0  Set its priority            
  <c n>      Comment, ask the PM      :owner you    Set its owner               
  <z>        Take back / undo         :comment TEXT Comment on it               
  <O>        Sort by a column         :ask TEXT     Ask the PM                  
  </>        Filter                   :approve N    Approve goal N              
  <:>        Command                  :q            Quit                        
  <Esc>      Back                                                               
  <q>        Quit                                                               
                                                                                
                                                                                
                                                                                
                                                                                
:                                                                               
 <help>                                         Esc back                        
```

```text
 SkillPM  demo  ·  sprint Board polish  ███████░░░░░░░░░░░░░░░░░░░░░░░  7 of 29 done                              <b> board  <a> ask the PM •1  <r> roadmap •2  
 ◉ needs you 12   ● running 4 (3 slots)   ✖ blocked 7   ◆ review 5   ▶ in progress 5   ○ backlog 5             <:> command  </> filter  <enter> open  <?> keys  
 board on http://127.0.0.1:8765/  ·  last event 4 s ago                                                                     <1-9> answer the selected question  
───────────────────────────────────────────────────────────────────────── help(board) ──────────────────────────────────────────────────────────────────────────
KEYS                                          COMMANDS                                            ASK THE PM                                                    
  <b a r>     Board, Ask, Roadmap               :needs          Rows that need you                  <n>          New request                                    
  <↑↓ j k>    Move                              :running        Rows with a run open                <1-4> <o>    Choose, other                                  
  <PgUp/Dn>   Page                              :blocked        Blocked rows                        <enter>      Send                                           
  <Enter>     Open (describe)                   :sprint NAME    Another sprint                      <R>          Retry a failed one                             
  <Tab>       Focus the split                   :project NAME   Another project                     <z>          Drop its untouched tasks                       
  <1-9 e>     Answer, your words                :move STATUS    Move the selected task                                                                          
  <S P A>     Status, priority, owner           :priority P0    Set its priority                  ROADMAP                                                       
  <c n>       Comment, ask the PM               :owner you      Set its owner                       <p> <u>      Approve, unapprove                             
  <z>         Take back / undo                  :comment TEXT   Comment on it                       <x>          Remove a goal                                  
  <O>         Sort by a column                  :ask TEXT       Ask the PM                          <m> <z>      Move, undo                                     
  </>         Filter                            :approve N      Approve goal N                      <w> <f>      Write, answer                                  
  <:>         Command                           :q              Quit                                <s>          Start or retry                                 
  <Esc>       Back                                                                                  <e>          Edit the vision                                
  <q>         Quit                                                                                                                                              
                                                                                                                                                                
  Commands complete with Tab. A write that cannot be taken back asks y/n on the command line first.                                                             
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
                                                                                                                                                                
:                                                                                                                                                               
 <help>                                                                                                    Esc back                                             
```

