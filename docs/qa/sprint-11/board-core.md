# QA Sprint 11: board core in a browser, phone fixes, full core suites

QA task: `qa-s11-board-core`. Branch `pm/qa-s11-board-core`.

**Main tested: `41ed064`** (Merge pm/mask-agent-text-on-board). Tested on
2026-11-27. Main moved on to `0ee5041` during the pass (Sprint 12 work:
peek-follow-ups, header-tablet-widths, board-insights, sprint-milestones);
those are outside this pass and were not re-run here. Two of them touch
what this pass covers (the peek, the header from 641 to 1023 px), so the
next board-core pass should re-run `test_board_s11.py` on the newer main.

## How it was tested

- Harness: `scripts/qa/board_qa.py` (Sprints 9 and 10), extended:
  - `Board.key_down` / `key_up` / `hold(key, seconds, during)`: a key held
    down (with key repeats, as a keyboard sends them) while the test looks
    at the page, for the card peek (Space held). `key()` is now `key_down`
    plus `key_up`; same events as before.
  - `seed_s11`: Sprint 9's seed plus long names: a project
    `customer-self-service-portal-and-billing-migration` with a closed and
    an active sprint named "Sprint 11: the long closed sprint with a very
    long name" / "Sprint 12: payments hardening and the new onboarding
    flow", a squad `storefront-and-checkout-experience`, and the same long
    sprint and squad in `shop`.
  - `add_counts(conn, waiting, triage, requests)`: real data for the
    header's counts (tasks in review owned by you, new triage items,
    requests whose assistant run failed).
  - `sweep --s11`: `seed_s11` and four more surfaces (card peek, Squads
    page header, All projects, long names); the sweep no longer ignores the
    ResizeObserver notice.
- `PM_DB`/`PM_HOME` in a temp dir, `BoardServer` on a free port, the fake
  assistant; the real DB and the board on 8765 were never opened, no model
  was called.
- Widths 390x844 (phone, touch, 2x), 1024x768, 1440x900; also 1280, 1366
  and 1600 where an item names them; touch emulation at 1024/1440/1600 for
  the touch header. Light and dark (`prefers-color-scheme`), reduced
  motion. The peek is keyboard only (focus + Space; no mouse event).
- Tests: `tests/qa/test_board_s11.py` (new), `tests/qa/test_board_core.py`
  and `tests/qa/test_board_s10.py` (updated, see below).
- Screenshots: the tests' own (`$TMPDIR/pm-qa-s11-core-shots`, 73) and
  `python3 scripts/qa/board_qa.py sweep --s11 --out DIR` (108); the ones
  named here were looked at with an image viewer, the rest skimmed.
  Committed: the bug shots and one representative set under
  `docs/qa/shots/sprint-11/core/` (`python3 scripts/qa/s11_core_copy_shots.py`).
- Probes kept: `scripts/qa/s11_core_probe.py OUTDIR WHAT...` (peek,
  closed, header, allproj, combo, settings, triage, squadsbtn, phone).

## Full modules on main, once, before any change

On `41ed064`, the test files as they were on main:

| Module | Result | Time |
|---|---|---|
| `test_board_core.py` | **29 tests, OK** | 166 s |
| `test_board_s10.py` | **37 tests, FAILED: 2 unexpected successes, 1 expected failure** | 280 s |

No BrokenPipe / ConnectionReset traceback (or any traceback) in either
run's output.

`test_board_s10.py` on main, in detail:

| Test | Result on main | Why | Change |
|---|---|---|---|
| `ScrollEmptySpace.test_phone_default_lane_ends_under_last_card` | unexpected success | `qa-bug-phone-board-empty-band` fixed in b218fdb (qa-fixes-s10-b, 384e0a8) | marker removed, comment names bug + fix |
| `ScrollEmptySpace.test_phone_swimlanes_no_empty_cells` | unexpected success | `qa-bug-phone-swimlanes-empty-cells` fixed in d365980 (same merge) | marker removed, comment names bug + fix |
| `ScrollEmptySpace.test_phone_short_lane_ends_under_last_card` | expected failure (it fails) | with the fix the short lane fits the window and the page doesn't scroll, so "the window's bottom is just under the last card" can't hold (PM note on the bug) | the `if sh > ch` guard its sibling has, plus "the page is no taller than the window or its content"; marker removed |

## Test changes (each commented in the file)

- **PM notes:**
  - `test_phone_short_lane_ends_under_last_card` (test_board_s10.py): the
    band is measured only when the page scrolls (`if m["sh"] > m["ch"]`),
    as in `check_bottom`; it always asserts the page is no taller than
    `max(window, content + padding)`. Not an expectedFailure any more.
  - Inbox badge (PM decision, comment #24 on
    `qa-bug-inbox-badge-counts-waiting-only`: the badge counts only what
    waits on you). Every board Inbox badge test now asserts exactly
    that: `test_board_core.py::BoardCore::test_inbox` (badge == API
    `waiting` == the Waiting section's items == the "N waiting on you"
    line == the tab title's count; not the unread count; unchanged after
    "mark all read"); `test_board_s10.py::InboxImportant::test_badge_counts_what_waits_on_you`
    (on `/` and `/inbox`, with a seed where unread > waiting so the two
    can't agree by chance; badge, `aria-label` and tab title) and
    `::test_widths_and_themes` (badge == waiting at 390/1024/1440 x both
    themes). Before, `test_inbox` only checked the digits were somewhere in
    the button, and only when something waited.
  - `test_logo_on_phone` (test_board_core.py): read against the PM
    decision. It already checked, in light and dark at 390: no mark in the
    closed phone header; with Filters open, the mark and the name
    "ServicePM" painted and the H1 row above every control the disclosure
    brings; 44 px link; the mark's fill differs from the page. Added: the
    mark and the name are on the same row (centres within 6 px, mark
    first), so "mark + name are the first row" is checked, not only "the
    H1 is first".
- **resizeobserver-loop-warning:** fixed (1943a81), and no notice was seen
  in any run of this pass (three modules, the 108-row sweep, and a
  dedicated test picking saved views 5 times at 1024/1280/1440 x both
  themes). The test-side ignore is removed from `test_board_core.py`
  (`no_page_errors`), `test_board_s10.py` (`no_page_errors`) and
  `board_qa.Board.layout` (the sweep): every window error fails again.

## After the changes, on the same main (`41ed064`)

| Module | Result | Time |
|---|---|---|
| `test_board_core.py` | **29 tests, OK** | 158 s |
| `test_board_s10.py` | **37 tests, OK** (no expected failures left) | 274 s |
| `test_board_s11.py` (new) | **27 tests, OK, 2 expected failures** (the two P2 bugs below) | 502 s |
| `pm test` (`scripts/check.sh`: compile, changelog, logo, tests, smoke) | **PASS** | 115 s |

`test_board_s11.py` skips cleanly without Chrome (module-level
`SkipTest`) and uses temp DBs only.

| Class | Tests | Covers |
|---|---|---|
| `Peek` | 5 | board-peek, keyboard only |
| `ClosedLeftovers` | 5 (1 expectedFailure) | board-closed-leftovers; `qa-bug-squads-direct-load-no-inbox` |
| `Leftovers3Items` | 3 | leftovers-from-board-leftovers-3 items 1-3 |
| `NoBrokenPipe` | 1 | leftovers-from-board-leftovers-3 item 4 |
| `TouchHeaderCounts` | 1 (64 sub-tests) | leftovers-from-the-first-qa-fix-batch item 1 |
| `TagEllipsis` | 1 | leftovers-from-the-first-qa-fix-batch item 3 |
| `Leftovers4` | 9 (1 expectedFailure) | board-leftovers-4's other board-visible items; `qa-bug-header-inbox-word-1280` |
| `PhoneRetest` | 1 (22 sub-tests) | qa-fixes-s10-b's two phone bugs, every tab and layout |
| `ResizeObserverNotice` | 1 | resizeobserver-loop-warning |

## Bugs filed

| Bug | Priority | Task | What |
|---|---|---|---|
| `qa-bug-header-inbox-word-1280` | P2 | board-leftovers-4 (settings-dialogs-still-put-the-primary-button-fi: "Triage shows no word at 1440 px while Inbox does") | Fixed at 1440 (all three words) and on touch screens, but with a mouse at 1280-1439 px Inbox keeps its word while Triage and Requests are icons: the same inconsistency one step lower (310-inbox.css hides the Inbox word only below 1280). `header-words-1280-mouse.png` vs `header-words-1440-mouse.png`. |
| `qa-bug-squads-direct-load-no-inbox` | P2 | board-closed-leftovers (the /squads header); pre-existing (Sprint 9's `docs/qa/shots/sprint-9/pages/squads-1440-light.png` shows it) | Opened by its URL (reload, bookmark), /squads has no Inbox, Triage or Requests in the header (nor in the phone's Filters); reached from the Board tab it has them. `squads-direct-1440-light.png` vs `squads-via-tab-1440-light.png`. |

Triage: #47 (the Requests button's count stops at 50: `GET /api/requests`
returns at most 50; seen with 112 failed requests while the Inbox counted
all of them).

## Per task

| Task | Result | What was checked | Bug |
|---|---|---|---|
| board-peek | PASS | Keyboard only. 1024 and 1440, light and dark: focus a card (Shipping rates, which has a dependency and a run), hold Space: after the hold the peek shows title, slug, status, owner, sprint, detail, "Depends on tax-rules-eu Blocked", "Latest run Run 1 finished · opus"; it is beside the card (never over it), inside the window, `aria-hidden`, text contrast passes, focus stays on the card. Letting go closes it and the card's sheet does not open. Esc while held closes the peek only (a bulk selection stays). ArrowDown while held moves the peek and focus to the next card. A quick Space tap still opens the sheet. 390 light/dark and 1024 with touch: no peek (not offered on phones/touch), Space keeps opening the card. No page errors. (`peek-1440-light.png`, `peek-1024-dark.png`, `peek-none-390-dark.png`) | - |
| board-closed-leftovers | PASS (one older bug found next to it) | (1) /squads at 390 (Filters open)/1024/1440 x both themes: no Sprint picker, no Show closed (both shown on the board), one header row, no overflow. (2) All projects (1440 light, 1024 dark): closed sprints' tasks of every project hidden (shop's Sprint 1/2, the long project's closed sprint), "Show closed" on its own (no Sprint picker), checking it brings them back (Done count changes), unchecking hides them again. (3) A closed sprint picked by a saved view stays picked and listed with Show closed off, its cards show, the "N hidden" note hides; picking Sprint 3 drops it from the picker. (4) Long project/sprint/squad names at 1024 and 1440 (mouse and touch) x both themes: one header row, no overflow, nothing past the right edge, no overlaps, contrast passes; the pickers narrow and clip ("customer-self…", "Sprint 12: …"). 390: the Filters disclosure stays inside 390 px with the long names (`long-names-390-dark.png`). The phone Filters count leaving out Show closed is documented as intended (changes file). | `qa-bug-squads-direct-load-no-inbox` (P2, pre-existing) |
| leftovers-from-board-leftovers-3 | PASS | Item by item below. | - |
| leftovers-from-the-first-qa-fix-batch | PASS (items 1 and 3; 4 also) | Item by item below. Item 2 (`pm sprint add` wording) is CLI: qa-s11-cli. | - |
| board-leftovers-4 | PASS except one item | Every board-visible item of every sub-task: below. | `qa-bug-header-inbox-word-1280` (P2) |
| resizeobserver-loop-warning | PASS | Saved views picked 5 times (Payments, Running now, Payments, Needs me, Recently done) then `/?view=Payments&label=payments` opened, at 1024, 1280 (Activity rail) and 1440 x light/dark: no "ResizeObserver loop" error event. None in any other run either; the ignores are removed. | - |

### leftovers-from-board-leftovers-3, item by item

| Item | Result | How |
|---|---|---|
| (1) Selection survives a sprint change (and an open bulk confirm) | PASS | 1440: the Sprint combobox by keyboard (Home = All sprints, Enter); right after, two cards selected with X; then a change in the DB that the next poll brings in (a full render): still 2 selected, "2 selected" in the bar. Then 13 selected, S then 4: the bulk confirm opens; another full render: the confirm stays open, the selection too. |
| (2) Phone undo toast vs the Ask the PM button | PASS | 390 light/dark: a quick edit (P then 1) on a Backlog card, no selection bar: the toast ends at least 8 px above the Ask the PM button, no overlap, both its buttons (Undo, close) are topmost at their centres (`phone-toast-390-dark.png`). |
| (3) Phone bulk confirm order and wrap | PASS | 390 light/dark: 13 cards selected, S then 4: the question on its own line, then Cancel, then "Move 12 tasks" on one row at the right, neither wrapped (44 px tall), inside 390 px, contrast passes (`phone-bulk-confirm-390-light.png`). |
| (4) No BrokenPipe tracebacks from Chrome-driven runs | PASS | A Board under `redirect_stderr`: pages left while 6 fetches each were in flight, Chrome closed with requests open: no "Traceback", BrokenPipe, ConnectionReset, Errno 32/54 on stderr. And none in the output of any full module run of this pass. |

### leftovers-from-the-first-qa-fix-batch, items 1, 3 (and 4)

| Item | Result | How |
|---|---|---|
| (1) Touch header one row at 1024 and 1440 with two- and three-digit counts | PASS | Real data, not DOM edits: 18 waiting on you (Needs you 18, Inbox 30 with the failed requests), 14 triage items, 12 failed requests; then 118 / 230 / 114 / 50. Each at 1024 and 1440, touch and mouse, light and dark, on `/` and `/inbox`: one row, no page overflow, nothing past the bar's right edge, no overlapping items, no clipped header text, every touch control 44 px. (`header-counts3-1024-light-touch.png`, `header-counts3-1440-dark-touch.png`) |
| (3) `.tag`, `.proj`, `.squad-tag`, `.sprint-tag` ellipsis | PASS | All projects + the long names at 1024 and 1440 x both themes: every tag that is cut (the long project's `.proj`, the long squad's `.squad-tag`) has `text-overflow: ellipsis` on an inline-block box and stays inside its card (`tags-ellipsis-1024-light.png`). |
| (4) Burn-up counts a reopened duplicate like the strip | PASS | The seeded duplicate reopened (backlog): strip "N/M done" = burn-up "N of M done". |

### board-leftovers-4's other sub-tasks, item by item

| Sub-task | Item | Result | How |
|---|---|---|---|
| settings-dialogs-still-put-the-primary-button-fi | Model form: primary last | PASS | /settings/models, Add a model: Close, Add model (no Test until saved); Edit on a model: Test, Close, Save changes (`model-form-edit-1440-light.png`). |
| | API key row: Cancel then Save key | PASS | DOM order next to the key field: Cancel, Save key. |
| | Ask box: Tab from Send leaves the dialog? | PASS | 12 Tabs from the text: Send reached, focus never on the page behind; the one stop outside is the document (headless Chrome's browser-UI stop, as for every modal dialog) and the next Tab is back in the dialog. |
| | Triage word at 1440 | PASS at 1440 / FAIL at 1280-1439 | 1440 mouse and 1600 touch: Triage, Inbox, Requests all show words; 1440 touch and 1024: all icons. 1280 and 1366 with a mouse: Inbox has its word, Triage and Requests don't. `qa-bug-header-inbox-word-1280`. |
| plugin-test-depends-on-test-order-touch-header-w | (1) plugin test order | n/a | Not board-visible; `pm test` (full suite) passes. |
| | (2) touch header 177 px at 1440 | PASS | Touch at 1440, light/dark, with real two- and three-digit counts: one row (64 px). |
| more-activity-feed-noise-and-the-inbox-wording-d | triage accept: one feed row | PASS | Activity rail at 1440: a triage accept (temp DB, `triage.accept`) adds 1 row. |
| | triage duplicate: one row | PASS | 1 row. |
| | no "push" row after a merge | PASS | merge + push + gc events: 1 row (the merge), no "push" in it. |
| | gc: no row | PASS | (same) |
| | sheet without run_transcript | PASS | a run_transcript event on a task: its sheet's event list has no "transcript" line. |
| | Inbox request wording = the feed's | PASS | a request and a PM message: "The PM replied to request N" in the Activity rail and in the Inbox. |
| | grouping consecutive rows | n/a | left by the worker (feed.js size); not a change. |
| inbox-follow-ups | (1) parent qa+bug grouping bugs | PASS | a parent labelled qa+bug with a qa+bug sub-task: only the sub-task is in Failures and QA bugs. |
| | (2) "Open the Activity feed" link unfiltered | not checked | not in the worker's change list; no feed filtering exists. |
| | (3) sprint started/closed in roll-ups | n/a | a question for the user, not a change. |
| leftovers-from-board-leftovers-3, leftovers-from-the-first-qa-fix-batch | | | tables above |

## qa-fixes-s10-b bugs re-tested

| Bug | Result | Test | Width/theme |
|---|---|---|---|
| `qa-bug-phone-board-empty-band` | PASS (fixed) | `test_board_s10.py::ScrollEmptySpace::test_phone_default_lane_ends_under_last_card`, `::test_phone_short_lane_ends_under_last_card`; `test_board_s11.py::PhoneRetest::test_every_tab_and_layout` | 390 light and dark: lanes on every tab (Backlog, Doing, Review, Blocked, Done) and the list: the page ends under the shown lane's last card plus the padding, or doesn't scroll at all (`phone-lanes-review-390-light.png`, `phone-list-all-390-light.png`) |
| `qa-bug-phone-swimlanes-empty-cells` | PASS (fixed) | `test_board_s10.py::ScrollEmptySpace::test_phone_swimlanes_no_empty_cells`; `PhoneRetest` | 390 light and dark, grouped by priority, every tab: empty row cells are 48 px, the page ends under the last row's cell (`phone-swimlanes-backlog-390-dark.png`) |

## Surface x width x theme

PASS means: the check in the test passed, no page overflow, overlays
inside the window, header one row at >= 1024, no overlapping header
items, no clipped header text, no page errors (ResizeObserver included),
text contrast passes, and the screenshot looked right.

### Sprint 11 surfaces (tests)

| Surface | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark | Bug / shot |
|---|---|---|---|---|---|---|---|
| Card peek (Space held) | n/a: not offered (PASS) | n/a: not offered (PASS) | PASS | PASS | PASS | PASS | `peek-1440-light.png` |
| /squads header (no Sprint picker / Show closed) | PASS | PASS | PASS | PASS | PASS | PASS | Inbox/Triage/Requests missing on a direct load: `qa-bug-squads-direct-load-no-inbox` |
| All projects, closed sprints hidden / shown | - | - | - | PASS | PASS | - | `all-projects-closed-shown-1440-light.png` |
| Header with long project/sprint/squad names (mouse) | PASS (Filters) | PASS (Filters) | PASS | PASS | PASS | PASS | `long-names-1440-dark.png` |
| Header with long names (touch) | (touch) | (touch) | PASS | PASS | PASS | PASS | `long-names-1024-light-touch.png` |
| Touch header, 2- and 3-digit counts | n/a | n/a | PASS | PASS | PASS | PASS | `header-counts3-*` |
| Header words (Triage/Inbox/Requests) | n/a | n/a | PASS | - | PASS | - | 1280/1366 mouse FAIL: `qa-bug-header-inbox-word-1280` |
| Tag ellipsis on cards | - | - | PASS | PASS | PASS | PASS | `tags-ellipsis-1024-light.png` |
| Undo toast vs Ask the PM button | PASS | PASS | n/a | n/a | n/a | n/a | `phone-toast-390-dark.png` |
| Bulk confirm row | PASS | PASS | n/a | n/a | n/a | n/a | `phone-bulk-confirm-390-light.png` |
| Phone lanes, every tab (empty band) | PASS | PASS | n/a | n/a | n/a | n/a | `phone-lanes-review-390-light.png` |
| Phone swimlanes, every tab (empty cells) | PASS | PASS | n/a | n/a | n/a | n/a | `phone-swimlanes-backlog-390-dark.png` |
| Phone list layout | PASS | PASS | n/a | n/a | n/a | n/a | `phone-list-all-390-light.png` |
| Saved view picks (ResizeObserver) | - | - | PASS | PASS | PASS | PASS | (also 1280 light/dark) |

("-": not checked at that width/theme by the tests; the sweep below covers
every surface at every width and theme.)

### Board core sweep (`board_qa.py sweep --s11`, 18 surfaces)

The automatic checks passed on all 108 rows (no issues at all; no
ResizeObserver notice, with the ignore removed). FAIL marks where a filed
bug shows (found by the tests, not by the sweep's checks).

| Surface | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board (lanes, cards, sprint strip, burn-up) | PASS | PASS | PASS | PASS | PASS | PASS |
| Board showing a closed sprint (Show closed on) | PASS | PASS | PASS | PASS | PASS | PASS |
| Detail sheet of a parent task (relations) | PASS | PASS | PASS | PASS | PASS | PASS |
| Command menu | PASS | PASS | PASS | PASS | PASS | PASS |
| Card menu (Shift+F10) | PASS | PASS | PASS | PASS | PASS | PASS |
| Undo toast after a quick edit | PASS | PASS | PASS | PASS | PASS | PASS |
| Ask the PM box | PASS | PASS | PASS | PASS | PASS | PASS |
| New task dialog | PASS | PASS | PASS | PASS | PASS | PASS |
| Display options popover | PASS | PASS | PASS | PASS | PASS | PASS |
| Board grouped by priority (swimlanes) | PASS | PASS | PASS | PASS | PASS | PASS |
| List layout (Ctrl+B) | PASS | PASS | PASS | PASS | PASS | PASS |
| Views menu | PASS | PASS | PASS | PASS | PASS | PASS |
| Inbox page | PASS | PASS | PASS | PASS | PASS | PASS |
| Bulk bar with the Priority menu | PASS | PASS | PASS | PASS | PASS | PASS |
| Card peek (Space held; none on the phone) | PASS | PASS | PASS | PASS | PASS | PASS |
| Squads page header (loaded by URL) | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL |
| All projects (closed sprints hidden) | PASS | PASS | PASS | PASS | PASS | PASS |
| Header with long project/sprint/squad names | PASS | PASS | PASS | PASS | PASS | PASS |

108 rows, 102 PASS, 6 FAIL; every FAIL is `qa-bug-squads-direct-load-no-inbox`
(the sweep opens /squads by its URL: no Inbox/Triage/Requests; the
Sprint picker and Show closed are correctly gone). The Inbox page rows
are PASS this time: the badge counting what waits on you is the PM's
decision (Sprint 10 marked them FAIL).

## Not covered, or unsure

- Main moved from `41ed064` to `0ee5041` during the pass (peek
  follow-ups, the header at 641-1023 px, Insights, milestones); not
  re-run on the newer main.
- The peek with the mouse (hover then Space) and on a needs-you row were
  not driven (the task asked keyboard only); reduced motion is always on
  in the harness.
- inbox-follow-ups (2), the feed link from the Inbox summary, was not
  checked.
- `pm sprint add` wording (leftovers-from-the-first-qa-fix-batch item 2)
  and the plugin test order are not board-visible: qa-s11-cli and the
  full suite.
- The Ask box's Tab stop on the document is headless Chrome's stand-in for
  the browser UI; a windowed Chrome was not tried.
