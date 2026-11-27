# QA Sprint 12: board core in a browser (Insights, tablet header, peek)

QA task: `qa-s12-board-core`. Branch `pm/qa-s12-board-core` (from
`squad/qa`, with main merged in: main was already in it).

**Main tested: `2f4b40a`** (Merge pm/board-leftovers-6). Tested on
2026-11-27.

## How it was tested

- Harness: `scripts/qa/board_qa.py` (unchanged), plus:
  - `scripts/qa/s12_core_seed.py`: `seed_s12` = Sprint 11's seed (the shop
    with two closed sprints, the blog with none, the long project, sprint
    and squad names) plus `metrics` (five closed sprints and an active one;
    21 done tasks with known cycle times from a fake clock, 26 runs on opus
    and sonnet: ok, failed then ok, abandoned then ok; labels, priorities,
    two QA bugs, a done duplicate, one task carried at close, and one task
    of 20 days in Sprint 4 for the cycle-time outlier) and `solo` (one
    closed sprint with two done tasks).
  - `scripts/qa/s12_core_sweep.py`: every core surface of Sprints 9-11
    (`board_qa.SURFACES + SURFACES_S11`) and six of Sprint 12 (Insights,
    Insights with every table open, Insights with no closed sprint, the
    pinned peek, the Requests panel with 112 failed requests, the header's
    Filters band with long names); the layout checks of `Board.layout` plus
    the **console**: `console.error`, uncaught exceptions and Chrome's own
    error log (`Log.enable`: a failed load, a 403).
  - In `tests/qa/test_board_s12.py`, a `fetch` wrapper installed before the
    board's modules records every non-GET request and its HTTP status, so
    each UI flow is checked for 403s (and any failed write).
  - `scripts/qa/s12_core_probe.py` (api, insights, searchrow),
    `scripts/qa/s12_core_peek_suite.py` (the product's `tests/test_board_peek.py`
    with `PM_BROWSER_TESTS=1`), `scripts/qa/s12_core_copy_shots.py`.
- `PM_DB`/`PM_HOME` in a temp dir, `BoardServer` on a free port, the fake
  assistant; the real DB and the board on 8765 were never opened, no model
  was called. (HOME: see "Not covered, or unsure".)
- Widths 390x844 (phone, touch, 2x), 1024x768, 1440x900; 641, 700, 768,
  820, 900, 1023 (and 767, 799, 800, 839, 840, 860, 899, 904, 936, 960,
  1016) for the tablet header; 1280, 1366, 1439, 1440, 1599, 1600, 1700
  where an item names them. Mouse and touch (`Emulation.setTouchEmulationEnabled`),
  light and dark (`prefers-color-scheme`), reduced motion.
- Screenshots: the tests' own (`$TMPDIR/pm-qa-s12-core-shots`, the sweep's
  in its `sweep/`); committed: the bug shots and one per surface under
  `docs/qa/shots/sprint-12/core/` (`python3 scripts/qa/s12_core_copy_shots.py`),
  named surface-width-theme.

## Earlier modules on main, once, before any change

On `2f4b40a`, the test files as they are in `squad/qa` (with QA's
token-aware helpers), each module on its own (`scripts/qa/run_modules.py`):

| Module | Result | Time |
|---|---|---|
| `test_board_core.py` | **29 tests, OK** | 142 s |
| `test_board_s10.py` | **37 tests, OK** | 253 s |
| `test_board_s11.py` | **27 tests, OK** (no expected failures: both Sprint 11 markers were removed by qa-s11-report) | 448 s |
| `test_board_scroll_bottom.py` | **5 tests, OK** | 33 s |

No traceback, BrokenPipe or ConnectionReset in any of the four logs. No
test-side failure from Sprint 12's intended changes, so none of the four
files is modified (no marker to remove, nothing to comment).

## The new module

`tests/qa/test_board_s12.py`, on `2f4b40a`:

| Run | Result | Time |
|---|---|---|
| final (committed tests) | **32 tests, OK, 2 expected failures** (the two P2 bugs below); no traceback in the log | 1788 s |
| `pm test` (`scripts/check.sh`: compile, changelog, logo, 1953 tests, smoke) | **PASS** (1 flaky: `test_mask_gaps.Performance.test_large_single_tokens` (`url-safe`, task text), a wall-clock ratio, passed on retry; the same test is triage #53 from qa-s12-cli) | 144 s |

(`run_modules.py`'s summary line says "failures=2" for this run: its
regex also matches inside "expected failures=2"; the unittest result is
`OK (expected failures=2)`.)

One earlier full run (same tests but the stricter view-save check) lost
Chrome halfway through `Insights` (BrokenPipe on the DevTools socket in
10 tests, from the "All projects" step on). The machine was heavily
loaded then (the run took twice as long, 3556 s, while the other QA
workers ran their suites; qa-s12-cli's load test runs a busy loop per
CPU). The `Insights` and `WritesWithToken` classes alone then passed (90
s), and so did the full run above. A closed DevTools socket means the
browser itself went away (a crashed page keeps the socket), so it is
counted as load, not as a board bug; worth watching in the next pass.

`test_board_s12.py` skips cleanly without Chrome (module-level `SkipTest`)
and uses temp DBs only.

| Class | Tests | Covers |
|---|---|---|
| `Insights` | 8 (1 expectedFailure) | board-insights; insights-milestones-leftovers (3), (4), (5); `qa-bug-insights-one-plural-wording` |
| `InsightsLink` | 1 (30 sub-tests) | insights-milestones-leftovers (1) |
| `TabletHeader` | 4 (144 + 12 sub-tests) | header-tablet-widths |
| `TabletLeftovers` | 6 (1 expectedFailure) | tablet-header-leftovers (1)-(4), board-leftovers-6's link order; `qa-bug-search-row-wraps-with-long-label` |
| `RequestsCount` | 1 | requests-count-stops-at-50 |
| `CarriedOverDuplicate` | 1 | carried-over-reopened-duplicates |
| `PeekFollowUps` | 6 | peek-follow-ups (and runs the product's peek Chrome suite) |
| `S11BugsRetest` | 2 (14 + 6 sub-tests) | qa-bug-header-inbox-word-1280, qa-bug-squads-direct-load-no-inbox |
| `WritesWithToken` | 2 | every UI write with the page token (no 403) |
| `CoreSweep` | 1 (180 rows) | every core surface, 390/1024/1440 x light/dark |

The product's own peek Chrome suite, `tests/test_board_peek.py` with
`PM_BROWSER_TESTS=1` (`python3 scripts/qa/s12_core_peek_suite.py --keep-home LOG`):
**33 tests, OK** (34 s), its 9 `TestPeekInChrome` and 7
`TestPinnedPeekInChrome` tests run, none skipped.

## Per task

| Task | Result | Widths / themes | What was checked | Bug |
|---|---|---|---|---|
| board-insights | **PASS** (one P2 wording bug) | 390, 1024, 1440 x light, dark | Below. | `qa-bug-insights-one-plural-wording` (P2) |
| header-tablet-widths | **PASS** | 641, 700, 768, 820, 900, 1023 x mouse, touch x light, dark x 6 pages | Below. | - |
| tablet-header-leftovers | **PASS except item (3) with a long label** | 641-1023 mouse and touch, both themes; 1440 | Below. | `qa-bug-search-row-wraps-with-long-label` (P2) |
| insights-milestones-leftovers (board items) | **PASS** | 641-1700 mouse/touch, both themes (link); 1440 (the rest) | Below. Item (7) (milestones in Settings) is qa-s12-board-pages'; (2), (6), (8) are not board-visible here. | - |
| requests-count-stops-at-50 | **PASS** | 1440, 1024 x light, dark; 820 light; 390 | Below. | - |
| carried-over-reopened-duplicates | **PASS** | 1440 light, 1024 dark, 390 light | Below. | - |
| peek-follow-ups | **PASS** | 1440 light, 1024 dark; 390 and 1024 touch (not offered) | Below. | - |
| qa-bug-header-inbox-word-1280 (re-test) | **PASS (fixed)** | 1280, 1366, 1439, 1440 mouse; 1440, 1599, 1600 touch x light, dark | Triage, Inbox and Requests agree at every width: no words below 1440 with a mouse, words from 1440; touch: none at 1440-1599, all three from 1600. Header one row, no overflow. (`header-words-1280-light-mouse.png`) | - |
| qa-bug-squads-direct-load-no-inbox (re-test) | **PASS (fixed)** | 390, 1024, 1440 x light, dark | /squads opened by its URL has the same Inbox, Triage and Requests as when reached from the Board tab (390: in the Filters band; Requests is the Ask button there); all three shown from 1024. No page or console error. (`squads-direct-1440-light.png`) | - |
| Board writes with the write token | **PASS** | 1440 light | Below. | - |
| Core surfaces sweep | **PASS** | 390, 1024, 1440 x light, dark | 30 surfaces x 6 = 180 rows, no issue (below). | - |

### board-insights

- **Charts match the data** (`metrics`, 5 closed sprints, 1440 light):
  every mark's accessible name (which is also its tooltip) was compared
  with `GET /api/insights?range=all`, formatted the page's way (a Python
  copy of `insights-geom.js` `dur`, `durShort`, `pct`, `spreadText`):
  Tasks done per sprint (done and P0/P1/P2, e.g. "Sprint 2: 5 done (P0 1,
  P1 2, P2 2)"), Cycle time (median, middle half, range, n), First-pass
  rate, Runs by model (finished, ok, failed, abandoned), the slowest tasks
  in the API's order. The four KPIs equal the API's totals. Against
  `pm stats --sprint all` (`stats.stats(conn, "metrics", "*")`): the five
  closed sprints' done counts, their sum (21), ok runs (21), finished runs
  (26) and duplicates (1) all agree. "Show table" of Tasks done lists the
  API's rows. The scope line reads "metrics · All 5 closed sprints: Sprint
  1 to Sprint 5". (`insights-1440-light.png`)
- **Widths and themes**: 390, 1024, 1440 x light and dark: all six charts
  drawn, each inside its panel, no page overflow, header one row from
  1024, text contrast passes in `#insights-view` (top and scrolled to the
  bottom), no window or console error. (`insights-1024-dark.png`,
  `insights-390-dark.png`)
- **Empty and one-sprint states**: the blog (no closed sprint): "No closed
  sprints yet: Insights fill in once a sprint is closed.", no panels
  (`insights-empty-1440-light.png`). `solo` (one closed sprint): "All 1
  closed sprint: First", every panel as numbers, no SVG, e.g. "median 5h
  0m, range 3h–7h (n=2)"; contrast passes in dark
  (`insights-one-sprint-1440-dark.png`). The shop (two closed sprints):
  still numbers ("Sprint 1 4 done, Sprint 2 3 done"). All projects: "Pick a
  project" and no panels.
- **Keyboard and a11y**: G then N from the board opens /insights with focus
  on the "Insights" heading; the title is "Insights · ServicePM" (after
  the Inbox count). The range is a `role=group` of `aria-pressed` buttons.
  Every chart SVG is `role=group`, named by its panel title, described by
  its finding, with exactly one Tab stop; tabbing the page reaches each of
  the six figures once and the "Show table" buttons; arrows, Home and End
  move between marks and the tooltip shows the focused mark's name; "Show
  table" (Enter) sets `aria-expanded` and shows a table with row headers.
  "Go to Insights" is in the command menu; "Compare sprints in Insights"
  is under the sprint strip.
- **Bug (P2)** `qa-bug-insights-one-plural-wording`: "of 21 tasks, 1
  duplicates left out" (Done KPI) and "Sprint 2: 1 QA bugs, 1 fixed, ..."
  (the QA chart's mark name and tooltip). (`insights-qa-tooltip-1440-light.png`)
- Observation, not a bug: the cycle-time marks use `dur` for the median
  ("3h 0m") and `durShort` for the ranges ("3h"), as designed in
  insights-geom.js.

### header-tablet-widths

- Data: real worst-case counts (120 tasks waiting on you, 110 new triage
  items, 105 failed requests in each project) and the long project
  (`customer-self-service-portal-and-billing-migration`), squad
  (`storefront-and-checkout-experience`) and sprint ("Sprint 12: payments
  hardening and the new onboarding flow") of `seed_s11`.
- 641, 700, 768, 820, 900, 1023 px x mouse and touch x light and dark, on
  `/`, `/squad/<long squad>`, `/squads`, `/inbox`, `/triage`, `/settings`
  (144 cases): one header row, no page overflow, no header item past the
  right edge or overlapping another, no clipped header text, Filters shown,
  a three-digit count on screen, every touch control 44 px, no window
  error. (`header-board-641-light-mouse.png`, `header-board-1023-dark-touch.png`,
  `header-settings-768-light-touch.png`)
- Filters open at each width, mouse and touch, on the long squad's board:
  no overflow, nothing past the window; the Project and Squad comboboxes
  end in an ellipsis (`text-overflow: ellipsis`), the long project name is
  cut and its tooltip is the whole name (checked at 641).
  (`header-filters-open-768-light-mouse.png`)
- docs/design/direction.md states the rule: "From 641 to 1023 px ... the
  header is still one row and never wider than the window", the 768-1023
  and 641-767 rows of the width table, and "A long name in a picker ends
  in an ellipsis".

### tablet-header-leftovers (board-leftovers-5, board-leftovers-6)

| Item | Result | How |
|---|---|---|
| (1) Project picker as a combobox | PASS | 1440: `#project-combo` is `role=combobox`, the native select is hidden; typing "customer" leaves "All projects" (pinned) and the long project; ArrowDown, Enter picks it (the hidden select follows); ellipsis and tooltip. |
| (2) Focus order in the Filters band | PASS | 900 mouse, 768 touch, 700 mouse, 641 touch: Needs you before Filters; Tab from Filters reaches the pickers first at 768+, and below 768 the folded page links first, then the pickers (board-leftovers-6), the links shown above/before the pickers; the pickers below the row. |
| (3) Search row at 641-768 | PASS with short labels; **FAIL with a long label** | 641-839 mouse and 660-899 touch, both themes: two deliberate lines (Views and search; the chips, Label and Display) (`search-row-768-light-mouse.png`). The blog (no labels): one line from 840 (900 touch). The shop, whose labels include a 29-character one (the limit is 32), makes the Label select 233 px wide: at 840-944 px with a mouse and 900-1022 px on touch the row wraps and Display drops alone onto a second line (at 840 Label too), and at 641-656 px on touch Display is alone on a third line: `qa-bug-search-row-wraps-with-long-label` (P2) (`search-row-904-light-mouse.png`, `search-row-960-light-touch.png`). |
| (4) Chrome's default width | PASS | `scripts/board_shots.py` starts Chrome with `--window-size=1280,800`. |
| (5) flaky first-paint check | n/a | Not board-visible; `pm test` passes. |

### insights-milestones-leftovers, board items

| Item | Result | How |
|---|---|---|
| (1) Where the Insights link shows | PASS | With three-digit counts, light and dark: shown with a mouse at 641, 767, 768, 1023, 1600 and hidden at 1024, 1440, 1599; on touch shown at 641, 800, 1023, 1700 and hidden at 768, 799, 1600, as direction.md's table says; wherever it shows the header is one row with no overflow; on a phone it is a row of the Filters band (`#insights-open`). Also G N, the command menu and the strip link (above). |
| (3) Range and grouping kept across reloads | PASS | "Last 3" and Breakdown by Priority, then a reload: both kept; "The last 3 closed sprints: Sprint 3 to Sprint 5", three marks per chart; `GET /api/prefs` has `board.insights` `{range: "3"}` (server side, so it follows to another browser). |
| (4) One slow task doesn't squash the boxes | PASS | Sprint 4's 20-day task is an arrow at the top labelled "20d"; the axis tops at 12h (no "20d" tick); every box is 8 px or taller. |
| (5) "Most rework" never names the no-label group | PASS | By label, priority, template, model and squad: no "(no label)", "(none)", "(no run)" in the finding; by label it reads "Most rework: ux, 17% (1 of 6 done tasks)." although the unlabelled tasks have 75%. |

### requests-count-stops-at-50

With 112 failed requests (real data: `add_counts`): `GET /api/requests`
lists 50 and says `older: {count: 62}`; the Inbox API (all pages) has 112
request items waiting on you. At 1440 and 1024 x light and dark and 820
light: the header's Requests count is "112" (`aria-label` "Requests, 112
need you"), the Inbox badge equals the API's `waiting` (tasks + 112
requests); the panel lists 50 rows and ends "62 older requests not listed
(62 need you). pm request list shows them all."; header one row. On the
phone the Ask the PM button carries "112". (`requests-112-1440-dark.png`)

### carried-over-reopened-duplicates

The shop's done duplicate `cart-count-badge` reopened (backlog, still
`duplicate_of` set), then Sprint 3 closed carrying to Sprint 4: the retro
carries 15 tasks including it. Picking the closed Sprint 3 (Show closed):
the strip says "3/18 done" (3 done there + 15 carried) and "15 carried
over", the burn-up "3 of 18 done" (1440 light, 1024 dark; 390 light: the
strip). (`carried-strip-1440-light.png`)

### peek-follow-ups

- **Pinned peek**: on a focused card `I` shows the peek without holding a
  key; it is still there 1.5 s later, says "I or Esc to close", focus stays
  on the card and the sheet doesn't open; ArrowDown moves it to the next
  card; `I` again closes it, `I` opens it again; `Esc` closes it. 1440
  light and 1024 dark. (`pinned-peek-1440-light.png`)
- The card menu (Shift+F10) has "Peek"; it pins the peek; a click
  elsewhere closes it.
- **Shortcuts dialog** (`?`): "I — Pin the peek, without holding a key ...".
- Not on a phone (390) nor a touch screen (1024 touch): `I` shows nothing.
- **Elapsed time ticks**: a run started 50 s before the page loads; pinned,
  the peek says "Run 1 running · opus · <1m" and, still open, "... · 1m"
  within 45 s; the card's own chip says the same.
- **In the PM_BROWSER_TESTS suite**: `tests/test_board_peek.py` has
  `TestPeekInChrome` and `TestPinnedPeekInChrome` (pin, arrows, Esc,
  click, focus leaving, card menu, touch, the ticking time) behind
  `@unittest.skipUnless(BROWSER, ...)`; run with `PM_BROWSER_TESTS=1` they
  pass (33 tests, none skipped).

### Board writes with the page token

A `fetch` wrapper (installed before the board's modules) recorded every
non-GET request; Chrome's error log was read too. Every flow wrote and
every write answered 2xx, no 403 and no failed write:
a **drag** from Backlog to In progress (real HTML5 drag, `Board.drag`;
status in the DB), a **quick edit** (P then 1) and its undo (Ctrl+Z), a
**bulk** priority change on two cards, a **comment** from the sheet
(stored), the **Ask box** (a request filed by the fake assistant), the
**New task** form (task created), saving a **view**, and Insights' range
(a `PUT /api/prefs`).

## Core surfaces sweep (`s12_core_sweep.py`, in `CoreSweep`)

Every row: page overflow, header one row from 1024, overlay inside the
window, clipped header text, window errors, **console errors and Chrome's
error log (403s included)**, text contrast. **180 of 180 rows PASS.**

| Surface | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board (lanes, cards, sprint strip, burn-up) | PASS | PASS | PASS | PASS | PASS | PASS |
| Board showing a closed sprint | PASS | PASS | PASS | PASS | PASS | PASS |
| Detail sheet of a parent task | PASS | PASS | PASS | PASS | PASS | PASS |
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
| Squads page header (loaded by URL) | PASS | PASS | PASS | PASS | PASS | PASS |
| All projects (closed sprints hidden) | PASS | PASS | PASS | PASS | PASS | PASS |
| Header with long project/sprint/squad names | PASS | PASS | PASS | PASS | PASS | PASS |
| Insights (5 closed sprints, charts) | PASS | PASS | PASS | PASS | PASS | PASS |
| Insights with every table open | PASS | PASS | PASS | PASS | PASS | PASS |
| Insights, no closed sprint | PASS | PASS | PASS | PASS | PASS | PASS |
| Pinned peek (I; none on the phone) | PASS | PASS | PASS | PASS | PASS | PASS |
| Requests panel, 112 failed requests (phone: the Ask box) | PASS | PASS | PASS | PASS | PASS | PASS |
| Header Filters open, long names (1024+: no Filters) | PASS | PASS | PASS | PASS | PASS | PASS |

The Squads rows are PASS now (Sprint 11's six FAILs were
`qa-bug-squads-direct-load-no-inbox`, fixed). The sweep's seed has the
shop's 29-character label, but the sweep's widths (390, 1024, 1440) are
outside the search row's bad ranges: `qa-bug-search-row-wraps-with-long-label`
shows only in the tablet tests.

## Bugs filed

| Bug | Priority | Task | What |
|---|---|---|---|
| `qa-bug-search-row-wraps-with-long-label` | P2 | tablet-header-leftovers item (3) | With a long label (29 of 32 characters) the Label select is 233 px wide and the board's search row wraps: Display alone on a second line at 840-944 px (mouse) and 900-1022 px (touch), alone on a third line at 641-656 px (touch); direction.md says one line from 840 (900 touch). Fine without long labels. `search-row-904-light-mouse.png`, `search-row-960-light-touch.png`. Test: `TabletLeftovers::test_search_row_one_line_from_840_long_label`. |
| `qa-bug-insights-one-plural-wording` | P2 | board-insights | "1 duplicates left out" (Done KPI) and "1 QA bugs" (the QA chart's mark name and tooltip). `insights-qa-tooltip-1440-light.png`. Test: `Insights::test_one_is_singular`. |

No triage item was filed.

## Not covered, or unsure

- **HOME**: `PM_DB` and `PM_HOME` were temp everywhere, but HOME was not
  changed for Chrome: under a temp HOME, headless Chrome on this Mac never
  answers `Page.navigate` (every Chrome test of `tests/test_board_peek.py`
  timed out: 16 errors, with or without other load), so the product's
  peek suite is run with the real HOME (`s12_core_peek_suite.py
  --keep-home`, as `test_board_s12.py` does). The suite's servers use
  their own temp DBs; the real DB was never opened.
- Touch drag can't be driven headless (a scroll); the drag write was
  checked with the mouse.
- Of the saved views' writes only "Save current view…" is in the token
  check; "Update view", Manage views' rename and delete, and the Settings
  pages' writes (qa-s12-board-pages) were not driven here.
- Milestones on the board (insights-milestones-leftovers (7)), the
  Settings dialogs and sprint updates on the strip belong to
  qa-s12-board-pages; masking and token attacks to qa-s12-security.
- Reduced motion is always on in the harness; the peek's motion with
  animations was not looked at.
- Related, already in triage (#52, qa-s12-cli): Insights and `pm stats`
  leave every duplicate out, while the strip and the burn-up count a
  reopened one. Not filed again.
