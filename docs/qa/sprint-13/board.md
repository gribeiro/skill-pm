# QA Sprint 13: board re-test in Chrome, phone board after every page, grouped pickers

QA task: `qa-s13-board` (parent `qa-sprint-13`). Branch `pm/qa-s13-board`
from main; no product file changed.

**Main tested: `3040580`** (Merge pm/board-fixes-s12). Tested on 2026-11-27
in headless Chrome over CDP.

Result: all ten board-fixes-s12 items pass by their own steps (every
`expectedFailure` / `known_bug` marker in `test_board_s12.py` and
`test_board_pages_s12.py` is gone and those tests pass). The phone board
after every page is fixed (by URL and by link, Back and Forward, dark, 768
px). The grouped pickers group as `pm sprint list` with 6 milestones and 40
sprints, filter and walk by keyboard correctly, but **the list can't be
scrolled** (P1, a combobox bug older than the grouping that 40 sprints make
plain). The phone header overflows by 25 px in projects without Triage
items when a plugin link shows (P1). One P2 a11y nit. Duplicate counts on
the strip, burn-up, milestone line and Insights agree with `pm`. Every
earlier board module passes on main.

## How it was tested

- Harness: `scripts/qa/board_pages_qa.py` (temp `PM_DB`/`PM_HOME`,
  `PM_SECRETS=file`, in-process `BoardServer` on a free port, headless
  Chrome, the fake assistant; `pm` subprocesses on the temp DB; writes send
  `X-PM-Token`), `scripts/qa/s12_pages_lib.py`, and new
  `scripts/qa/s13_board_lib.py`:
  - `seed_s13` = Sprint 12's pages seed plus **fleet** (6 milestones in this
    order: Alpha launch (8 sprints: 3 closed, the active Alpha 4, 4
    planned), Shipped (closed, at position 2, 4 closed sprints), Beta + a
    67-character name (6 planned, two long sprint names), Empty milestone,
    Gamma (5), Delta (6: 2 closed); 11 sprints in no milestone (3 closed, a
    long name); positions interleave the milestones) and **dups**
    (milestone "Dup milestone", sprints D1, D2 closed and D3 active, with a
    done duplicate, a reopened duplicate (moved out of done), a duplicate of
    a task still open, a carried duplicate later done again).
  - picker helpers (`TREE_JS`: the drawn list with each group's heading,
    accessible name and rows; `expected_groups()` from `pm sprint list
    --json`; `ax_listbox()` from `Accessibility.getFullAXTree`), the phone
    screen signature (`SCREEN_JS`: the shown children of `header.top`,
    `.wrap` and `main`, `#lane-bar`, the lanes in view), and
    `python3 scripts/qa/s13_board_lib.py OUT py:FILE` for probes.
- The real DB and the live board on 8765 were never opened; no model was
  called. The only real-store writes are this task's `pm task add` bugs.

## Sprint 12 modules tidied (step 1 and 2)

| Module | Test | Was | Now |
| --- | --- | --- | --- |
| `test_board_s12.py` | `Insights::test_one_is_singular` | expectedFailure (qa-bug-insights-one-plural-wording) | passes (d82fa51) |
| `test_board_s12.py` | `TabletLeftovers::test_search_row_one_line_from_840_long_label` | expectedFailure (qa-bug-search-row-wraps-with-long-label) | passes (0836344) |
| `test_board_pages_s12.py` | `MilestonesOnTheBoard::test_header_picker_groups_by_milestone` | known_bug (qa-bug-sprint-picker-not-grouped-by-milestone) | passes (39e2cc1) |
| `test_board_pages_s12.py` | `SprintUpdates::test_tab_out_closes_the_popover` | known_bug (qa-bug-sprint-update-popover-stays-open-after-ta) | passes (50764c8) |
| `test_board_pages_s12.py` | `ModelsRemoveConfirm::test_escape_keeps_the_model` | known_bug (qa-bug-model-remove-confirm-no-escape) | passes (91ab0ad); now also checks focus back on Remove |
| `test_board_pages_s12.py` | `SettingsWritesToken::test_write_while_the_server_is_down` | known_bug (qa-bug-settings-write-offline-says-failed-to-fet) | passes (66f7907); now also checks the sentence (role=alert above the buttons) and the kept text |
| `test_board_pages_s12.py` | `PluginPages::test_phone_lane_tabs_back_after_a_page_opened_by_url` | known_bug (qa-bug-phone-lane-tabs-missing-after-page) | passes (2157705, 338fe85) |
| `test_board_pages_s12.py` | `PluginPages::test_skip_link_only_where_the_board_is` | known_bug (qa-bug-skip-link-on-pages-without-board) | passes (88f45eb) |

PM decision (step 2): `MilestonesOnTheBoard.test_pickers_show_each_sprints_milestone`
is **renamed `test_pickers_group_sprints_under_their_milestone`** and
rewritten: with "Later" taken out of Q1 platform for the test (a sprint in
no milestone), the header picker, the task sheet's and New task's Sprint
fields each show the headings in `pm sprint list`'s milestone order, then
"No milestone"; every sprint under its own milestone's heading; each group
named "Milestone X" (or "No milestone"); one Active/Planned/Closed marker
and no second "Milestone:" line; "All sprints"/"No sprint" outside the
groups; typing "Q1 plat" keeps only Platform 1 and 2 under the "Q1
platform" heading. `known_bug()` stays in the module for future bugs; no
marker is left in either module.

## Fixed bugs re-tested by their own steps

| Item | Result | How |
| --- | --- | --- |
| qa-bug-sprint-picker-not-grouped-by-milestone (P0) | **pass** | The rewritten s12 test (demo) and `GroupedPickers` on fleet (below): grouped by milestone in pm's order in all three pickers, no second line. |
| qa-bug-phone-lane-tabs-missing-after-page (P1) | **pass** | s12 test (/hello, /inbox, /insights, /settings by URL, Board) and `PhoneAfterEveryPage` (below). |
| qa-bug-search-row-wraps-with-long-label | **pass** | s12 test: 840/904/936 mouse, 900/960/1016 touch one line, 641 touch two lines, light and dark, with the 29-character label (the Label select capped, ellipsis). |
| qa-bug-insights-one-plural-wording | **pass** | s12 test: "of 21 tasks, 1 duplicate left out", "Sprint 2: 1 QA bug, 1 fixed". |
| qa-bug-model-remove-confirm-no-escape | **pass** | /settings/models, Remove on local-llama, Escape: the row closes, focus on Remove, the model kept. |
| qa-bug-settings-write-offline-says-failed-to-fet | **pass** | Settings > Milestones on a copy server, server stopped, Add milestone: "Couldn't reach the board server. Your change wasn't saved; try again when it's back." (role=alert, above the buttons), Name not invalid, "QA while down" kept. |
| qa-bug-skip-link-on-pages-without-board | **pass** | /hello, /insights, /settings/milestones, /inbox, /triage at 1440: no usable skip link to a hidden board. |
| qa-bug-sprint-update-popover-stays-open-after-ta | **pass** | Popover open, focus on Post update, Tab x3: the popover is closed (or focus inside). |
| leftovers-board-leftovers-6 | **pass** (item 1) | `Leftovers::test_triage_icon_clear_of_its_badge_at_390`: 7, 99 and 120 new Triage items at 390, both themes: no point of the icon under the badge (at 120 the boxes touch, ~10 px² of the svg's empty corner), button 44x44. Item (2) (what Insights would need to be a plugin) was a note, not changed; nothing to test. |
| reopened-milestone-row-jumps | **pass** | `Leftovers::test_reopened_milestone_row_moves_at_once`: close a new milestone (it moves among the closed), Reopen, the order sampled every 50 ms for 2 s: one move, straight to `pm milestone list`'s order. |

## Regressions most likely from the fixes

### Phone board after every page (`PhoneAfterEveryPage`) - pass

Pages: /inbox, /insights, /settings, /settings/milestones, /settings/models,
/settings/plugins, /settings/board, /squads, /squad/web, /triage, /hello
(/requests is not a page: 404; Requests is a panel).

- **By URL** at 390 (light): each page, tap Board: the board equals a fresh
  load (same shown header, `.wrap` and `main` parts, no `view-*` class left,
  no sideways scroll), `#lane-bar` shown with 5 tabs, one marked current
  and that lane alone in view; tapping Review then Backlog scrolls the
  board to each. Back shows the page again (its class, no lane tabs);
  Forward the board with its tabs.
- **By link** at 390: Squads (header), Triage (header icon), Insights,
  Settings and Hello (in the Filters disclosure), Inbox (G then I: the Inbox
  button is not in the phone header). Then Board, Back, Back, Forward,
  Forward: the same checks at each step.
- Two pages in a row in dark (Insights, Settings > Milestones by URL, Triage
  by link, Board): pass.
- 768 px touch tablet: each page by URL then Board: the board as a fresh
  load, 5 lanes, no lane tabs, no sideways scroll.
- Seen while testing (filed, see bugs): in projects other than the seed's
  demo the phone header itself is wider than the screen
  (`PhoneHeaderFits`).

### Grouped pickers at scale (`GroupedPickers`, fleet: 6 milestones, 40 sprints)

| Check | Result |
| --- | --- |
| Headings and membership = `pm sprint list` (header, closed hidden: 28 open sprints; Empty milestone has no heading) | pass |
| "Show closed" on: all 40, the closed milestone last as "Shipped (closed)" (pm lists closed milestones last too), closed sprints in their milestone | pass |
| Task sheet: open sprints; a task of the closed sprint Shipped 4 shows it disabled under "Shipped (closed)"; New task: open sprints only | pass |
| Active sprint: picked, Active marker, highlighted on open | pass |
| In a group the rows are active, planned, closed (the documented select order), not `pm sprint list`'s position order (Alpha 4-8 then 1-3 with Show closed) | as designed, recorded |
| Typing: "gamma" (Gamma heading, 5 rows), "Gamma 3", "loose 9" (No milestone), a milestone's long name, "alpha 4", "4" (one row under each of 5 headings), "empty milestone" and "zzz" (no headings, "No sprint matches"); pinned rows stay; first match highlighted; Enter picks it | pass |
| Keyboard: Home, then ArrowDown walks every row in order (aria-activedescendant), never a heading; clamps at the end; ArrowUp; Enter picks; Escape drops the typed text, keeps the value | pass |
| **Scroll inside the list** (ArrowDown past the 7th row, mouse wheel) | **fail: qa-bug-sprint-picker-list-wont-scroll** |
| 390/1024/1440 x light/dark, header (390: in Filters), sheet, New task: the list inside the window, no sideways scroll, no row past the list's edge (long names), text and heading contrast >= 4.5 | pass |
| AX tree: groups named "Milestone X", options named, no unnamed node, headings not separate nodes | pass, except the "No milestone" group's name: **qa-bug-no-milestone-group-name-uppercase** (P2) |

### Duplicate counts (`DuplicateCounts`, dups) - pass

What the page shows, against the CLI (the CLI worker checks the numbers in
node):

- Active D3 at 1440 light, 1024 dark, 390 light: strip "1/6 done" =
  `pm sprint show D3` (counts sum 6, done 1; 2 done duplicates left out) =
  `pm stats --burnup --sprint D3` (scope 6, completed 1) = the burn-up
  summary "1 of 6 done"; the legend's counts = `pm sprint show`'s; the
  milestone line "4 of 9 tasks done" = `pm milestone show`.
- Closed D1 and D2 (Show closed on): strip = burn-up on the page =
  `pm stats --burnup` (D1 2/2, D2 1/2); done = `pm sprint show`. D1's
  carried a4 (a reopened duplicate, later done in D2) is not counted in D1:
  consistent across all three.
- Insights (1440 light, 390 dark): "Done 3, of 3 tasks, 3 duplicates left
  out" = `/api/insights` totals = `pm stats --sprint all` summed over the
  closed sprints.

## Bugs filed

| Slug | Priority | Screenshot | Test |
| --- | --- | --- | --- |
| qa-bug-sprint-picker-list-wont-scroll | P1 | docs/qa/shots/sprint-13/picker-highlight-out-of-view-1440-light.png | `test_board_s13.py::GroupedPickers::test_list_scrolls_to_the_highlighted_row_and_by_wheel` |
| qa-bug-phone-header-overflows-with-plugin-link | P1 | docs/qa/shots/sprint-13/phone-header-overflow-390-light.png | `test_board_s13.py::PhoneHeaderFits::test_header_fits_at_390` |
| qa-bug-no-milestone-group-name-uppercase | P2 | docs/qa/shots/sprint-13/picker-typed-4-1440-light.png | `test_board_s13.py::GroupedPickers::test_no_milestone_group_name` |

- **qa-bug-sprint-picker-list-wont-scroll**: any scroll inside the list
  popover fires combobox.js's capture `scroll` listener on window ->
  `place()`, which sets `max-height: none` to measure, so `scrollTop`
  clamps to 0 (traced: 30 after `scrollIntoView`, 0 a frame later). With
  40 sprints only ~9 rows are reachable without typing. Older than the
  grouping (2597623); not P0: the grouping's done definition holds. Touch
  scrolling is the same code path but was not driven (headless).
- **qa-bug-phone-header-overflows-with-plugin-link**: with the example
  plugin enabled and no new Triage items, the phone row shows Board,
  Squads, Hello and "Needs you 1" with its word: 415 px; Activity is cut and
  the live dot off screen; the page and its dialogs are 25 px too wide.
  The seed's demo (Triage items) hides Hello and fits, which is why Sprint
  12's checks passed.
- **qa-bug-no-milestone-group-name-uppercase**: the "No milestone" group is
  named by its CSS-uppercased heading ("NO MILESTONE"); the others by
  aria-label.

## Module results (main 3040580)

Run one at a time with `scripts/qa/run_modules.py` from this worktree.

| Module | Ran | Result | Expected failures | Time |
| --- | --- | --- | --- | --- |
| `test_board_core.py` | 29 | OK | 0 | 141 s |
| `test_board_s10.py` | 37 | OK | 0 | 283 s |
| `test_board_s11.py` | 27 | OK | 0 | 470 s |
| `test_board_pages.py` | 57 | OK | 0 | 245 s |
| `test_board_pages_s10.py` | 31 | OK | 0 | 210 s |
| `test_board_pages_s11.py` | 32 | OK | 0 | 525 s |
| `test_board_pages_s12.py` (tidied) | 29 | OK | 0 | 430 s |
| `test_board_s12.py` (tidied) | 32 | OK | 0 | 1936 s |
| `test_board_s13.py` (new) | 19 | OK | 3 (the three bugs above) | 306 s |

`pm test` on the branch: PASS (compile, changelog, logo, tests, smoke).

`scripts/qa/run_modules.py` fix: its summary counted "expected
failures=N" as "failures=N" too (an unanchored regex); now anchored.

## Caveats

- Headless Chrome with emulated touch: phone taps are CDP touch events;
  the wheel is a CDP mouseWheel; touch scrolling in the list was not
  driven.
- On a page wider than the phone screen (the header bug), CDP taps can land
  off target; the picker sweep opens the sheet's and New task's fields at
  390 by focus (as Tab does) and notes it.
- `test_board_s13.py` adds a closed milestone ("QA s13 jumper") and
  triage projects to its own temp DB; tests that read demo's milestones run
  in `test_board_pages_s12.py`, a separate harness.
- Load was high (three QA workers); no Chrome timeouts or BrokenPipe were
  seen in the runs reported here.
