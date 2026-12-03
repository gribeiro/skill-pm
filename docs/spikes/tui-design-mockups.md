# Spike: pm tui design: panes, lanes or a command table

**Decision: rebuild `pm tui` as design A, "Panes": on every screen a list on the left and the selected item's detail on the right, a tab bar on top that says where you are and what waits for you on each screen, and a key bar on the bottom line that always shows the keys of the pane you are in.** You answer a Needs-you question, answer the assistant or approve a roadmap goal from the detail pane without opening a form, and new keys move a task's status, priority and owner, comment, filter, take back an answer and ask the PM from any screen, all through functions the board's routes already call. A fits 80x24 with both panes on screen, falls back to one pane below 80 columns, reads without colour and without Unicode, and keeps the model, the polling and the tests' shape; it rewrites the three screens' render functions and the Board's key handling, about 1,100 to 1,400 lines over 7 worker tasks. Pick B, "Lanes", instead if you want the terminal to look like the web board and mostly use it in a wide window; pick C, "Command table", if you would rather type commands and scan many rows at once than read one item's detail beside the list.

Date: 2026-12-03. Task `tui-design-mockups`, Sprint 30, `main` at 6ff2f441. Read: `pmtool/tui_cli.py`, `tui_model.py`, `tui_render.py`, `tui_terminal.py`, `tui_board.py`, `tui_roadmap.py` and their tests on `main`; `pmtool/tui_ask.py` on branch `pm/tui-ask` (read only, not merged yet); `docs/design/direction.md`; the board's shortcut help (`pmtool/static/shortcuts/`), `routes/tasks.py`, `routes/needs_ask.py`, `routes/requests.py`, `routes/roadmap.py` for what the board lets the user do. Observed: the current render function called from a throwaway script on a seeded temp project (below). No product code changed; the mockups are drawn by a throwaway script from the same seeded content and checked for size (see the last section). Every screen of every design is on the companion [screens page](tui-design-mockups-screens.md); this page shows each design's Board at 80x24.

## 1. Today: what `pm tui` draws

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

The other renders of today (the Board at 160x45, the answer form, an opened task, the help, Roadmap and its dialogue, and the three Ask the PM states) are in [the screens page](tui-design-mockups-screens.md#today).

What is wrong with it, against the four things you named:

1. **Layout.** Every screen is one column of text lines. At 80x24 the Board shows one lane at a time and leaves 5 rows empty; at 160x45 it uses 20 of 45 rows and the lanes are 38-column text columns with no frame. Opening a task or a question replaces the whole board, so you lose the list while you read, and the detail is 9 to 13 lines followed by 7 to 10 empty rows. Roadmap fills 7 of its 21 rows; Ask the PM fills 6.
2. **Look.** No status mark, no priority, no owner on a row: "Worker model per squad" (P0) and "Faster ready-task query (2)" (P2) look the same. The only selection mark is `> `. Long titles are cut mid-word with no ellipsis ("Retro summary when a sprint closes,"). Times are raw ISO stamps ("since 2026-12-03T04:18:22Z"). Colour is used twice, on the title bar and the status bar, and could not be used more today: `tui_terminal._draw` paints a whole row in the style of its first cell, so a coloured status mark inside a row is impossible.
3. **Things to do.** The Board's one write is answering a Needs-you question, and only the first of 12 is shown in its strip. You cannot move a task, change its priority, comment, or ask the PM from the Board. The three screens disagree on keys: the Board sends an answer with Enter, Ask with Ctrl+G, Roadmap with Enter; a new line in a text box is Enter in Ask and Ctrl+O in Roadmap; `p` is "pick a project" on the Board and "approve" on Roadmap; and each screen decodes keys its own way (key names, raw curses codes, `curses.keyname` strings).
4. **Finding your way.** The title bar names the screen but not the other two or what waits on them. Keys are wherever each screen put them: two lines in the middle of the Board, three under the Roadmap list, two on top of Ask; the bottom line only says "Live ? Help q Quit". The `?` help lists the three screen letters and nothing a screen does. "Squads, Insights, Knowledge, Settings pm serve --status" reads as a menu but is a pointer to the web board.

## 2. What all three designs share

The designs differ in layout and in how you move and act. They share these rules, which are also the cheapest part of the work.

**Colour means what it means on the web board** (`docs/design/direction.md`, "quiet instrument": colour only where there is something to act on). Curses offers 8 colours and the attributes bold, dim, reverse and underline; the mapping:

| Meaning | Board token | Terminal | Without colour |
|---|---|---|---|
| Needs you, review | `--you` (purple) | magenta, bold for counts | `◉` mark, bold count |
| Blocked, P0, danger, failed | `--blocked`, `--p0` | red | `✖` mark, "P0" text |
| P1, escalation, reconnecting | `--p1`, `--warn` | yellow | "P1" text |
| In progress | `--focus` (blue) | blue | `▶` mark |
| Done, current view, live | `--accent`, `--live` | green | `✓` mark, `[ ]` around the current tab |
| Secondary text: P2, ages, meta | `--muted` | dim (default if the terminal has no dim) | "P2" text |
| Selected row | `--selection` | reverse video over the whole row | reverse video, and `›` in the first column |
| Focused pane | | bold double border | `=` border instead of `-` |
| Headings, keys in the key bar | | bold | bold |

The background is never painted (`curses.use_default_colors()`), so a light and a dark terminal both work, as light and dark are equals on the board. `NO_COLOR` turns colour off and keeps bold and reverse video, which are not colour; that is what the "no colour" mockups show.

**Status marks.** `○` backlog, `▶` in progress, `◆` review, `✖` blocked, `✓` done, `◉` needs you, `●` a run is open. Where the terminal cannot show them (its locale encoding is not UTF-8), every Unicode character the designs draw has a one-column ASCII stand-in, so no layout moves: `o + * x v ! @` for the marks, `> ` for `›`, `~` for `…`, `+ - |` for single box lines and `+ = #` for the focused pane's double lines, `# .` for a progress bar. The "no colour" mockups are drawn that way, the worst case: no colour and no Unicode. The box lines and marks are "ambiguous width" in Unicode: one column in Western locales, two in a CJK locale set to draw them wide; the fallback covers that case too.

**Writes.** Every new write calls the function the board's route calls, with `writer=text_mask.USER` for text you typed, inside the same staleness check the Board's answer already does ("Question changed. Open it again."). A write that cannot be taken back (merge, drop the work, remove a goal) asks first on the key line, as today. No design offers what belongs to agents or what the board does not let you do: starting, stopping or finishing runs, merging other than by answering "Merge this?", launching workers, closing a sprint.

**One key decoder and one text-box rule.** `tui_terminal` turns curses codes into names once, for every screen (today: three decoders). Every text box: Enter sends, Ctrl+O starts a new line, Esc leaves and keeps the draft, a paste keeps its line breaks (bracketed paste, from `pm/tui-ask`).

**Kept as is.** `tui_model.State` and its frozen per-screen states, `refresh` and its 1 second poll keyed on the latest event id, the pure `render(state, width, height, colour) -> rows of cells` contract, the right margin that leaves the lower-right cell empty, and "Window too small" below 39x10. Every mockup below keeps the last row's last cell empty for that reason.

## 3. Design A: Panes (recommended)

The lazygit and gitui pattern. Each screen is a list on the left and the selected item's detail on the right, always both. The focused pane has a double border; Tab moves focus. The top row is a tab bar with a badge for what waits on you on each screen (`•1` request, `•2` goals to approve) and the live state. The bottom row is the key bar for the focused pane: it changes as you move, so what you can press is always on screen. A question's choices sit in the detail pane, so 1 to 9 then Enter answers from the list. Opening a task zooms the detail to the full width (Esc comes back to the same row).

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

The Board at 160x45, an opened task, Ask the PM, Roadmap and the help, at 80x24 and at 160x45 each, are in [the screens page](tui-design-mockups-screens.md#design-a-panes).

### How A falls back below 80x24

From 60 to 79 columns: one pane at a time, the list; Enter shows the detail full width (as the 80x24 opened task), Esc returns. Tab labels shorten to `[b] a•1 r•2`. Below 60 columns: no borders, a bold heading line per pane. From 18 to 23 rows: Needs you shrinks to 3 rows, then to one line "◉ Needs you 12 ›" that opens it. Below 39x10: "Window too small", as today.

### What A costs

| Part | Change | Rough size |
|---|---|---|
| `tui_terminal._draw` and `_palette` | draw runs of cells by style (today one style per row); 8 colour pairs over the default background; ASCII fallback switch | 60 lines |
| New pure module (frame) | box, tab bar, key bar, overlay, pane split, ASCII table, width-safe fit with `…` | 250 lines |
| `tui_render.render` | frame instead of title and status lines; help overlay from a key table | rewritten: 96 lines today, about 120 |
| `tui_board` render | list pane (Needs you, Running, grouped tasks) and detail pane replace `_strip`, `_lanes`, `_modal` | 250 of 549 |
| `tui_board` keys | pane focus instead of lanes; answer from the list; status, priority, owner menus; comment box; filter; take back | 200 new |
| `tui_roadmap` render and keys | three panes from the existing mode contents; `u`, `e`, `R` | 150 of 523, 40 new |
| `tui_ask` render and keys | two panes from the existing conversation; text-box rule; `R`, `z` | 120 of 494, 40 new |
| Tests | same shape (seed a temp store, press keys, read rendered text); wording assertions change; one helper checks every screen at 80x24, 160x45, 60x20 and 39x10 for exact size | 400 to 500 |

Total about 1,100 to 1,400 product lines; standard library `curses` only, no new dependency. Effort: 7 worker tasks (section 7). Risk: low to medium; the riskiest part is keeping the Board's answer flow (stale-question checks, confirmations) intact while it moves into the detail pane, and the existing answer tests cover it. Rules out: seeing the four lanes as columns (the tasks pane groups by status instead).

## 4. Design B: Lanes

The web board, in a terminal. A sprint band with a progress bar, a Needs-you strip you answer in (`[` and `]` page through questions), then lanes. When wide, the four lanes are columns of cards side by side and Blocked is a line above them; at 80 columns, lane tabs and one lane of cards. A card is two or three lines: mark, priority, title (wrapped once when wide), then owner, squad, run and "needs you". Opening a card slides a sheet over the lanes, as the board's detail sheet does. `<` and `>` move a card to the previous or next lane, as Shift+arrows do on the board.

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

The Board at 160x45, an opened task, Ask the PM, Roadmap and the help, at 80x24 and at 160x45 each, and this Board without colour, are in [the screens page](tui-design-mockups-screens.md#design-b-lanes).

### How B falls back below 80x24

From 60 to 79 columns: cards become one line (no meta line), the strip shows the question on one line and the choices on the key bar. Below 60: the lane tabs become `◂ In progress 5 ▸`. Below 20 rows: the strip collapses to "◉ 12" in the band. Below 39x10: "Window too small".

### What B costs

The same frame, palette and key decoder as A, plus: a card renderer with one wrapped title line; lane columns that scroll on their own; an overlay compositor (sheets drawn over a dimmed board, which the pure render must now compose in layers); kanban columns on Roadmap; the chat layout on Ask. Board and Roadmap renders are rewritten outright (today's `_lanes` is the closest to B, and it is the part that looks worst). About 1,300 to 1,600 product lines, 8 worker tasks. Risk: medium. At 80x24, the size you will meet most, B still shows one lane as a list (5 cards of 3 rows), which is close to what you called "just some lists"; it shines only from about 120 columns. Rules out: a detail beside the list at 80 columns (a sheet covers the board instead).

## 5. Design C: Command table

The htop, k9s and tig pattern. Meters on top (sprint progress, counts), one dense table of every task in the sprint sorted with what needs you first, and columns that tell status, priority, owner, age and runs apart at a glance. For the selected row that needs you, a question bar under the table shows the choices, so 1 to 9 answers from the table. `/` filters, `:` runs a command with Tab completion (`:needs`, `:sprint Later`, `:move done`, `:comment ...`), and a write that cannot be taken back asks y/n on the command line. The bottom row shows where you are as a trail (`<board> <tasks> <t23-...>`). When wide, the detail of the selected row is a split under the table, as in tig.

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

The Board at 160x45, an opened task, Ask the PM, Roadmap and the help, at 80x24 and at 160x45 each, and this Board without colour, are in [the screens page](tui-design-mockups-screens.md#design-c-command-table).

### How C falls back below 80x24

Columns drop in a fixed order as the width shrinks: squad, slug, owner, age; ST becomes a one-letter mark below 60 columns; the meters fold into one line; the question bar into one line below 20 rows. Below 39x10: "Window too small".

### What C costs

The same palette and key decoder, a table engine (column widths by priority, sorting, scrolling), a command-line parser with completion and the y/n confirm on the line, a pager, and the split view. Fewer boxes than A or B. Every write exists twice, as a key and as a command, and both need tests. About 1,000 to 1,300 product lines, 7 worker tasks. Risk: medium. It is the densest at 80x24 (15 rows of tasks with five facts each), but it is still one list, and commands are a second vocabulary to learn and to keep in step with the board's wording. Rules out: reading a question or a task beside the list at 80 columns.

## 6. Actions and keys, per screen, for each design

"Today" says where the action exists: on `main` (Board, Roadmap) or on `pm/tui-ask` (Ask), or "new". For a new action, "Calls" is the existing `pm` function it would use (the one the board's route uses). The keys of the three designs differ only where a design's layout asks for it.

### Everywhere

| Action | A | B | C | Today | Calls |
|---|---|---|---|---|---|
| Switch screen | `b` `a` `r` | same | same, or `:board` `:ask` `:roadmap` | exists | none |
| Help | `?` | `?` (a page) | `?`, `:help` | exists (lists 3 keys) | none |
| Quit | `q` | `q` | `q`, `:q` | exists | none |
| Ask the PM from any screen | `n` | `n` | `n`, `:ask TEXT` | new outside Ask | `assistant.submit(..., writer=text_mask.USER)` |
| Filter the list | `/` | `/` | `/` | new | none (matches title and slug in the rows already loaded) |
| Next pane | Tab, Shift+Tab | Tab | Tab (the split) | new | none |

### Board

| Action | A | B | C | Today | Calls |
|---|---|---|---|---|---|
| Move the selection | ↑↓ `j` `k` | ↑↓ in a lane, ←→ between lanes | ↑↓ `j` `k`, PgUp/PgDn | exists | none |
| Fold a status group | Space | none | none | new | none |
| Open a task | Enter | Enter (sheet) | Enter (describe) | exists (`v`, Enter) | `db.get_task`, `comments.list_comments` (already in `tui_board._detail`) |
| Answer a Needs-you question | `1`-`9`, Enter | same, in the strip | same, in the question bar | exists (Enter opens a form, then numbers and Enter) | `needs_ask.answer` (already in `tui_board._submit`) |
| Answer in your own words | `e` | `e` | `e` | exists | `needs_ask.answer` |
| Confirm a merge or a drop | `y`, Esc | same | same | exists (Enter confirms) | `needs_ask.answer(confirm=True)` |
| Next or previous question | ↑↓ in Needs you | `[` `]` | ↑↓ (rows) | exists (←→ inside a form) | none |
| Take back an answer not read yet | `z` | `z` | `z` | new | `needs_ask.undo` (as `POST /api/needs/<project>/undo`) |
| Move a task to another status | `S` then `b` `i` `r` `d` `x` | `<` `>`, or `S` | `S`, `:move STATUS` | new | `db.update_task(status=..., writer=text_mask.USER)` with its `board_edit` event, as `routes/tasks.apply_edit` |
| Change priority | `P` then `0` `1` `2` | `P` | `P`, `:priority P0` | new | the same, `priority=` |
| Change owner | `A` then `y` `p` `w` | `A` | `A`, `:owner you` | new | the same, `owner=` |
| Comment on a task | `c` | `c` | `c`, `:comment TEXT` | new | `comments.add_comment(author="you", writer=text_mask.USER)` |
| Pick a sprint | `s` | `s` | `s`, `:sprint NAME` | exists | `db.list_sprints` (already in the picker) |
| Pick a project | `p` | `p` | `p`, `:project NAME` | exists | `db.list_projects` |
| Sort | none (ranked order) | none | `O` | new (C only) | none |

### Ask the PM

| Action | A | B | C | Today | Calls |
|---|---|---|---|---|---|
| Move between requests | ↑↓ | `[` `]` (↑↓ when wide) | ↑↓ | exists | none |
| Read a request | always on the right | the thread | Enter or the split | exists (Enter) | `assistant.view` (already) |
| Answer the assistant's questions | `1`-`4`, `o`, Enter | same | same | exists (`e`, then numbers, then Ctrl+G) | `assistant.answer` (already in `tui_ask.apply_actions`) |
| Write a new request and send it | `n`, type, Enter | same | `n`, or `:ask TEXT` | exists (`n`, then Ctrl+G) | `assistant.submit` (already) |
| New line in a request | Ctrl+O | Ctrl+O | Ctrl+O | changes (Enter today) | none |
| Leave the box, keep the draft | Esc | Esc | Esc | changes (Esc drops it today) | none |
| Retry a failed request | `R` | `R` | `R` | new | `assistant.retry` (as `POST /api/requests/<project>/<id>/retry`) |
| Drop the tasks it filed that nobody touched | `z` | `z` | `z` | new | `assistant.undo` (as `POST .../undo`) |

### Roadmap

| Action | A | B | C | Today | Calls |
|---|---|---|---|---|---|
| Select a goal | ↑↓ | ↑↓, ←→ between states | ↑↓ | exists | none |
| Read a goal | always on the right | Enter | the split | exists (Enter) | none |
| Approve a proposed goal | `p`, then `y` | same | same, or `:approve N` | exists | `roadmap.approve(by=roadmap.YOU)` (already) |
| Take an approval back | `u` | `u` | `u` | new | `roadmap.unapprove` (as `POST .../unapprove`) |
| Remove a goal | `x`, then `y` | same | same | exists | `roadmap.remove_item` (already) |
| Restore a removed goal | `h`, then `R` | same | same | new | `roadmap.restore_item` (as `POST .../restore`) |
| Move a goal | `m`, then `u` `d` `t` or `n` and a position | same | same | exists | `roadmap_order.move` (already) |
| Undo the last move | `z` | `z` | `z` | exists | `roadmap_order.undo` (already) |
| Write to the product owner | `w` | `w` | `w` | exists | `roadmap_run.run(body=...)` (already) |
| Answer the product owner's questions | `f` | `f` | `f` | exists | `roadmap_run.run(answers=...)` (already) |
| Start or retry the product owner | `s` | `s` | `s` | exists | `roadmap_run.run()` (already) |
| Read the vision | always shown | the top line | the split | exists (`v`) | none |
| Edit the vision | `e` | `e` | `e` | new | `roadmap.set_vision(writer=text_mask.USER)` (as `PUT .../vision`) |
| Read the whole dialogue | `d` (zooms the pane) | `d` (opens the drawer) | the split | exists (`d`) | none |

## 7. Comparison and recommendation

| | A Panes | B Lanes | C Command table |
|---|---|---|---|
| Layout at 80x24 | list and detail side by side on every screen | one lane of cards, detail as a sheet | one table, detail full screen |
| Look | marks, colour, double border for focus | closest to the web board | densest: 15 rows of five facts |
| Things to do | everything in section 6, answers from the list | the same, answers in the strip | the same, plus commands |
| Finding your way | tab bar with badges, key bar per pane | tab bar, lane tabs, key bar | trail line, header hints, `:help` |
| Below 80x24 | one pane at a time | one-line cards | columns drop |
| No colour | clear (borders, `[ ]`, marks) | clear | clear (words in ST) |
| Reuses today's code | the per-screen contents move into panes | Board and Roadmap rewritten | all screens become tables |
| Size, tasks | 1,100 to 1,400 lines, 7 | 1,300 to 1,600, 8 | 1,000 to 1,300, 7 |
| Risk | low to medium | medium | medium |

**Recommendation: A.** You said the app is "just some lists". A is the only design that is not a list at 80x24: what you selected is always explained beside it, so reading a question, answering it and moving on happen on one screen without opening anything. It covers all four points at 80x24 without clipping (the mockups above are exactly 80x24), it reads without colour and without Unicode, and it maps onto today's split one to one: each screen already has a list (`rows`, `goals`, `ask.rows`) and a detail (`_detail`, the Roadmap's goal and dialogue modes, the Ask conversation), so the work is mostly moving existing content into panes, not inventing new screens. B is the better choice only if you mostly run the terminal app wide and want it to look like the web board; at 80 columns it stays one list. C is fastest for scanning many tasks, but it is still a list and adds a command language to learn and to keep in step.

**What would change the answer:** if you work in terminals of 120 columns or more and want the lanes, pick B; if you want to type commands (`:move done`) more than press keys, pick C. If you only want the look fixed and not the actions, section 2 alone (colour, marks, one key decoder, a real key bar and help) is about 400 lines and could ship before any of the three.

### Follow-up work for `tui-design-pass` (design A), in order

1. **tui-frame**: `_draw` draws runs of styled cells; the palette of section 2 over the default background; the ASCII fallback; a pure frame module (box, tab bar, key bar, overlay, pane split, fit with `…`). Tests: every screen exactly fills 80x24, 160x45, 60x20 and 39x10, with and without colour.
2. **tui-keys**: one key decoder in `tui_terminal` for all screens; one text-box rule (Enter sends, Ctrl+O new line, Esc keeps the draft); Roadmap and Ask moved onto key names. Starts after `pm/tui-ask` is merged.
3. **tui-board-panes**: Needs you, Running and the grouped tasks pane on the left, the detail pane on the right, answering from the list with today's stale and confirm checks.
4. **tui-board-actions**: status, priority and owner menus, the comment box, `/` filter, `z` take back, `n` ask the PM from any screen.
5. **tui-ask-panes**: requests and conversation panes, `R` retry, `z` drop untouched tasks.
6. **tui-roadmap-panes**: goals, goal and dialogue panes, the vision pane, `u` unapprove, `R` restore, `e` edit the vision.
7. **tui-help-and-narrow**: the help overlay and the key bar from one key table per pane; the fall-back below 80x24 (one pane, then no borders), with its tests.

## 8. The question for Needs you

> Which design should `pm tui` be rebuilt in? The decision and comparison are in `docs/spikes/tui-design-mockups.md` (the Knowledge page once merged); every screen at 80x24 and 160x45 is in `docs/spikes/tui-design-mockups-screens.md`.
>
> 1. **Panes (recommended)**: a list on the left and the selected item's detail on the right on every screen, tabs on top, the keys of where you are always on the bottom line; answer and act without leaving the list.
> 2. **Lanes**: looks like the web board: a Needs-you strip, four lane columns of cards when wide (one lane with lane tabs at 80 columns), sheets over the lanes.
> 3. **Command table**: htop or k9s style: one dense sorted table of everything, a question bar for the selected row, `:` commands and `/` filter.

## How the mockups were made and checked

Two throwaway scripts in the worker's scratch folder, not in the repository. The first seeds a temp `PM_HOME` with `scripts/board_shots.py`'s `seed()` and `seed_roadmap()` plus a question, a comment and two requests, and prints `tui_render.render(...)` for each screen (section 1; the Ask screen from an extracted copy of `pm/tui-ask` on its own temp store, since that branch predates the newest migration). The second draws every mockup from the same seeded titles, slugs, questions, runs, requests and goals (ages are illustrative), and before writing this page checks each block: the line count equals the stated height and every line is exactly the stated width in characters, no character is East Asian wide or full width (so one character is one column), and the "no colour" blocks are pure ASCII. All 33 mockups (5 screens at 2 sizes for each of the three designs, plus the three no-colour Boards) are on [the screens page](tui-design-mockups-screens.md), and the four on this page are copies of them; all 33 passed. This page holds the decision and the comparison and stays under the knowledge base's page limit; the screens page holds the drawings.
