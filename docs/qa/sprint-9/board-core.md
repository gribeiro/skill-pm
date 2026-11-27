# QA Sprint 9: board core surfaces in a real browser

QA task: `qa-s9-board-core`. Branch `pm/qa-s9-board-core`.

**Main tested: `0e5eaaf`** (Merge pm/header-icons; includes the header icons
for Inbox, Triage and Requests). Tested on 2026-11-27.

## How it was tested

- Harness: `scripts/qa/board_qa.py` (stdlib only). It seeds a throwaway
  `PM_DB` with realistic data (Sprints 1 and 2 closed, Sprint 3 active,
  Sprint 4 planned, tasks in every status, labels incl. a 29-character one,
  a parent with three sub-tasks, a duplicate and a related link, two squads,
  runs, comments, a merge, a second project), serves it with
  `pmtool.server.BoardServer` on a free port (plugins mounted, so the
  burn-up shows), and drives headless Chrome over CDP with the client in
  `scripts/board_shots.py`. Keys go through `Input.dispatchKeyEvent`,
  clicks and right-clicks through `Input.dispatchMouseEvent`; checks read
  the DOM and the temp DB. `PM_CLAUDE_BIN` is the fake assistant
  (`tests/fake_assistant.py`) or a missing path (offline); no model was
  called. The real DB and the board on 8765 were never opened.
- Widths: 390x844 (phone, touch, 2x), 1024x768, 1440x900; touch also at
  1024 and 1280 for design-touch-header. Light and dark
  (`prefers-color-scheme` emulated), reduced motion.
- Tests: `tests/qa/test_board_core.py` (29 tests: one or more per task,
  main path plus an edge case; 6 are `expectedFailure` for the bugs below).
  Run: `python3 -m unittest discover -s tests/qa -t .` (skips without Chrome).
- Layout sweep: `python3 scripts/qa/board_qa.py sweep --out DIR` opens 14
  surfaces at each width x theme, takes a screenshot and checks: page
  overflow, header rows (one row at >= 1024), header overlaps, overlays
  inside the window, clipped header text, page errors, and WCAG text
  contrast (4.5:1, 3:1 for large text; labels of disabled controls exempt).
  Every screenshot was also looked at. The 84 screenshots are kept outside
  the repo; only the bug screenshots are committed, under
  `docs/qa/shots/sprint-9/core/`.

## Bugs filed

| Bug | Priority | Task | What |
|---|---|---|---|
| `qa-bug-logo-hidden-on-phone` | P0 | servicepm-logo | No ServicePM logo anywhere in the phone header (390), not even in the Filters disclosure. Looks deliberate in docs/design/direction.md, so it is a conflict for the PM to settle; P0 because servicepm-logo's done definition says "at desktop and phone widths". |
| `qa-bug-burnup-strip-count-mismatch` | P2 | sprint-burnup (+ task-relations) | Strip says 4/18 done, burn-up says 3 of 17: the strip counts a done duplicate, the burn-up and stats leave it out. |
| `qa-bug-ask-result-sprint-sprint` | P2 | board-request-assistant | The Ask the PM result shows "Sprint Sprint 3" for a filed task. |
| `qa-bug-label-chip-no-ellipsis` | P2 | task-labels, design-cards | A long label chip is cut mid-letter with no ellipsis and loses its rounded end (`display: inline-flex` defeats `text-overflow`). |
| `qa-bug-phone-move-button-40px` | P2 | design-cards, design-phone | Card Move buttons are 40 px tall on phones (44 px required on phones and touch). |
| `qa-bug-touch-logo-link-24px` | P2 | design-touch-header | With a coarse pointer every header control is 44 px except the home logo link (24x24). |

Two non-bug observations went to triage (#24: the board server prints
tracebacks for dropped connections; #25: Activity shows two rows per quick
edit).

## Per task

| Task | Result | What was checked (main path; edge case) | Bug |
|---|---|---|---|
| board-hide-closed-sprints | PASS | Closed sprints not in the picker; "2 closed sprints hidden" note; under All sprints their tasks are not on the board; Show closed (mouse) brings the options and the 7 tasks back, persisted in localStorage and across a reload. Edge: hiding again while a closed sprint is selected falls back to the active sprint. Phone: the toggle is in the Filters disclosure. | - |
| board-command-menu | PASS | Keyboard only: Ctrl+K on a focused card, focus in the box, "Selected task: ..." shown, typing ranks "Set priority to P0" first, Enter applies it (DB) and focus returns to the card; recent command listed first on another task; ArrowDown moves the active row; Go to Squads. Edge: Esc closes without running and restores focus. Phone: Command menu button in the Filters disclosure opens it full-screen. | - |
| board-quick-edits | PASS | Keyboard: P + 1 sets P0 (DB), toast "Changed priority ... to P0", Ctrl+Z undoes; S + ArrowDown + Enter moves the card, Ctrl+Z undoes; Shift+F10 opens the card menu (Open, status, priority, owner, Copy slug, plus favourites/select). Mouse: right-click opens the menu at the pointer inside the window, Change owner -> worker, the toast's Undo button reverts; hover + A targets the card under the pointer. Edge: Esc closes the menu and focus goes back to the card. | - |
| sprint-burnup | PASS | Inline SVG in the sprint strip with scope, started and completed series, role=img labelled by a summary sentence ("3 of 17 done, 9 started; scope went from 0 to 17 ..."); a closed sprint shows the whole sprint with an ideal-pace line ("4 of 4 done"); folded with the strip on the phone, no overflow; contrast passes both themes. The counts disagree with the strip's (P2 bug). | `qa-bug-burnup-strip-count-mismatch` (P2) |
| board-new-task | PASS | Backlog + opens the form with focus in Title, sprint defaults to the active one, slug preview "add-a-size-guide-to-product-pages" with the branch; Ctrl+Enter creates it in Backlog/Sprint 3, event source `local-board`, card appears. Edges: Esc after typing asks first (Keep editing / Discard), Discard creates nothing; empty title shows an inline error. | - |
| board-request-assistant | PASS | UI side against the fake assistant: C opens Ask the PM with focus in the text box, Send is last; Ctrl+Enter stores the request (DB), the box shows the result (what was understood, the task filed with priority and sprint, assumptions, what happens next); Undo deletes the filed task; "Write the task myself" carries the text into the New task form. Offline (no claude binary): the request is still stored and the box and Requests panel say so. Copy bug in the result. | `qa-bug-ask-result-sprint-sprint` (P2) |
| task-labels (UI) | PASS | Chips on cards with "+2 more" overflow; `?label=payments` filters the board and sets the label picker; adding "Support" in the detail sheet (keyboard) stores "support" (lowercased). Edge: a 29-character label stays inside the card, but is cut without an ellipsis (P2 bug). | `qa-bug-label-chip-no-ellipsis` (P2) |
| board-display-options | PASS | Shift+V opens the popover; Group by priority shows swimlanes; the choice is stored server-side (prefs table) and applied after a reload with localStorage cleared; Ctrl+B switches to the list layout and back; keyboard quick edit still works while grouped. Edge: Reset to default removes the grouping. "Show empty groups" is low-contrast only while disabled (exempt). | - |
| board-saved-views | PASS | V opens the Views menu with All tasks, Needs me, Running now, Recently done; Running now shows only the running task; "Save current view..." with a label filter stores a view (views table) with the filter in its definition. Edge: the view is in the URL, and opening that URL in a fresh page applies it. | - |
| board-inbox | PASS | /inbox lists items grouped (Needs you, Updates) with unread dots; unread count in the header button and the tab title ("(11) Inbox"); Mark read updates the count and stores read_at (DB); H on a row opens the snooze menu, Enter snoozes (snoozed_until in DB). Edge: Mark all read -> "All read", count gone from the title. | - |
| board-bulk-edit | PASS | X on two cards shows "2 selected"; P + 1 sets both to P0 (DB); one Ctrl+Z reverts both. Edge: Esc clears the selection and hides the bar. | - |
| task-relations (UI) | PASS | Parent card shows "1 of 3 done" with a progress bar; sub-task cards say "Part of Redesign the checkout"; the detail sheet lists the three children and stays inside the window. Edge: the duplicate is in Done with "Duplicate of ...". | - |
| design-header | PASS | One header row and no overflow or overlap at 1024 and 1440 on /, /squads and /inbox, light and dark; no overflow at 390; header contrast passes. | - |
| design-cards | FAIL | Focus ring on cards, 24 px targets with a mouse, chips and states look right in both themes. Fails the 44 px touch target on phones (Move is 40 px) and the long label chip truncation. | `qa-bug-phone-move-button-40px` (P2), `qa-bug-label-chip-no-ellipsis` (P2) |
| design-sheet | PASS | Detail sheet, command menu, new-task dialog, Ask box, card menu, bulk menu, toast: inside the window at all widths, full-screen on the phone, contrast passes, primary button last in New task and Ask. | - |
| design-strips | PASS | Sprint strip, burn-up, needs-you strip, closed-sprint view: no overflow, contrast passes both themes, phone strip folded. | - |
| design-phone | FAIL | Segmented lane bar, Filters disclosure, folded strip, full-screen sheets and dialogs, the FAB pill leaves room under the last card. Fails the 44 px touch target for Move. | `qa-bug-phone-move-button-40px` (P2) |
| design-touch-header | FAIL | Touch emulated at 1024 and 1280 on /, /squads and /inbox, light and dark: one row, no overflow, every control 44 px, except the home logo link (24 px). | `qa-bug-touch-logo-link-24px` (P2) |
| design-sweep | PASS | No horizontal overflow on any of the 14 surfaces at 390/1024/1440 in either theme; header one row at 1024/1440; contrast passes (see the matrix). | - |
| design-xs-markup-followups | PASS | Cancel before Create task in the New task dialog and "Write the task myself" before Send in Ask the PM (primary last); Inbox, Triage and Requests have different icons. | - |
| servicepm-logo | FAIL | Desktop: the lockup (mark + "ServicePM") shows in the header in light and dark, the favicon is `/favicon.svg` served as image/svg+xml. Phone: no logo at all. | `qa-bug-logo-hidden-on-phone` (P0) |
| header-icons | PASS | Inbox, Triage and Requests icons are different SVGs with different titles/names at 1440 and 1024, and at 390 (Inbox and Triage in the Filters disclosure; Requests lives in the Ask box on phones by design); each at least 24 px; header still one row at 1024 and 1440. | - |
| conflict-free-lists | PASS | The board looks and behaves the same: five lanes render, `/modules.js` is served, no page errors on /, /squads, /inbox, /triage and /settings, and every interaction above works. A pixel diff against the pre-change main was not repeated (that main is long gone); the screenshots were reviewed instead. | - |

## Surface x width x theme

Light/dark at 390 (phone, touch), 1024 and 1440. PASS means: no page
overflow, header on one row (>= 1024) with no overlaps, overlay inside the
window, no clipped header text, no page errors, text contrast passes, and
the screenshot looked right.

| Surface | Width | Theme | Result | Notes |
|---|---|---|---|---|
| Board (lanes, cards, sprint strip, burn-up) | 390 | light | FAIL | no logo in the phone header: `qa-bug-logo-hidden-on-phone`; Move buttons 40 px: `qa-bug-phone-move-button-40px` |
| Board showing a closed sprint (Show closed on) | 390 | light | PASS | - |
| Detail sheet of a parent task (relations) | 390 | light | PASS | - |
| Command menu | 390 | light | PASS | - |
| Card menu (Shift+F10) | 390 | light | PASS | - |
| Undo toast after a quick edit | 390 | light | PASS | - |
| Ask the PM box | 390 | light | PASS | - |
| New task dialog | 390 | light | PASS | - |
| Display options popover | 390 | light | PASS | - |
| Board grouped by priority (swimlanes) | 390 | light | PASS | - |
| List layout (Ctrl+B) | 390 | light | PASS | - |
| Views menu | 390 | light | PASS | - |
| Inbox page | 390 | light | PASS | - |
| Bulk bar with the Priority menu | 390 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 390 | dark | FAIL | no logo in the phone header: `qa-bug-logo-hidden-on-phone`; Move buttons 40 px: `qa-bug-phone-move-button-40px` |
| Board showing a closed sprint (Show closed on) | 390 | dark | PASS | - |
| Detail sheet of a parent task (relations) | 390 | dark | PASS | - |
| Command menu | 390 | dark | PASS | - |
| Card menu (Shift+F10) | 390 | dark | PASS | - |
| Undo toast after a quick edit | 390 | dark | PASS | - |
| Ask the PM box | 390 | dark | PASS | - |
| New task dialog | 390 | dark | PASS | - |
| Display options popover | 390 | dark | PASS | - |
| Board grouped by priority (swimlanes) | 390 | dark | PASS | - |
| List layout (Ctrl+B) | 390 | dark | PASS | - |
| Views menu | 390 | dark | PASS | - |
| Inbox page | 390 | dark | PASS | - |
| Bulk bar with the Priority menu | 390 | dark | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1024 | light | FAIL | long label chip cut without an ellipsis: `qa-bug-label-chip-no-ellipsis`; strip 4/18 vs burn-up 3 of 17: `qa-bug-burnup-strip-count-mismatch` |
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
| Inbox page | 1024 | light | PASS | - |
| Bulk bar with the Priority menu | 1024 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1024 | dark | FAIL | long label chip cut without an ellipsis: `qa-bug-label-chip-no-ellipsis`; strip 4/18 vs burn-up 3 of 17: `qa-bug-burnup-strip-count-mismatch` |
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
| Inbox page | 1024 | dark | PASS | - |
| Bulk bar with the Priority menu | 1024 | dark | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1440 | light | FAIL | long label chip cut without an ellipsis: `qa-bug-label-chip-no-ellipsis`; strip 4/18 vs burn-up 3 of 17: `qa-bug-burnup-strip-count-mismatch` |
| Board showing a closed sprint (Show closed on) | 1440 | light | PASS | - |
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
| Inbox page | 1440 | light | PASS | - |
| Bulk bar with the Priority menu | 1440 | light | PASS | - |
| Board (lanes, cards, sprint strip, burn-up) | 1440 | dark | FAIL | long label chip cut without an ellipsis: `qa-bug-label-chip-no-ellipsis`; strip 4/18 vs burn-up 3 of 17: `qa-bug-burnup-strip-count-mismatch` |
| Board showing a closed sprint (Show closed on) | 1440 | dark | PASS | - |
| Detail sheet of a parent task (relations) | 1440 | dark | PASS | - |
| Command menu | 1440 | dark | PASS | - |
| Card menu (Shift+F10) | 1440 | dark | PASS | - |
| Undo toast after a quick edit | 1440 | dark | PASS | - |
| Ask the PM box | 1440 | dark | PASS | - |
| New task dialog | 1440 | dark | PASS | - |
| Display options popover | 1440 | dark | PASS | - |
| Board grouped by priority (swimlanes) | 1440 | dark | PASS | - |
| List layout (Ctrl+B) | 1440 | dark | PASS | - |
| Views menu | 1440 | dark | PASS | - |
| Inbox page | 1440 | dark | PASS | - |
| Bulk bar with the Priority menu | 1440 | dark | PASS | - |
| Header, touch pointer (/, /squads, /inbox) | 1024 | light | FAIL | one row, no overflow; logo link 24 px: `qa-bug-touch-logo-link-24px` |
| Header, touch pointer (/, /squads, /inbox) | 1024 | dark | FAIL | one row, no overflow; logo link 24 px: `qa-bug-touch-logo-link-24px` |
| Header, touch pointer (/, /squads, /inbox) | 1280 | light | FAIL | one row, no overflow; logo link 24 px: `qa-bug-touch-logo-link-24px` |
| Header, touch pointer (/, /squads, /inbox) | 1280 | dark | FAIL | one row, no overflow; logo link 24 px: `qa-bug-touch-logo-link-24px` |

88 rows, 78 PASS, 10 FAIL. Every FAIL row names its bug.

The automatic checks passed on all 84 surface x width x theme rows; the
FAIL rows are the board rows where a filed bug is visible (and the touch
header rows), found by the tests and by looking at the screenshots.

## Not covered, or unsure

- Drag and drop between lanes was not driven (moves were made by keys, the
  card menu, the command menu and the bulk bar).
- board-display-options' "applied before first paint without a flash" was
  not measured (only that a reload with no local cache comes back grouped).
- board-request-assistant: the multiple-choice question flow (fake
  assistant `[ask]` mode), Retry after a failure and the running cost were
  not driven; only success, Undo, "Write the task myself" and offline.
- conflict-free-lists: no pixel diff against the pre-change main.
- Contrast is measured on the text on screen in each screenshot state, not
  on every label colour; chips that were not on screen were not measured.
