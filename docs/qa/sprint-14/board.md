# QA Sprint 14: board in a real browser (Simple view, planner card, re-tests)

QA task: `qa-s14-board` (parent `qa-sprint-14`). Branch `pm/qa-s14-board`
from `squad/qa` (main `8606b5e` + the QA tidy); no product file changed.

**Main tested: `8606b5e`** (Merge squad/qa into main; Simple view merged in
e7bcaf0, planner mode 24d7bd5, board-fixes-s13 7f4ccb3, leftovers-s13
92ddf3f, leftovers-s14 ebb17f8). Tested on 2026-11-27 in headless Chrome
over CDP.

Result: **every board done definition holds.** Simple view strips cards to
title, priority, sprint and labels, hides the rail, the extra header and
search-row controls and every plugin part, survives a reload with no flash
of the full board, and turning it off gives back the board and the Display
options exactly, at 390, 768, 1024, 1440 and 1920 px in both themes, with
every Display option set before and changed during, saved views and
filters, and the plugins on and off. Around it this QA found **one P1**
(the command menu's "Show requests to the PM" and "Show Activity" do
nothing in Simple view) and **two P2s** (Display/Views popovers open at
the corner and drop focus; the owner stripe stays on "you" cards). The
request card names the planned sprint and its tasks (Requests panel, Ask
box, Inbox). The three Sprint 13 bugs are fixed (picker scrolls by wheel,
ArrowDown and touch in every picker; the phone header fits with the plugin
link as a Filters row; "No milestone" named right). Leftovers pass, except
one narrow P2 (a re-click on the very same point of the Sprint box). Two
older P2s were found on the way (command menu Enter runs a recent row; a
temp-file race in `pm request show`).

`tests/qa/test_board_s14.py`: **43 tests, OK, 5 expected failures** (one
per bug that has a browser check), 945 s.

## How it was tested

- New module `tests/qa/test_board_s14.py` and helpers
  `scripts/qa/s14_board_lib.py` (on `board_pages_qa.Harness`,
  `s12_pages_lib`, `s13_board_lib`):
  - a temp `PM_DB`/`PM_HOME` (`PM_SECRETS=file`), the in-process
    `BoardServer` on **its own port 8937** (never 8765, never the real DB),
    headless Chrome, `tests/fake_assistant.py` as the request assistant;
  - seed `seed_s14` = Sprint 13's board seed (demo with milestones and the
    example plugin **hello** enabled, plus Sprint 11's qa-probe plugin;
    **fleet**: 6 milestones, 40 sprints; **dups**) plus a QA plugin
    **qa-panels** (enabled) that adds what other modules add around the
    board: a chip on every card (`qa-field`), a panel on the sprint strip,
    a panel above the lanes and a button in the header row;
  - request-planner-mode's main case run for real at start
    (`plan_goal()`): `pm request add "Make the board work offline [goal]"`
    with the fake assistant, then the PM's steps from SKILL.md (ack,
    `pm sprint add "Offline mode"`, two tasks with `--sprint --dep --label
    from-user`, reply, `pm request close 1 --status planned --sprint
    "Offline mode"`);
  - `STATE_JS`: what is on screen (each card's shown parts; the shown
    children of the header row, the search row, the main column and the
    strip; the rail; the plugin parts; `#board`'s attributes; anything past
    the right edge that no scroller of its own clips; the focus), and
    `full_sig()`: that plus `getDisplay()`, the stored `board.display`, the
    Views button, pressed chips, search text, label and sprint: the board
    "exactly as it was";
  - widths 390 (phone, touch, 2x), 768 (touch tablet), 1024, 1440, 1920;
    both themes (`prefers-color-scheme`).
- Probes: `python3 scripts/qa/s14_board_lib.py OUT py:FILE` (the harness as
  `h`). Screenshots: `python3 scripts/qa/s14_board_copy_shots.py` copies the
  kept ones into `docs/qa/sprint-14/shots/`.
- The only writes to the real store are this task's `pm task add` bugs.

## Delivered tasks (board parts)

| Task | Result | How |
| --- | --- | --- |
| simple-view-mode | **pass** (done definition); bugs P1 qa-bug-simple-view-commands-open-hidden-panels, P2 qa-bug-simple-view-popovers-lose-focus, P2 qa-bug-simple-view-keeps-owner-stripe | `SimpleViewWidths`, `SimpleViewEntryPoints`, `SimpleViewA11y`, `SimpleViewDisplay`, `SimpleViewPlugins`, `SimpleViewBugs` (below) |
| request-planner-mode (the request card) | **pass** | `RequestPlannerCard`: Requests panel at 1440 light and 1024 dark: "Planned as sprint Offline mode", the line "Sprint Offline mode: 2 tasks: Cache the board's data, Queue edits made offline" and "Open sprint Offline mode", which closes the panel and shows that sprint's two tasks; on a phone (no Requests button, by design) the Ask box's list has the same line and button (both themes, inside the screen); the Ask box's result: "Planned as sprint Offline mode", "A new sprint, planned, with 2 tasks", the tasks, Open sprint |
| qa-bug-sprint-picker-list-wont-scroll | **pass** | `PickerScroll`: fleet (28 open sprints), the header picker, the task sheet's and New task's Sprint fields at 390, 1024 and 1440: 16 ArrowDowns keep the highlight in view and scroll the list; the mouse wheel (1024, 1440) and a touch drag (390, `Input.synthesizeScrollGesture`) scroll it. The bulk bar's Sprint menu scrolls with the arrows too |
| qa-bug-phone-header-overflows-with-plugin-link | **pass** | `PhoneHeader`: demo, fleet and dups at 390 in both themes with hello on: no header item past the screen, page 390 wide, no plugin link in the closed header row; Filters open: "Hello" is a row (44 px tall, inside the screen), tapping it opens /hello; New task fits at 390 |
| qa-bug-no-milestone-group-name-uppercase | **pass** | `PickerGroupNames`: the AX tree names the last group "No milestone"; in a project without milestones the status groups are "Active", "Planned" (not upper case) |
| leftovers-board-fixes-s12 (leftovers-s13) | **pass**; P2 qa-bug-combobox-reclick-same-point-no-select | (1) the search row with every chip, the longest label and a modified view: one line from 840 px (900 on touch), two at 641 and 800, never past the edge, both themes; still one line with Simple view on. (2) Escape, then a click elsewhere in the focused box: reopens with the text selected (demo and fleet, 3 point pairs); **a click on the same point as the first: a caret, not a selection** (bug). (3) a sheet edit with the network down: "Couldn't reach the board server. Your change wasn't saved; try again when it's back." with no "Couldn't update ...:" prefix (notice and sheet). (4) the bulk bar's Sprint menu is grouped as `pm sprint list` (Milestone Alpha launch, Milestone Beta..., Gamma, Delta, No milestone). (5) design notes only |
| leftovers-s14 (board items of leftovers-planner-mode) | **pass** | (1) `pm sprint add "QA s14 empty"`, the board on it: "No tasks in this planned sprint. Delete sprint", Delete sprint asks (focus on the confirm), Escape goes back (focus on Delete sprint), confirm deletes it (gone from the picker and `pm sprint list`); no line on the goal's sprint (it has tasks). (2) the Inbox's "Planned as a sprint" row has its own "Open sprint" (aria-label "Open sprint Offline mode: ..."), which opens the board on that sprint and its two tasks |

The other Sprint 14 deliveries (masking fixes, CLI, README split, Python
3.9, hosts) are covered by qa-s14-cli and qa-s14-hosts-security.

## Simple view in detail

| Check | Result |
| --- | --- |
| 390, 768, 1024, 1440, 1920 x light, dark: click the Simple view button (phone and 768: in the Filters disclosure while off, the header's twin while on) | pass: cards show only the title, priority (and the grip, Move); the sprint tag (under All sprints) and labels stay; no slug, owner, runs, git, waits, comments, time, note, squad tag, needs/escalation badge, plugin chip; rail, needs-you strip, burn-up, legend, sprint updates, milestone line, Delete sprint line gone; header keeps the mark, views, pickers, Filters, Settings, live dot; the search row keeps search, the count, Clear and the button; `board.simple` stored true |
| nothing past the screen at any width (page `scrollWidth`, every shown header/main element not clipped by its own scroller), also with the Filters disclosure open | pass |
| reload | pass: still on; `data-simple` set before the first card is drawn (no flash) |
| turn off | pass: header, search row, main column, strip, rail, plugin parts, `#board` attributes, cards, their parts and order, Display options and stored `board.display` identical to before |
| a poll adds a task while on | pass: it comes up simplified; scroll kept |
| an open sheet survives toggling; the sheet shows the same parts on and off | pass |
| Move menu in Simple view (backlog to Review) | pass (lane and `pm task show`) |
| per project: on in demo, off in fleet | pass |
| button: click, Enter, Space; M (not while typing in search; not with Shift); command menu "Toggle Simple view" (hint M); Settings > Board switch (and the header twin on Settings); shortcuts help lists M | pass; "Simple view on: ..." / "Simple view off" announced |
| accessibility: role button, name "Simple view", pressed state, keyshortcuts M at 390, 1024, 1440; 44 px on touch, 24+ px with a mouse; focus ring; no contrast failure on the button; Tab never reaches a hidden control (60 Tabs); the AX tree has no rail, burn-up or Display button | pass |
| focus on a control Simple view hides (Display, theme, Views at 1440; Activity at 768) goes to the visible button | pass |
| each Display option set before entering (10 card fields, compact, list, 5 groupings, show empty, 4 order/direction pairs, list + label rows + compact + slug): simplified, same cards in the same order, `#board` attributes untouched, options and pref unchanged, exit identical | pass (also list + owner rows + compact + slug at 390 dark, 768 dark, 1024 light, 1920 light) |
| each option changed during Simple view (Shift+V popover: 10 fields, compact, list, group, order, direction, show empty; command menu: compact, group by owner, order by title, list) | pass: stays simplified; exit keeps the new options, saved, and after a reload. Bug: the popovers open at the corner and Escape loses focus (P2) |
| saved views: "Recently done" before (exit identical), "Needs me" during (Needs you stays in sight while on) | pass |
| filters: P1 + worker + label bug before (same cards, count and Clear in sight, exit identical); search and Clear filters during | pass |
| plugins on: hello's chip, qa-panels' chip, strip panel, main panel and header button hidden; hello's header link stays in the views (it may now fit); /hello in Simple view at 390 and 1440 (page shown, header twin shown, Board back simplified); "Go to Hello" from the command menu | pass |
| plugins off (hello, qa-panels disabled): no plugin part, Simple view and exit as above (390, 1440 dark) | pass |
| hello's link after Simple view off (hello alone, 768-1920, both themes): as before | pass |
| on a page without the search row (/hello, Settings) there is no Simple view button while off; M, the command menu and Settings turn it on | as designed (css/660-simple-view.css), recorded |
| commands for parts Simple view hides: "Show requests to the PM", "Show Activity" | **fail: qa-bug-simple-view-commands-open-hidden-panels** (P1) |
| Shift+V / V with their buttons hidden | **fail: qa-bug-simple-view-popovers-lose-focus** (P2) |
| a "you" card's owner stripe | **fail: qa-bug-simple-view-keeps-owner-stripe** (P2) |

## Bugs filed

| Slug | Priority | Task | Screenshot | Test |
| --- | --- | --- | --- | --- |
| qa-bug-simple-view-commands-open-hidden-panels | P1 | simple-view-mode | docs/qa/sprint-14/shots/s14-bug-requests-command-simple-1440-light.png | `SimpleViewBugs::test_requests_and_activity_commands_show_something` |
| qa-bug-simple-view-popovers-lose-focus | P2 | simple-view-mode | docs/qa/sprint-14/shots/s14-bug-display-popover-simple-1440-light.png | `SimpleViewBugs::test_display_and_views_popovers_keep_focus` |
| qa-bug-simple-view-keeps-owner-stripe | P2 | simple-view-mode | docs/qa/sprint-14/shots/s14-bug-owner-stripe-simple-1440-light.png | `SimpleViewBugs::test_no_owner_stripe` |
| qa-bug-combobox-reclick-same-point-no-select | P2 | leftovers-board-fixes-s12 (2) | none (the input's selection; the test prints it) | `Leftovers::test_combobox_escape_then_click_same_point_selects_text` |
| qa-bug-cmdk-enter-runs-recent-not-top-match | P2 | older (cmdk.js); seen through simple-view-mode | docs/qa/sprint-14/shots/s14-bug-cmdk-highlight-1440-light.png | `CommandMenuEnter::test_enter_runs_the_top_match` |
| qa-bug-request-state-tmp-file-race | P2 | older (assistant.py write_state); seen seeding request-planner-mode | none (CLI; the error text is in the task) | none (seen once in ~10 runs; `plan_goal()` retries and notes it) |

- **qa-bug-simple-view-commands-open-hidden-panels**: the Requests panel is
  a child of `header.top`, which Simple view hides except `.bar`,
  `#filter-row`, `#notice`, `#lane-bar`; the command opens it invisibly and
  focus falls back to the Project picker. "Show Activity" toggles a hidden
  rail. Nothing is announced. Not P0: Simple view's done definition holds;
  its behaviour text says the command menu keeps working.
- **qa-bug-simple-view-popovers-lose-focus**: Shift+V and V still work in
  Simple view (the changes apply) but the popovers are placed under their
  hidden buttons (0x0 box: top-left corner) and Escape focuses the hidden
  button: `document.activeElement` is `<body>`.
- **qa-bug-simple-view-keeps-owner-stripe**: `.card.you`'s 3 px left
  border stays, so owner information shows though Simple view hides the
  owner chip.
- **qa-bug-combobox-reclick-same-point-no-select**: the leftover's fix
  holds when the pointer moved between the clicks; with no move Chrome
  puts a caret at the point after the click handler's `select()`.
- **qa-bug-cmdk-enter-runs-recent-not-top-match**: found while driving
  Display commands; the command menu keeps the previously highlighted row
  across typing, so Enter can run a different command than the top match.
  The suite clicks the first row instead (`run_command(click_first=True)`).
- **qa-bug-request-state-tmp-file-race**: `pm request show` exited 2 with
  `No such file or directory: .../requests/demo/1.json.tmp -> 1.json`;
  every writer of a request's state uses the same temp name.

## Screenshots (docs/qa/sprint-14/shots/)

Simple view: `s14-simple-390-light.png`, `s14-simple-390-dark.png`,
`s14-simple-768-light.png`, `s14-simple-1024-dark.png`,
`s14-simple-1440-light.png`, `s14-simple-1440-dark.png`,
`s14-simple-1920-dark.png`, `s14-simple-filters-open-390-light.png`,
`s14-simple-all-sprints-1440-light.png`, `s14-simple-cmdk-1440-dark.png`,
`s14-simple-group-label-1440-light.png`, `s14-simple-list-1440-light.png`,
`s14-simple-list-grouped-390-dark.png`, `s14-simple-filters-1440-light.png`,
`s14-simple-commands-1024-dark.png`, `s14-simple-hello-390-light.png`,
`s14-simple-hello-1440-light.png`.

Bugs: `s14-bug-requests-command-simple-1440-light.png`,
`s14-bug-display-popover-simple-1440-light.png`,
`s14-bug-owner-stripe-simple-1440-light.png`,
`s14-bug-cmdk-highlight-1440-light.png`.

Planner card: `s14-planner-requests-1440-light.png`,
`s14-planner-requests-1024-dark.png`, `s14-planner-ask-list-390-light.png`,
`s14-planner-ask-box-1440-light.png`, `s14-planner-inbox-1440-light.png`.

Re-tests and leftovers: `s14-picker-scrolled-header-1440.png`,
`s14-picker-scrolled-sheet-390.png`, `s14-bulk-sprint-menu-1440-light.png`,
`s14-phone-filters-hello-row-390-light.png`,
`s14-search-row-904-every-filter-light.png`,
`s14-sprint-delete-line-1440-light.png`.

## Caveats

- Headless Chrome with emulated touch: taps are CDP touch events, the
  touch scroll is `Input.synthesizeScrollGesture`, the wheel a CDP
  `mouseWheel`. Drag and drop in Simple view was not driven (the Move menu
  was); `test_board_s10.py` drives real drags.
- qa-panels puts its header button into the row by hand (no plugin API
  offers that): it can push the hello link out at 768 and overflow a
  phone's header, so `PhoneHeader` and `PluginLinkFit` turn qa-panels off
  (the bugs' own setup: hello alone), and `full_sig()` does not compare
  the hello link (`PluginLinkFit` does, with hello alone).
- The board server's port is fixed (8937), so the module cannot run twice
  at once; it skips without Chrome.
- The earlier board modules were not re-run here; qa-s14-tidy ran
  `test_board_s13.py` on this base (19 of 19, `docs/qa/sprint-14/tidy.md`).
