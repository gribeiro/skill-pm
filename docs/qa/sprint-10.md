# QA report: Sprint 10

**Sprint 10: "Linear-style workflow: triage inbox for worker findings,
manual ordering, bulk edits"**: 35 tasks delivered (`pm sprint show
"Sprint 10" --json`, `retro.done`; listed with
`python3 scripts/qa/s9_sprint_tasks.py "Sprint 10"`).

QA parent task `qa-sprint-10`, in four parts. The detailed per-part
reports are kept as written:

| Part | Task | Report | Main tested | Tests |
| --- | --- | --- | --- | --- |
| CLI and backend | `qa-s10-cli` | [sprint-10/cli.md](sprint-10/cli.md) | `87ef55d` | `tests/qa/test_cli_sprint10.py` (46 tests, new), `tests/qa/test_cli_sprint9.py` (61, updated) |
| Board core in Chrome, real drag and drop | `qa-s10-board-core` | [sprint-10/board-core.md](sprint-10/board-core.md) | `87ef55d` | `tests/qa/test_board_s10.py` (38, new), `tests/qa/test_board_core.py` (29, updated) |
| Settings, prefs, transcripts, accessibility | `qa-s10-board-pages` | [sprint-10/board-pages.md](sprint-10/board-pages.md) | `87ef55d` | `tests/qa/test_board_pages_s10.py` (31, new), `tests/qa/test_board_pages.py` (57, updated) |
| This report, gaps, re-test | `qa-s10-report` | this file | `973c47a` (current main) | targeted re-runs, see "Re-test on 973c47a" |

**Main tested: `87ef55d`** (Merge pm/flaky-tests-2). **Current main:
`973c47a`** (Merge pm/qa-fixes-s10-a, the fixes for the first Sprint 10
QA bugs). Between the two, main also merged board-leftovers-4,
repo-leftovers-4, merge-shows-flaky and transcript-mask work (Sprint 11
tasks, not part of this sprint). The report branch `pm/qa-s10-report` is
`squad/qa` with `973c47a` merged in.

**scripts/check.sh (`pm test`)**:

- `87ef55d` + qa-s10-cli files: PASS (compile, changelog, tests, smoke),
  248.6 s (QA suites running alongside).
- `87ef55d` + qa-s10-board-pages files: PASS, 349.3 s.
- `973c47a` (this branch, with this report's changes): PASS (compile,
  changelog, tests, smoke), 136.0 s.

**Full tests/qa results per module** (each part ran its modules in full
on `87ef55d`, `python3 -m unittest discover -s tests/qa -t . -p MODULE`):

| Module | Part | First run on 87ef55d | After test-side fixes |
| --- | --- | --- | --- |
| `test_cli_sprint9.py` | cli | FAILED (unexpected successes=1: `test_reverse_duplicate_message`, bug fixed) | 61 tests, OK, 512 s |
| `test_cli_sprint10.py` (new) | cli | - | 46 tests, OK (expected failures=3: inbox badge, inbox --limit, serial plan), 566 s |
| `test_board_core.py` | board-core | 29 tests, 3 failures, all test-side (Show closed now a server pref; new Inbox line; benign ResizeObserver notice) | 29 tests, OK, 181 s |
| `test_board_s10.py` (new) | board-core | - | 38 tests, OK (expected failures=4: inbox badge, 2 x phone empty band, phone swimlanes), 319 s |
| `test_board_pages.py` | board-pages | setUpModule error, 0 ran (`board_shots.STORE_KEY` gone: last project is a server pref now) | 57 tests, OK (expected failures=2: idle reload, Reload under the sheet), 386 s |
| `test_board_pages_s10.py` (new) | board-pages | - | 31 tests, OK (expected failure=1: idle reload), 300 s |

Every first-run failure was traced to an intended Sprint 10 change or a
fix (each is commented in the test), except the auto-refresh failure,
which is a real regression (bug filed, see below).

## Result

Per delivered task, combining the parts (a task tested in two parts fails
if either part fails): **32 pass, 3 fail, 0 other, out of 35** as tested
on `87ef55d`. After the re-test on `973c47a`: **34 pass, 1 fail**
(board-main-scroll-empty-space: `qa-bug-phone-board-empty-band` P0 and
`qa-bug-phone-swimlanes-empty-cells` P2, both still open).

Sprint 9 bugs: **13 of 13 fixed** (qa-fixes-s9-a's 6, qa-fixes-s9-b's 6,
qa-bug-settings-board-no-density), all re-tested on `87ef55d`;
`qa-bug-serial-tests-run-qa-suite` was still open on `87ef55d` and is
fixed on `973c47a` (repo-leftovers-4), re-tested here.

Bugs filed this sprint: 6, all labelled `qa` + `bug`; on `973c47a` 3 are
fixed and re-tested, 1 closed by PM decision (not a bug), 2 open.

## Delivered tasks

Source: C = cli.md, BC = board-core.md, BP = board-pages.md, R = checked
for this report (see "Tasks no part covered"). "As tested" is the result
on `87ef55d`; "973c47a" is the re-test of failing rows (and of rows whose
bug was fixed after the parts ran).

| # | Task | Source | As tested | 973c47a | Bug / notes |
| --- | --- | --- | --- | --- | --- |
| 1 | lead-foreground-workers | C | pass | - | Launch / resume prompts, `ended_early` stop reason, SKILL.md rule. |
| 2 | flaky-tests-2 | C | pass (caveat) | - | The six named tests 5x each under load (70 OK), not the worker's 30x. |
| 3 | board-prefs-server | C (API), BP (browser) | pass | - | Two Chrome profiles on one server; localStorage spy saw only prefs.js and theme.js; Sprint 9 keys migrated. |
| 4 | settings-gaps | C (QA route), BP (page) | pass | - | QA switch = `pm project set --qa`; Settings > Board options save prefs. |
| 5 | header-icons | BC | pass | - | 390/1024/1440, both themes. |
| 6 | qa-sprint-9 | - | QA itself (Sprint 9 QA) | - | Parent of the Sprint 9 QA parts; result in docs/qa/sprint-9.md. |
| 7 | qa-s9-cli | - | QA itself (Sprint 9 QA) | - | docs/qa/sprint-9/cli.md; its module re-run in full by C (61 OK). |
| 8 | qa-s9-board-core | - | QA itself (Sprint 9 QA) | - | docs/qa/sprint-9/board-core.md; its module re-run in full by BC (29 OK). |
| 9 | qa-s9-board-pages | - | QA itself (Sprint 9 QA) | - | docs/qa/sprint-9/board-pages.md; its module re-run in full by BP (57 OK). |
| 10 | qa-s9-report | - | QA itself (Sprint 9 QA) | - | docs/qa/sprint-9.md; its bug `qa-bug-serial-tests-run-qa-suite` re-tested here (fixed). |
| 11 | qa-bug-logo-hidden-on-phone | BC | pass (fixed) | - | Per the PM decision: no mark in the closed phone row; mark + "ServicePM" head the Filters disclosure, 390 light and dark. |
| 12 | qa-fixes-s9-a | BC | pass | - | All 6 children fixed (see "Sprint 9 bugs re-tested"). |
| 13 | sprint-combobox | BC | **fail** | pass | Its own done definition passes (BC), but it broke the idle auto-reload of board-auto-refresh: `qa-bug-auto-refresh-idle-blocked-by-sprint-combo` (P0, found by BP; the combobox input counted as typed text). Fixed in qa-fixes-s10-a, re-tested on 973c47a. Counting the regression against this task is this report's call. |
| 14 | qa-bug-settings-board-no-density | BP | pass (fixed) | - | Density, Show closed, rail, burn-up; saved through `PUT /api/prefs`. |
| 15 | board-main-scroll-empty-space | BC | **fail** | **fail** | Desktop passes; phone fails: `qa-bug-phone-board-empty-band` (P0), `qa-bug-phone-swimlanes-empty-cells` (P2). Both open; their 3 tests still expected failures on 973c47a. |
| 16 | inbox-important-only | C, BC | **fail** | pass | `qa-bug-inbox-badge-counts-waiting-only` (P0): closed by the PM as intended (badge = what waits on you; see the bug's comment #24), tests changed to the design. `qa-bug-inbox-limit-not-validated` (P2): fixed in qa-fixes-s10-a (5361db8), re-tested. Sections, roll-ups, paging, summary pass in both parts. |
| 17 | qa-fixes-s9-b | C, BC, BP | pass | - | All 6 children fixed (see "Sprint 9 bugs re-tested"). |
| 18 | task-manual-order | BC | pass | - | **Real drag and drop** (see "Drag and drop"), keyboard, phone Move menu. Touch drag not verified. |
| 19 | squad-no-budget | C | pass | - | |
| 20 | transcripts-plain-logs | BP | pass | - | Finished, live and mixed logs; ANSI, `\r`, key masked. |
| 21 | merge-lock-per-target | C | pass | - | |
| 22 | feed-noise-2 | C (API, board JS in Node), BC (rail) | pass | - | |
| 23 | board-leftovers-3 | BC, R | pass | - | BC checked 7 items, 1 n/a (transaction, unit tests); the 3 items BC left (triage link / duplicate picker, dependency-link thread, archived tasks behind the Done cap and the note separator) checked here, see below. |
| 24 | cli-leftovers-3 | C | pass | - | All 7 items. |
| 25 | qa-bug-ask-result-sprint-sprint | BC | pass (fixed) | - | 1440 light. |
| 26 | qa-bug-burnup-strip-count-mismatch | BC | pass (fixed) | - | Strip 3/17 = burn-up 3 of 17. |
| 27 | qa-bug-label-chip-no-ellipsis | BC | pass (fixed) | - | Ellipsis at 1024/1440. |
| 28 | qa-bug-touch-logo-link-24px | BC | pass (fixed) | - | 44 px at 1024 and 1280 touch, both themes. |
| 29 | qa-bug-phone-move-button-40px | BC | pass (fixed) | - | 390 light. |
| 30 | board-server-prints-full-tracebacks-when-a-brows | C | pass (fixed) | - | RST drops on six routes; control server does print. |
| 31 | activity-shows-two-rows-for-every-board-quick-ed | BC | pass (fixed) | - | One row per quick edit and per drag. |
| 32 | qa-bug-relate-reverse-duplicate-message | C | pass (fixed) | - | Cycle message; test_cli_sprint9 marker removed. |
| 33 | marking-a-parent-with-open-sub-tasks-a-duplicate | C | pass (fixed) | - | Refused without `--force`; with it open children go top level. |
| 34 | qa-bug-squad-strip-sprint-name-390 | BP | pass (fixed) | - | `/squad/web` 390 light and dark. |
| 35 | detail-sheet-logs-a-404-console-error-for-every | BP | pass (fixed) | - | 1440 and 390; also a task with a run but no transcript. |

Tally as tested: 32 pass (27 product tasks, 5 QA tasks as "QA itself"),
3 fail, 0 other. On 973c47a: 34 pass, 1 fail. Every fail row names a
bug that exists and is labelled `qa` + `bug`.

### Tasks no part covered (checked for this report, on 973c47a)

- **QA tasks** (qa-sprint-9, qa-s9-cli, qa-s9-board-core,
  qa-s9-board-pages, qa-s9-report): their deliverables are the Sprint 9
  reports and modules; each module was re-run in full on 87ef55d by a part
  (all OK after the test-side updates), so they count as QA itself.
- **board-leftovers-3, the three items BC left**: the worker's own Chrome
  checks in `tests/test_board_leftovers_3.py` (gated by
  `PM_BROWSER_TESTS=1`, so not in the default check.sh) run here on
  973c47a: `TestBoardChecksInChrome` (triage "found during" link and
  duplicate picker reach a task in a hidden closed sprint; a chained task
  opened from a dependency link shows "Loading", never the previous
  thread; comment chip toggle; U opens the parent) and
  `TestArchivedInChrome` (Show archived shows all 12, the Done-lane note
  never ends a line with its separator at 1024/1280/1440/1920): 6 tests,
  OK. The batch-update-in-one-transaction item is covered by
  `TestBoardEditIsOneTransaction` in the same file (default check.sh).
  The `pm status --all` archived-count part is C's cli-leftovers-3 item 3.
- **qa-bug-serial-tests-run-qa-suite** (not a Sprint 10 delivery; moved
  to Sprint 11 and closed by repo-leftovers-4, 13789ef):
  `SerialRunQaSuite` in test_cli_sprint10.py on 973c47a: the `--serial`
  plan has no `qa.*` tests and still the normal ones: 2 tests OK
  (expectedFailure removed). `scripts/run_tests.py --qa` / `CHECK_QA=1`
  now add the QA modules on purpose.

### Re-test on 973c47a

Main merged qa-fixes-s10-a (and Sprint 11 work) after the parts ran. On
this branch, targeted runs only (the full browser modules were not re-run;
they had just run on 87ef55d):

- `test_board_pages.py -k TestBoardAutoRefresh`:
  `test_idle_reload_keeps_url` and `test_reload_button_works_with_sheet_open`
  were expectedFailure, now **unexpected successes**: both bugs fixed
  (1440 light). Markers removed (comments name the bug and 973c47a); with
  `test_static_change_banner_reload_and_button` and
  `test_board_pages_s10.py::TestAutoRefreshIdle::test_idle_board_is_safe_to_reload`
  (marker removed too): 4 tests, OK.
- `test_cli_sprint10.py -k InboxImportantOnly -k SerialRunQaSuite`: 10
  tests, OK. `test_limit_must_be_positive` (marker removed: fixed) and
  `test_serial_plan_leaves_the_qa_suites_out` (marker removed: fixed);
  `test_badge_is_the_unread_count_of_the_three_sections` replaced by
  `test_badge_counts_what_waits_on_you` (badge = Waiting items = 3, unread
  = 8 stays separate), as the PM asked in the bug's comment #24.
- `test_board_s10.py -k InboxImportant -k ScrollEmptySpace`: 8 tests, OK
  (expected failures=3, the phone bugs, still open).
  `test_badge_equals_unread_in_three_sections` (expectedFailure for the
  badge bug) removed; `test_badge_counts_what_waits_on_you` checks the
  design. The swimlanes marker comment now names the real slug
  (`qa-bug-phone-swimlanes-empty-cells`).
- `tests/test_board_leftovers_3.py` Chrome classes: 6 tests, OK (above).
- `pm test` on this branch: PASS, 136.0 s.

## Drag and drop

How it was driven (board-core, `Board.drag` in `scripts/qa/board_qa.py`):
the mouse is pressed on the card's grip and moved in 8 steps with the
button held (`Input.dispatchMouseEvent`); Chrome starts the HTML5 drag
itself and the board's `dragstart` fills the drag data
(`application/x-pm-task`, `text/plain`). With `Input.setInterceptDrags`
Chrome hands the drag back as `Input.dragIntercepted` (headless has no OS
drag loop), and the rest of the gesture is replayed with
`Input.dispatchDragEvent` (dragEnter, dragOver on every step, a short
hold, then `drop`, or Escape + `dragCancel`) carrying Chrome's own drag
data. The page sees the full sequence: dragstart, dragenter/dragover,
drop, dragend. Every move is checked in the DOM, in the temp DB
(`tasks.rank` / `status`) and after a reload.

What it showed (all pass, 1024 and 1440, light and dark):

- Manual order on: the last Backlog card dragged up between cards 1 and 2
  (insertion line shown there while held), the first card dragged below
  card 3, a drop on the top half of the first card (top) and in the empty
  part of the lane (bottom);
- to another lane: status in_progress at that place, toast "Moved ... to
  position 2 of 5 in In progress", Undo restores status and place;
- Escape mid-drag (own lane and another): nothing moves, no `task_rank`
  event, no leftover drag styles or line;
- Manual order off: a drag inside the lane changes nothing and says
  "Switch to Manual order to arrange cards"; a drop on another lane still
  moves the card;
- multi-card drag (board-leftovers-3): two cards selected with X, one
  dragged by its grip with a real pointer: both move together, in order;
- one Activity row per drag (activity-shows-two-rows fix).

Keyboard (Alt+Up/Down, Alt+Shift+Up/Down, announcements, Ctrl+Z) and the
phone Move menu (Move to top / bottom, 44 px rows and grip) pass. Touch
long-press drag could not be driven (see caveats).

## Sprint 9 bugs re-tested

Every bug from docs/qa/sprint-9.md fixed since then:

| Bug | Fix batch | Result | Verified by | Width / theme |
| --- | --- | --- | --- | --- |
| `qa-bug-logo-hidden-on-phone` | qa-fixes-s9-a | fixed (per the PM decision) | BC `test_logo_on_phone` | 390 light and dark |
| `qa-bug-ask-result-sprint-sprint` | qa-fixes-s9-a | fixed | BC `test_ask_result_says_sprint_once` | 1440 light |
| `qa-bug-burnup-strip-count-mismatch` | qa-fixes-s9-a | fixed | BC `test_burnup_counts_match_sprint_strip` | 1440 light |
| `qa-bug-label-chip-no-ellipsis` | qa-fixes-s9-a | fixed | BC `test_long_label_chip_shows_ellipsis` + sweep shots | 1440 light; shots 1024/1440 |
| `qa-bug-touch-logo-link-24px` | qa-fixes-s9-a | fixed | BC `test_touch_header_logo_link_44px`, `test_header_one_row_no_overflow` | 1024 and 1280 touch, light and dark |
| `qa-bug-phone-move-button-40px` | qa-fixes-s9-a | fixed | BC `test_cards_phone_targets_44px` | 390 light |
| `board-server-prints-full-tracebacks-when-a-brows` | qa-fixes-s9-b | fixed | C `BoardServerDroppedConnections` | n/a (server log) |
| `activity-shows-two-rows-for-every-board-quick-ed` | qa-fixes-s9-b | fixed | BC `FeedOneRow` | 1440 light (rail) |
| `qa-bug-relate-reverse-duplicate-message` | qa-fixes-s9-b | fixed | C `S9RelationBugs`, test_cli_sprint9 `test_reverse_duplicate_message` | n/a (CLI) |
| `marking-a-parent-with-open-sub-tasks-a-duplicate` | qa-fixes-s9-b | fixed | C `S9RelationBugs.test_parent_with_open_subtasks_needs_force` | n/a (CLI) |
| `qa-bug-squad-strip-sprint-name-390` | qa-fixes-s9-b | fixed | BP `test_squad_strip_sprint_name_readable_390` | 390 light and dark |
| `detail-sheet-logs-a-404-console-error-for-every` | qa-fixes-s9-b | fixed | BP network/console check | 1440 and 390 |
| `qa-bug-settings-board-no-density` | settings-gaps + board-prefs-server | fixed | BP `test_board_section_has_density` + network log | 390/1024/1440, light and dark (matrix) |
| `qa-bug-serial-tests-run-qa-suite` | repo-leftovers-4 (Sprint 11) | still open on 87ef55d (C); **fixed on 973c47a** | `SerialRunQaSuite`, this report | n/a (test runner) |

13 of 13 fixed on 87ef55d; the serial-plan bug fixed on 973c47a.

Also found by the full Sprint 9 pages run: the Sprint 9 check "the Reload
button reloads" had passed only because the click closed the sheet and the
idle reload then ran; the button itself was inert under the modal sheet
(`qa-bug-reload-button-inert-under-sheet`, a Sprint 9 board-auto-refresh
bug, not a Sprint 10 delivery; fixed on 973c47a).

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Notes |
| --- | --- | --- |
| 1. Delivered tasks | fail (3 of 35 as tested; 1 on 973c47a) | All 35 have a row above; every fail names a bug. |
| 2. Tests | pass | `pm test` PASS on 87ef55d (two parts) and on this branch (973c47a). |
| 3. Use the product | fail (bugs filed) | Browser: BC Sprint 10 surfaces x width x theme all pass except the phone bottom-of-board rows (`qa-bug-phone-board-empty-band`, `qa-bug-phone-swimlanes-empty-cells`) and the Inbox badge (closed as intended); BC sweep 84 rows, 72 pass, 12 fail (all named bugs); BP 9 pages x 6 = 54 rows, all pass. CLI: every Sprint 10 backend task, error paths both ways. Accessibility: pass (Tab order, Space/Enter, Escape, AX tree on the new pages, contrast 572 pairs, 0 under the threshold). |
| 4. Regression | fail (bugs filed) | Every Sprint 9 module re-run in full on 87ef55d: all OK after test-side updates, except a real regression in board-auto-refresh (two P0 bugs, both fixed on 973c47a). Sprint 10 adds 115 tests in 3 modules (114 after this report dropped the superseded badge test). |
| 5. Bugs | pass | 6 tasks, supervisor-level, labels `qa` + `bug`, steps / expected / actual / screenshot or test; see below. |
| 6. Report | pass | This file plus the three part reports; screenshots under `docs/qa/shots/sprint-10/` (`core/`, `pages/`). |
| 7. This repo: board and CLI | pass | Real DB and the board on 8765 never used; temp `PM_DB` everywhere. Section 7 now names the Sprint 10 modules, real drag and drop with `Input.setInterceptDrags` + `dispatchDragEvent` (`Board.drag`), and running every `tests/qa` module in full on the current main. |

## Bugs filed

All labelled `qa` and `bug`, supervisor-level (checked with
`python3 scripts/qa/s9_bugs.py`, which reads `pm task list --label qa|bug
--json --all`).

| Slug | Priority | Filed by | Delivered task | Status (973c47a) |
| --- | --- | --- | --- | --- |
| `qa-bug-inbox-badge-counts-waiting-only` | P0 | qa-s10-cli (confirmed in Chrome by BC) | inbox-important-only | done: **closed by PM decision, no code change** (comment #24: the badge counts only what waits on you, zero is normal; unread stays in the subtitle and JSON). QA tests changed to the design. The user can overrule. |
| `qa-bug-inbox-limit-not-validated` | P2 | qa-s10-cli | inbox-important-only | done (qa-fixes-s10-a, 5361db8), re-tested: pass |
| `qa-bug-phone-board-empty-band` | P0 | qa-s10-board-core | board-main-scroll-empty-space | **backlog (open)**; tests still expected failures on 973c47a |
| `qa-bug-phone-swimlanes-empty-cells` | P2 | qa-s10-board-core | board-main-scroll-empty-space (board-display-options / design-phone) | **backlog (open)** |
| `qa-bug-auto-refresh-idle-blocked-by-sprint-combo` | P0 | qa-s10-board-pages | sprint-combobox (regression of Sprint 9 board-auto-refresh) | done (qa-fixes-s10-a), re-tested: pass |
| `qa-bug-reload-button-inert-under-sheet` | P0 | qa-s10-board-pages | board-auto-refresh (Sprint 9) | done (qa-fixes-s10-a), re-tested: pass |

No other `qa` + `bug` task comes from qa-s10-*. Other tasks with both
labels are the Sprint 9 bugs above and the fix batches qa-fixes-s9-a and
qa-fixes-s9-b (qa-fixes-s10-a is labelled `qa` only). This report filed
no new bug.

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 37 | qa-s10-board-core | Board page logs "ResizeObserver loop completed with undelivered notifications" after picking a saved view | accepted, task `resizeobserver-loop-warning` |

`pm triage list --json` has no new items; the list above is from
`--status all`. Earlier QA items (#24, #25, #27, #31, from Sprint 9) were
delivered this sprint as rows 30, 31, 33 and 35.

## Not covered / caveats

From the part reports and this one:

- **Touch drag on a real phone**: headless Chrome turns a touch long-press
  + move into a scroll (`pointercancel`), so no HTML5 drag starts; the
  phone's Move > Move to top/bottom was checked instead. Whether the grip
  starts a drag on a real phone is unverified.
- **Drag auto-scroll**: dragging past the window edge (lane or page
  auto-scroll) was not driven; the drag tests use a tall window.
- **Swimlane manual-order drag**: drops inside a swimlane row's lane cell
  were not dragged.
- **flaky-tests-2**: the six tests ran 5x each under load, not 30x as the
  worker did.
- **board-leftovers-3**: the dependency-link thread item is a timing
  window; covered only by the worker's Chrome test (which holds back the
  fetch), run here.
- **Observations (by design)**: a task blocked with owner `pm` is not in
  "Waiting on you" (it's an escalation for the PM); `pm project set --qa`
  logs a `project` save event the QA route doesn't.
- **Main moved**: the parts tested 87ef55d; on 973c47a only the bug tests
  and their neighbours were re-run (above), not the full browser modules
  or the screenshot sweeps. Sprint 11 merges in between (board-leftovers-4,
  repo-leftovers-4, merge-shows-flaky, requests waiting on the PM) were
  not QA'd.
- **sprint-combobox fail** is this report's attribution of the
  auto-refresh regression (BC passed the task's own done definition).
- **Headless Chrome notes** (from BP): CDP events are read only while a
  call waits; `key("Enter")` doesn't click a focused button (use
  `press_enter()`); browser modules run alongside heavy suites can time
  out rendering.

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s10-report`
(973c47a + this report's test changes): **PASS** (compile, changelog,
tests, smoke), 136.0 s.
