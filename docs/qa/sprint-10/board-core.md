# QA Sprint 10: board core in a real browser, drag and drop, full core suite

QA task: `qa-s10-board-core`. Branch `pm/qa-s10-board-core`.

**Main tested: `87ef55d`** (Merge pm/flaky-tests-2). Tested on 2026-11-27.
Main moved on to `823dbd7` during the pass; the board changes since then
are in requests.js (requests wait on the PM) and a feed sentence for
`triage_seen`, outside what this pass covers.

## How it was tested

- Harness: `scripts/qa/board_qa.py` (from Sprint 9), extended:
  - `EventCDP` keeps the CDP events the board_shots client used to drop,
    so a test can wait for `Input.dragIntercepted`;
  - `Board.drag(src, to, end="drop"|"escape")` makes a **real drag**: the
    mouse is pressed on the card's grip and moved in 8 steps with the button
    held (`Input.dispatchMouseEvent`). Chrome starts the HTML5 drag itself
    (the board's `dragstart` fills the drag data: `application/x-pm-task`
    and `text/plain`). With `Input.setInterceptDrags` Chrome hands the drag
    back as `Input.dragIntercepted` (headless has no OS drag loop), and the
    rest of the gesture is replayed with `Input.dispatchDragEvent`
    (dragEnter, dragOver on every step, a short hold over the target, then
    `drop`, or Escape + `dragCancel`) carrying Chrome's own drag data. The
    page sees the full event sequence (dragstart, dragenter/dragover, drop,
    dragend);
  - `seed_s10`: the Sprint 9 seed plus 32 more sprints (36 in all), merges
    in Sprints 1, 2, 3 and none (one with warnings), a QA bug and comments,
    so every Inbox section and roll-up exists;
  - helpers `lane_ids`, `db_order` (tasks.rank order from the temp DB),
    `card_point`, `set_order`.
- Every drag/keyboard move is checked three times: DOM order, the temp DB
  (`tasks.rank` / `status`), and the DOM again after a reload.
- `PM_DB`/`PM_HOME` in a temp dir, `BoardServer` on a free port, the fake
  assistant; the real DB and the board on 8765 were never opened, no model
  was called.
- Widths 390x844 (phone, touch, 2x), 1024x768, 1440x900 (taller windows,
  1500-1800 px, for the drag tests so a whole lane is in view); light and
  dark (`prefers-color-scheme`), reduced motion.
- Tests: `tests/qa/test_board_s10.py` (new, 38 tests) and
  `tests/qa/test_board_core.py` (Sprint 9's, 29 tests, updated).
  Screenshots: `python3 scripts/qa/s10_core_shots.py OUT` (38 shots) and
  `python3 scripts/qa/board_qa.py sweep --out OUT` (84 shots); all were
  looked at. Committed: the bug shots and one representative set, under
  `docs/qa/shots/sprint-10/core/`.
- Probes kept for the next pass: `scripts/qa/s10_probe_drag.py` (prints
  the page's drag events for a mouse drag and a touch long-press),
  `scripts/qa/s10_probe_misc.py`.

## Full `tests/qa/test_board_core.py` on main (once, before any change)

`python3 -m unittest discover -s tests/qa -t . -p test_board_core.py` on
`87ef55d` with the Sprint 9 test file as it was: **29 tests, 3 failures**,
all test-side, from intended Sprint 10 changes. Fixed in the test (each
commented in the file):

| Test | Cause | Fix |
|---|---|---|
| `test_hide_closed_sprints` | board-prefs-server: "Show closed" is a server pref (`board.show-closed` in the prefs table), no longer `localStorage` | asserts the prefs row instead |
| `test_inbox` | inbox-important-only: the line now reads "3 waiting on you · 3 unread"; Waiting rows have no "Mark read"; the badge/title count what waits on you | parses "N unread", marks a row outside Waiting read (hovered first: actions show on hover) |
| `test_saved_views` | a window `error` event "ResizeObserver loop completed with undelivered notifications" (Chrome's benign notice) | `no_page_errors` ignores that notice; triage #37 |

`test_logo_on_phone` was already changed by the Sprint 9 report worker to
open the Filters disclosure, but it only checked the mark (light theme)
and the 44 px row. It now checks exactly the PM decision in
`qa-bug-logo-hidden-on-phone`'s comments, in light **and** dark: the closed
phone row has no mark; after opening Filters the mark **and** the name
"ServicePM" are painted, and they are the disclosure's first row (above
every control the disclosure brings); 44 px link; the mark's fill differs
from the page background.

After the fixes, on the same main: **29 tests, OK** (181 s). One earlier
run of the fixed file, made while the layout sweep ran alongside, had two
"page did not finish rendering in 20s" errors (load); the run alone was
clean.

## New tests: `tests/qa/test_board_s10.py`

`python3 -m unittest discover -s tests/qa -t . -p test_board_s10.py` on
`87ef55d`: **38 tests, OK, 4 expected failures** (319 s). Skips cleanly
without Chrome (module-level `SkipTest`); temp DB only.

| Class | Tests | Covers |
|---|---|---|
| `ManualOrderDrag` | 10 | task-manual-order: real drags (up, down, top, bottom, other lane + Undo, Escape, without Manual order, 1024/1440 x light/dark), keyboard, phone Move menu and grip |
| `SprintCombobox` | 6 | sprint-combobox with 36 sprints: the three boxes, narrowing, Enter = the old select, no match, Esc/Tab restore, widths x themes |
| `InboxImportant` | 5 | inbox-important-only: section order, roll-ups, summary line, QA bug section, badge (1 expectedFailure: `qa-bug-inbox-badge-counts-waiting-only`), widths x themes |
| `FeedOneRow` | 5 | feed-noise-2 and one row per quick edit / drag / relation; quiet views and favourites; request steps; sheet without inbox kinds |
| `ScrollEmptySpace` | 4 | board-main-scroll-empty-space: desktop layouts x themes; phone (2 expectedFailure: `qa-bug-phone-board-empty-band`; 1: `qa-bug-phone-swimlanes-empty-cells`) |
| `HeaderIcons` | 1 | header-icons at 390/1024/1440 x light/dark |
| `Leftovers3` | 7 | board-leftovers-3 items with a board-visible effect |

Each class has its own seeded board; the drag and leftovers classes put
the Sprint 3 tasks back in their seeded lanes before each test.

## Bugs filed

| Bug | Priority | Task | What |
|---|---|---|---|
| `qa-bug-phone-board-empty-band` | P0 | board-main-scroll-empty-space | On a phone the page keeps the tallest lane's height, so scrolling to the bottom of the shown lane ends in an empty band (~126 px past the padding on the default Doing tab with 4 cards; half a screen on Review). P0 only because the done definition names phone width. |
| `qa-bug-phone-swimlanes-empty-cells` | P2 | board-display-options / design-phone | Phone, grouped by priority, Backlog tab: rows show tall empty grey boxes (sized by the hidden lanes). Likely the same cause. |
| `qa-bug-inbox-badge-counts-waiting-only` | P0 | inbox-important-only | Filed by qa-s10-cli; confirmed here in the browser (comment added): badge 3 while the page says "3 waiting on you · 5 unread" and the Waiting rows carry unread dots. The commit says it is deliberate: done definition vs design for the PM. |

Triage: #37 (the ResizeObserver notice).

## Per task

| Task | Result | What was checked | Bug |
|---|---|---|---|
| task-manual-order | PASS | **Real drag and drop** (Manual order on): last Backlog card dragged up between cards 1 and 2 (insertion line shown between them while held), first card dragged down below card 3, a card dropped on the top half of the first card (top) and in the empty part of the lane under the last card (bottom), a Backlog card dropped between two In progress cards (status in_progress + that place, toast "Moved ... to position 2 of 5 in In progress", Undo restores status and place). Each: DOM order, DB rank order, reload. Escape during a drag (over its own lane and over another): nothing moves, no `task_rank` event, no leftover dragging/drop styles or line. Without Manual order a drag inside the lane changes nothing and says "Switch to Manual order to arrange cards"; a drop on another lane still moves it. Same at 1024 and 1440, light and dark. Keyboard: Alt+Up/Down one place, Alt+Shift+Up/Down top/bottom, announces "position N of M in Backlog", focus stays on the card, "already at the top" at the top (no request), Ctrl+Z undoes; without Manual it says how. Phone (390): the grip shows on touch and is 44x44; Move menu has Move to top / Move to bottom (44 px rows) and both work. A touch long-press drag could not be driven in headless Chrome (the touchmove became a scroll: `pointercancel`, no drag started), so touch drag is not verified. | - |
| sprint-combobox | PASS | 36 sprints. Header box: focus opens the list of every active/planned sprint (closed hidden) in order with All sprints/No sprint pinned; typing "pay" narrows to Payments hardening, Payments v2, the first highlighted, live region "2 sprints match"; ArrowDown + Enter picks Payments v2; the board state (select value, URL, sprint strip, cards) equals the old select's change to the same sprint. Home/End; "zzz" shows "No sprint matches" and Enter does nothing; Esc closes and restores; typed-but-not-picked + Tab restores. Detail sheet: "holi" -> Holiday freeze, Enter saves it (DB), same event as the old select's change; Enter doesn't close the sheet; first Esc closes the list, the second the sheet. New task: "mobile" -> Mobile launch, Enter doesn't submit, Ctrl+Enter creates the task in Mobile launch. role/aria-controls/name "Sprint"; popup inside the window, no page overflow, contrast passes, 24 px rows (44 on the phone) at 390/1024/1440 in both themes. (Regression found by qa-s10-board-pages: the combobox stops the idle auto-reload, `qa-bug-auto-refresh-idle-blocked-by-sprint-combo`.) | - |
| board-main-scroll-empty-space | FAIL | 1440 lanes/list/swimlanes and 1024 lanes, light and dark: the page ends at the content plus its padding, just under the last card. Phone: the Ask the PM button never covers the last card, but the page keeps the tallest lane's height, so the shown lane ends in an empty band. | `qa-bug-phone-board-empty-band` (P0) |
| header-icons | PASS | Inbox, Triage (and Requests above 640 px) have different SVGs and different non-empty tooltips at 390 (Filters disclosure), 1024 and 1440 in both themes; at least 24 px (44 px on the phone); header one row at 1024 and 1440; header text contrast passes; no overflow. | - |
| board-leftovers-3 | PASS | Item by item below. | - |
| inbox-important-only | FAIL | Sections in order Waiting on you, Failures and QA bugs (the QA bug is there), Results; headings carry counts; Results has one roll-up per sprint ("No sprint: 1 task merged", "Sprint 3: 3", "Sprint 2: 3 tasks merged, 1 with warnings", "Sprint 1: 2"), no merged task as its own row; Enter expands a roll-up in place (its 3 tasks); "N other updates" comes last, collapsed, Enter expands it. No overflow, contrast passes, 44 px rows on the phone, both themes. Fails the badge: it counts what waits on you, not the unread items of the three sections. | `qa-bug-inbox-badge-counts-waiting-only` (P0, filed by qa-s10-cli) |
| feed-noise-2 | PASS | In the Activity rail: a relation added (and removed) through the board API adds one row, not two; a favourite and a saved view add no row; Ask the PM adds no duplicate rows and no "assistant run updated"; the detail sheet's Activity thread lists no inbox read/snooze events after the task was marked read and snoozed. | - |
| activity-shows-two-rows-for-every-board-quick-ed | PASS | One row per quick edit: P then 1, S + arrows + Enter, and a drag to another lane each add exactly one row for the task. | - |

### board-leftovers-3, item by item

| Item | Result | How |
|---|---|---|
| Bulk bar question/buttons overlap the undo toast (13-task confirm) | PASS | 13 cards selected, S then 5 (Done) asks "Move 13 tasks to Done? 1 has a worker running." while an undo toast shows: no box of the question, its buttons and the toast intersect at 1440, 1024 and 390 (screenshot `bulk-confirm-toast-390-dark.png`). |
| Batch update and its board_edit event not one transaction | n/a | Not board-visible; covered by the worker's unit tests (and qa-s10-cli). |
| Multi-card drag only tested with scripted DragEvents | PASS | Two cards selected with X, one dragged by its grip with a real pointer to the top of In progress: both move, together, in their order, at the drop. |
| display.js under 380 lines | PASS | 263 lines (`test_display_js_under_380_lines`). |
| Back/forward re-applies a saved view | PASS | Running now picked (URL has view=), go to Squads, Back: the board shows only the running task again. (A view pick replaces the history entry rather than adding one, so Back from one view to the previous one is not a thing.) |
| G then T swallowed T | PASS | G then T on a focused card goes to Triage. |
| Triage "found during" link / duplicate picker only see loaded tasks | not checked | Triage page: covered by qa-s10-board-pages. |
| Display options toggle for the comment chip | PASS | Display > Comments off hides the card's comment chip. |
| Dependency link shows the previous thread | not checked | A timing window; not reproduced in a test. |
| "Part of" link not keyboard reachable | PASS | U on a focused sub-task opens its parent's sheet. |
| Archived tasks behind the Done lane cap / note separator | not checked | Needs archived data; not seeded. |

## Sprint 9 bugs re-tested (qa-fixes-s9-a)

All six are fixed on `87ef55d`; their tests in `test_board_core.py` pass.

| Bug | Result | Test | Width/theme |
|---|---|---|---|
| `qa-bug-logo-hidden-on-phone` | PASS (per the PM decision) | `test_logo_on_phone` | 390 light and dark: no mark in the closed row; mark + name first row of the Filters disclosure (`header-filters-390-light.png`, `-dark.png`) |
| `qa-bug-ask-result-sprint-sprint` | PASS | `test_ask_result_says_sprint_once` | 1440 light |
| `qa-bug-burnup-strip-count-mismatch` | PASS | `test_burnup_counts_match_sprint_strip` | 1440 light (strip 3/17 done = burn-up 3 of 17) |
| `qa-bug-label-chip-no-ellipsis` | PASS | `test_long_label_chip_shows_ellipsis` | 1440 light; sweep shots at 1024/1440 show "needs-design-review..." with an ellipsis |
| `qa-bug-touch-logo-link-24px` | PASS | `test_touch_header_logo_link_44px`, `test_header_one_row_no_overflow` | 1024 and 1280 touch, light and dark |
| `qa-bug-phone-move-button-40px` | PASS | `test_cards_phone_targets_44px` | 390 light |

## Surface x width x theme

### Sprint 10 surfaces

PASS means: the check in the test passed, no page overflow, overlays inside
the window, text contrast passes, and the screenshot looked right.

| Surface | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark | Bug / shot |
|---|---|---|---|---|---|---|---|
| Real drag in a lane (insertion line, drop, reload) | n/a (touch drag not drivable; Move menu PASS) | n/a (Move menu PASS) | PASS | PASS | PASS | PASS | `drag-line-1440-light.png` |
| Sprint combobox, header (typed "pay" / "sprint 2") | PASS (in Filters) | PASS | PASS | PASS | PASS | PASS | `combo-header-1440-light.png` |
| Sprint combobox, detail sheet | PASS | PASS | PASS | PASS | PASS | PASS | `combo-detail-390-light.png` |
| Sprint combobox, New task form | - | - | - | - | PASS | - | (keyboard path at 1440 light) |
| Inbox sections, roll-ups, summary line | PASS | PASS | PASS | PASS | PASS | PASS | layout PASS; badge FAIL: `qa-bug-inbox-badge-counts-waiting-only` |
| Header icons and tooltips | PASS | PASS | PASS | PASS | PASS | PASS | - |
| Phone Filters disclosure: mark + name first row | PASS | PASS | n/a | n/a | n/a | n/a | `header-filters-390-light.png`, `header-filters-390-dark.png` |
| Scroll to the bottom, lanes | FAIL | FAIL | PASS | PASS | PASS | PASS | `qa-bug-phone-board-empty-band`: `phone-bottom-default-390-light.png`, `phone-bottom-review-390-dark.png` |
| Scroll to the bottom, list | PASS | PASS | - | - | PASS | PASS | - |
| Scroll to the bottom, swimlanes | FAIL | FAIL | - | - | PASS | PASS | `qa-bug-phone-swimlanes-empty-cells`: `phone-swimlanes-backlog-390-light.png` |
| Bulk confirm (13 tasks) with the undo toast | PASS | PASS | PASS | PASS | PASS | PASS | light: the test; dark: the shots, looked at (`bulk-confirm-toast-390-dark.png`) |
| Activity rail, one row per edit/relation | - | - | - | - | PASS | - | (1440 light: the rail shows from 1280) |

("-": not checked at that width/theme.)

### Board core sweep (`board_qa.py sweep`, the Sprint 9 surfaces)

The automatic checks (page overflow, header one row at >= 1024, header
overlaps, overlays inside the window, clipped header text, page errors,
WCAG text contrast) passed on all 84 rows (3 first-run issues, a render
timeout under load and the benign ResizeObserver notice, re-run clean).
FAIL rows are where a filed bug shows, found by the tests.

| Surface | Width | Theme | Result | Notes |
|---|---|---|---|---|
| Board (lanes, cards, sprint strip, burn-up) | 390 | light | FAIL | page as tall as the tallest lane: empty band under the shown lane at the bottom: `qa-bug-phone-board-empty-band` |
| Board showing a closed sprint (Show closed on) | 390 | light | PASS | - |
| Detail sheet of a parent task (relations) | 390 | light | PASS | - |
| Command menu | 390 | light | PASS | - |
| Card menu (Shift+F10) | 390 | light | PASS | - |
| Undo toast after a quick edit | 390 | light | PASS | - |
| Ask the PM box | 390 | light | PASS | - |
| New task dialog | 390 | light | PASS | - |
| Display options popover | 390 | light | PASS | - |
| Board grouped by priority (swimlanes) | 390 | light | FAIL | rows sized by the hidden lanes: `qa-bug-phone-swimlanes-empty-cells`, `qa-bug-phone-board-empty-band` |
| List layout (Ctrl+B) | 390 | light | PASS | - |
| Views menu | 390 | light | PASS | - |
| Inbox page | 390 | light | FAIL | badge counts only Waiting on you: `qa-bug-inbox-badge-counts-waiting-only` |
| Bulk bar with the Priority menu | 390 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 390 | dark | FAIL | `qa-bug-phone-board-empty-band` |
| Board showing a closed sprint (Show closed on) | 390 | dark | PASS | - |
| Detail sheet of a parent task (relations) | 390 | dark | PASS | - |
| Command menu | 390 | dark | PASS | - |
| Card menu (Shift+F10) | 390 | dark | PASS | - |
| Undo toast after a quick edit | 390 | dark | PASS | - |
| Ask the PM box | 390 | dark | PASS | - |
| New task dialog | 390 | dark | PASS | - |
| Display options popover | 390 | dark | PASS | - |
| Board grouped by priority (swimlanes) | 390 | dark | FAIL | `qa-bug-phone-swimlanes-empty-cells`, `qa-bug-phone-board-empty-band` |
| List layout (Ctrl+B) | 390 | dark | PASS | - |
| Views menu | 390 | dark | PASS | - |
| Inbox page | 390 | dark | FAIL | `qa-bug-inbox-badge-counts-waiting-only` |
| Bulk bar with the Priority menu | 390 | dark | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1024 | light | PASS | - |
| Board showing a closed sprint (Show closed on) | 1024 | light | PASS | - |
| Detail sheet of a parent task (relations) | 1024 | light | PASS | - |
| Command menu | 1024 | light | PASS | - |
| Card menu (Shift+F10) | 1024 | light | PASS | - |
| Undo toast after a quick edit | 1024 | light | PASS | - |
| Ask the PM box | 1024 | light | PASS | - |
| New task dialog | 1024 | light | PASS | - |
| Display options popover | 1024 | light | PASS | - |
| Board grouped by priority (swimlanes) | 1024 | light | PASS | - |
| List layout (Ctrl+B) | 1024 | light | PASS | - |
| Views menu | 1024 | light | PASS | - |
| Inbox page | 1024 | light | FAIL | `qa-bug-inbox-badge-counts-waiting-only` |
| Bulk bar with the Priority menu | 1024 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1024 | dark | PASS | - |
| Board showing a closed sprint (Show closed on) | 1024 | dark | PASS | - |
| Detail sheet of a parent task (relations) | 1024 | dark | PASS | - |
| Command menu | 1024 | dark | PASS | - |
| Card menu (Shift+F10) | 1024 | dark | PASS | - |
| Undo toast after a quick edit | 1024 | dark | PASS | - |
| Ask the PM box | 1024 | dark | PASS | - |
| New task dialog | 1024 | dark | PASS | - |
| Display options popover | 1024 | dark | PASS | - |
| Board grouped by priority (swimlanes) | 1024 | dark | PASS | - |
| List layout (Ctrl+B) | 1024 | dark | PASS | - |
| Views menu | 1024 | dark | PASS | - |
| Inbox page | 1024 | dark | FAIL | `qa-bug-inbox-badge-counts-waiting-only` |
| Bulk bar with the Priority menu | 1024 | dark | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1440 | light | PASS | - |
| Board showing a closed sprint (Show closed on) | 1440 | light | PASS | re-run alone (first run: the benign ResizeObserver notice) |
| Detail sheet of a parent task (relations) | 1440 | light | PASS | - |
| Command menu | 1440 | light | PASS | - |
| Card menu (Shift+F10) | 1440 | light | PASS | - |
| Undo toast after a quick edit | 1440 | light | PASS | - |
| Ask the PM box | 1440 | light | PASS | - |
| New task dialog | 1440 | light | PASS | - |
| Display options popover | 1440 | light | PASS | - |
| Board grouped by priority (swimlanes) | 1440 | light | PASS | - |
| List layout (Ctrl+B) | 1440 | light | PASS | - |
| Views menu | 1440 | light | PASS | - |
| Inbox page | 1440 | light | FAIL | `qa-bug-inbox-badge-counts-waiting-only` (`inbox-1440-light.png`) |
| Bulk bar with the Priority menu | 1440 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1440 | dark | PASS | - |
| Board showing a closed sprint (Show closed on) | 1440 | dark | PASS | re-run alone (first run: the benign ResizeObserver notice) |
| Detail sheet of a parent task (relations) | 1440 | dark | PASS | - |
| Command menu | 1440 | dark | PASS | - |
| Card menu (Shift+F10) | 1440 | dark | PASS | - |
| Undo toast after a quick edit | 1440 | dark | PASS | - |
| Ask the PM box | 1440 | dark | PASS | - |
| New task dialog | 1440 | dark | PASS | - |
| Display options popover | 1440 | dark | PASS | - |
| Board grouped by priority (swimlanes) | 1440 | dark | PASS | - |
| List layout (Ctrl+B) | 1440 | dark | PASS | re-run alone (first run: render timeout under load) |
| Views menu | 1440 | dark | PASS | - |
| Inbox page | 1440 | dark | FAIL | `qa-bug-inbox-badge-counts-waiting-only` |
| Bulk bar with the Priority menu | 1440 | dark | PASS | - |

84 rows, 72 PASS, 12 FAIL; every FAIL names its bug.

## Not covered, or unsure

- Touch drag on the phone: headless Chrome turns the touch long-press +
  move into a scroll (`pointercancel`), so no HTML5 drag starts; the
  phone's way (Move > Move to top/bottom) was checked instead. On a real
  phone the grip may or may not start a drag.
- Dragging to a place outside the window (lane or page auto-scroll while
  dragging) was not driven: the drag tests use a tall window so the whole
  lane is visible. Lanes scroll inside themselves at desktop widths.
- Swimlane rows with Manual order (a drop inside a row's lane cell) were
  not dragged.
- board-leftovers-3: the triage-page item, the dependency-link timing and
  the archived-tasks items were not checked (see the table).
- Main moved from `87ef55d` to `823dbd7` during the pass (requests.js and a
  feed sentence); not re-run on the newer main.
