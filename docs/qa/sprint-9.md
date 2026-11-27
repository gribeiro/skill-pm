# QA report: Sprint 9

**Sprint 9: "Linear-style board: command menu, quick edits, display options,
burn-up, labels"**: 62 tasks delivered (`pm sprint show "Sprint 9" --json`,
`retro.done`; listed with `python3 scripts/qa/s9_sprint_tasks.py "Sprint 9"`).

QA parent task `qa-sprint-9`, in four parts. The detailed per-part reports
are kept as written:

| Part | Task | Report | Main tested | Tests |
| --- | --- | --- | --- | --- |
| CLI and backend (32 tasks) | `qa-s9-cli` | [sprint-9/cli.md](sprint-9/cli.md) | `6800a9c` (first pass `0e5eaaf`, same results) | `tests/qa/test_cli_sprint9.py` (61 tests) |
| Board core in a browser (23 tasks) | `qa-s9-board-core` | [sprint-9/board-core.md](sprint-9/board-core.md) | `0e5eaaf` | `tests/qa/test_board_core.py` (29 tests) |
| Board pages, plugins UI, accessibility (13 areas) | `qa-s9-board-pages` | [sprint-9/board-pages.md](sprint-9/board-pages.md) | `0e5eaaf` | `tests/qa/test_board_pages.py` (55 tests) |
| This report, gaps, re-test | `qa-s9-report` | this file | `76df6bc` (current main) | targeted re-runs, see below |

**Current main: `76df6bc`** (Merge pm/qa-fixes-s9-a, the first batch of QA
bug fixes). The report branch `pm/qa-s9-report` is `squad/qa` with that
main merged in.

**scripts/check.sh (`pm test`)**:

- `6800a9c` (qa-s9-cli): PASS (compile, changelog, tests, smoke), 211.6 s;
  `0e5eaaf`: PASS, 141.7 s.
- `76df6bc` (this branch): PASS (compile, changelog, tests, smoke), 152.4 s
  before this report's changes and 312.1 s after them (run alongside the
  CLI QA module).

**QA suite (`python3 -m unittest discover -s tests/qa -t .`)**: 145 tests.
Each part ran its own module in full on its base (all OK with the expected
failures for its open bugs). On `76df6bc` this report re-ran
`test_cli_sprint9.py` in full and, from the browser modules, every test tied
to a bug plus their neighbours (13 tests, see "Re-test on 76df6bc"); the
full browser modules were not re-run (slow).

## Result

Per delivered task, combining the parts (a task tested in two parts fails
if either part fails): **56 pass, 6 fail, 0 other, out of 62** as tested.
After the re-test on `76df6bc`, 4 of the 6 fails are fixed: **60 pass, 2
fail** (board-settings and design-strips, both with open bugs).

Bugs: 10 tasks labelled `qa` + `bug` (9 from the parts, 1 from this
report); 6 fixed on `76df6bc` and confirmed by re-test, 4 open.

## Delivered tasks

Source: C = cli.md, BC = board-core.md, BP = board-pages.md, R = checked
for this report (see "Tasks no part covered"). "As tested" is the result
on the part's base sha; "76df6bc" is the re-test of failing rows.

| # | Task | Source | As tested | 76df6bc | Bug / notes |
| --- | --- | --- | --- | --- | --- |
| 1 | storage-foundations | C | pass | - | Export/import no longer exists (removed before Sprint 9), not counted. |
| 2 | board-request-assistant | BC (UI), R (back end) | pass | - | UI: BC. Back end covered by unit tests (see below). `qa-bug-ask-result-sprint-sprint` (P2, copy, fixed in 76df6bc). |
| 3 | tests-faster | C | pass (caveat) | - | The 3x speed-up can't be re-measured fairly (suite doubled, machine shared). |
| 4 | conflict-free-lists | C, BC | pass | - | No pixel diff against the pre-change main (gone). |
| 5 | merge-train | C | pass | - | |
| 6 | plugins-design | C | pass | - | |
| 7 | plugins-kernel | C | pass | - | |
| 8 | design-direction | R | pass | - | Checked here: docs/design/direction.md, tokens, contrast. |
| 9 | plugins-xs-readme | C | pass | - | |
| 10 | plugins-trust-gaps | C | pass | - | Real-DB terminal rule covered by tests/test_plugin_trust.py only. |
| 11 | test-fail-shadow | C | pass | - | |
| 12 | board-hide-closed-sprints | BC | pass | - | |
| 13 | board-command-menu | BC | pass | - | |
| 14 | board-quick-edits | BC | pass | - | Drag and drop not driven. |
| 15 | sprint-burnup | BC | pass | - | `qa-bug-burnup-strip-count-mismatch` (P2, strip vs burn-up counts; fixed in 76df6bc, test passes). |
| 16 | board-new-task | BC | pass | - | |
| 17 | task-labels | C (CLI/API), BC (UI) | pass | - | `qa-bug-label-chip-no-ellipsis` (P2, counted under design-cards; fixed in 76df6bc). |
| 18 | board-display-options | BC | pass | - | "No flash before first paint" not measured. |
| 19 | triage-inbox | C, BP | pass | - | |
| 20 | task-relations | C (CLI), BC (UI) | pass | - | `qa-bug-relate-reverse-duplicate-message` (P2, wrong error text; done definition holds; open). Triage #27. |
| 21 | board-saved-views | BC | pass | - | |
| 22 | task-comments | BP | pass | - | |
| 23 | task-git-links | BP | pass | - | |
| 24 | task-templates | C, BP | pass | - | |
| 25 | board-inbox | BC | pass | - | |
| 26 | task-auto-archive | C, BP | pass | - | |
| 27 | sprint-updates | C, BP | pass | - | |
| 28 | model-registry | C | pass | - | |
| 29 | board-settings | BP | **fail** | **fail** | `qa-bug-settings-board-no-density` (P1, was P0; open, in qa-fixes-s9-b). Board section has no density and doesn't save through the prefs API. |
| 30 | board-model-form | BP | pass | - | |
| 31 | worker-runner | C | pass | - | Not tried against a real codex binary (triage #18, declined). |
| 32 | board-auto-refresh | BP | pass | - | |
| 33 | agent-transcripts | BP | pass | - | |
| 34 | plugins-cli | C | pass | - | |
| 35 | plugins-hooks | C | pass | - | |
| 36 | plugins-board | BP | pass | - | |
| 37 | design-header | BC | pass | - | |
| 38 | design-cards | BC | **fail** | pass | `qa-bug-phone-move-button-40px` (P2), `qa-bug-label-chip-no-ellipsis` (P2); both fixed in 76df6bc, tests pass. |
| 39 | design-sheet | BC | pass | - | |
| 40 | design-strips | BC, BP | **fail** | **fail** | `qa-bug-squad-strip-sprint-name-390` (P2, open, in qa-fixes-s9-b): the collapsed sprint strip on /squad/&lt;name&gt; at 390 px shows "B..". BC passed it on `/`; BP failed the squad page. Attributing that page to design-strips (sprint strip + Squads page) is this report's call. |
| 41 | plugins-xs-design-questions | C | pass | - | Decision task; effects checked. |
| 42 | qa-on-sprint-close | C | pass | - | |
| 43 | plugins-xs-wiring | C | pass | - | |
| 44 | plugins-core-wiring | C | pass | - | |
| 45 | merge-off-main | C | pass | - | |
| 46 | rename-to-servicepm | C | pass | - | |
| 47 | project-rename-command | C | pass | - | |
| 48 | servicepm-logo | BC | **fail** | pass | `qa-bug-logo-hidden-on-phone` (P1, was P0). PM decision: on phones the logo heads the Filters disclosure; fixed in 76df6bc; test changed to check the disclosure as the PM asked, passes. |
| 49 | feed-quiet-prefs | C | pass | - | Browser half ("nothing added to the feed") not driven by a board part; CLI/API, the `{quiet: true}` registrations and `?skip=` checked. |
| 50 | assistant-test-flake | C | pass | - | Backlog bug `flaky-assistant-test-crash` looks fixed by this task (still open). |
| 51 | plugins-xs-builtin-choice | C | pass | - | Decision task. |
| 52 | plugins-example | C | pass | - | |
| 53 | plugins-xs-board-wiring | R | pass | - | Checked here from C, BC, BP + unit tests, see below. |
| 54 | design-xs-readme-docs-design | R | pass | - | Checked here. |
| 55 | liveness-ps-failure | C | pass | - | |
| 56 | design-xs-plugin-example-pm-agent | R | pass | - | Checked here. |
| 57 | board-bulk-edit | BC | pass | - | |
| 58 | plugins-builtin | C | pass | - | Board rendering of the burn-up: BC sprint-burnup. |
| 59 | design-phone | BC | **fail** | pass | `qa-bug-phone-move-button-40px` (P2), fixed in 76df6bc, test passes. |
| 60 | design-sweep | BC | pass | - | |
| 61 | design-xs-markup-followups | BC | pass | - | |
| 62 | design-touch-header | BC | **fail** | pass | `qa-bug-touch-logo-link-24px` (P2), fixed in 76df6bc, test passes. |

Tally as tested: 56 pass (52 from the parts, 4 checked here), 6 fail, 0
other. On 76df6bc: 60 pass, 2 fail. Every fail row names a bug that exists.

Also tested but **not a Sprint 9 delivery**: `header-icons` (BC: PASS) is
not in Sprint 9's `retro.done`; it's listed in board-core.md because it
was on main `0e5eaaf`.

### Tasks no part covered (checked for this report, on 76df6bc)

- **design-direction**: docs/design/direction.md exists with the audit
  (section 1), the chosen direction (2), the token system (3: palette,
  semantic roles, type, space, shape, elevation, motion), component rules
  (4) and a gallery (6); `pmtool/static/app.css` defines the tokens with
  `light-dark()` (24 uses); before/after shots under `docs/design/shots/`
  (before/, after/ and per design task). `python3 scripts/contrast_check.py`:
  552 pairs, 0 under the threshold. No layout regression: BC's design-sweep
  (no overflow at 390/1024/1440, both themes). Pass.
- **plugins-xs-board-wiring**: the server `_static` hook is in
  `pmtool/server.py` (`plugin_board.serve_static`); the browser checks it
  asked for were done by the parts: Settings > Plugins toggles and a sample
  plugin's chip, detail section, command and route (BP plugins-board), the
  burn-up on first load (BC sprint-burnup), the Code section of the detail
  sheet (BP task-git-links), `/api/x/burnup` 404 and no module after
  `pm plugin disable burnup` (C plugins-builtin), the hello example's
  `/x/hello/hello.js` listed and served (C plugins-example). Unit tests:
  `python3 -m unittest discover -s tests -t . -p "test_plugin_*.py"`: 188
  tests OK. Not driven in a browser: the burn-up disappearing when the
  plugin is disabled at runtime, and the console with each built-in
  disabled. Pass.
- **design-xs-readme-docs-design**: README.md names `docs/design/` (line
  692, next to `docs/plugins/`); `tests/test_readme.py` passes in check.sh.
  Pass.
- **design-xs-plugin-example-pm-agent**: `tests/test_plugin_example.py`
  drops `CLAUDECODE` and `PM_AGENT` from the child env (line 161);
  `pm test` on this branch, started from an agent session, passes
  (test_plugin_example included). Pass.
- **board-request-assistant, back end** (CLI `pm request ...`, API,
  runtime with the fake binary: success, question + resume, failure, cap,
  missing binary): covered by unit tests, `tests/test_request_assistant.py`
  and the other `tests/test_re*.py`: 71 tests OK on 76df6bc
  (`-p "test_re*.py"`). The fake-assistant success, Undo, "Write the task
  myself" and offline paths were driven in a browser by BC; the
  multiple-choice question form, Retry and the running cost were not.

### Re-test on 76df6bc

Main merged qa-fixes-s9-a (fixes for six of the bugs) after the parts ran.
On this branch:

- `test_burnup_counts_match_sprint_strip`, `test_ask_result_says_sprint_once`,
  `test_long_label_chip_shows_ellipsis`, `test_touch_header_logo_link_44px`,
  `test_cards_phone_targets_44px`: were `expectedFailure`, now **unexpected
  successes**: fixed. Markers removed (a comment names the bug and 76df6bc).
- `test_logo_on_phone`: still failed as written (it wanted the mark in the
  closed phone header row). The PM decided (comment on
  `qa-bug-logo-hidden-on-phone`) that the phone row stays as direction.md
  has it and the mark heads the Filters disclosure; the test now checks the
  disclosure (mark painted, "ServicePM" text, a 44 px row) and passes.
- Run together with `test_burnup_graph`, `test_logo_desktop`,
  `test_cards_focus_ring_and_targets`, `test_header_one_row_no_overflow`:
  10 tests OK.
- Still `expectedFailure` (bugs open): `test_reverse_duplicate_message`,
  `test_board_section_has_density`, `test_squad_strip_sprint_name_readable_390`.
- `test_cli_sprint9.py` in full
  (`python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint9.py`):
  61 tests, OK (expected failures=1), 523 s (alongside a check.sh run).

Not re-done on 76df6bc: the layout sweep screenshots and the full browser
modules; the six fixed bugs were confirmed by their tests only.

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Notes |
| --- | --- | --- |
| 1. Delivered tasks | fail (6 of 62 as tested; 2 on 76df6bc) | All 62 have a row above; every fail names a bug. |
| 2. Tests | pass | `pm test` PASS on 6800a9c, 0e5eaaf and 76df6bc. |
| 3. Use the product | fail (bugs filed) | Browser: BC 88 surface x width x theme rows, 78 pass, 10 fail (all named bugs, all fixed in 76df6bc); BP 42 page x width x theme rows, 40 pass, 2 fail (`/squad/web` at 390, open). CLI: 32 tasks pass, error paths both ways (`--json` and plain). Accessibility: pass (Tab order, Escape, AX tree names and roles, contrast 542 pairs on 0e5eaaf / 552 on 76df6bc). |
| 4. Regression | pass (n/a before) | No earlier sprint had QA scripts; Sprint 9 adds 145 tests under `tests/qa/`, documented in `tests/qa/README.md` and named in checklist section 7. |
| 5. Bugs | pass | 10 tasks, supervisor-level, labels `qa` + `bug`, steps / expected / actual / screenshot or test; see below. |
| 6. Report | pass | This file plus the three part reports; screenshots under `docs/qa/shots/sprint-9/`. |
| 7. This repo: board and CLI | pass | Real DB and the live board on 8765 never used; temp `PM_DB` everywhere. Section 7 now names the Sprint 9 scripts and tests so the next QA re-runs them. |

## Bugs filed

All labelled `qa` and `bug`, supervisor-level, in Sprint 10. Checked with
`python3 scripts/qa/s9_bugs.py` (`pm task list --label qa|bug --json`).

| Slug | Priority | Title | Delivered task | Status |
| --- | --- | --- | --- | --- |
| `qa-bug-relate-reverse-duplicate-message` | P2 | pm task relate B duplicate A, when A is already a duplicate of B, suggests marking B a duplicate of itself | task-relations | backlog |
| `qa-bug-logo-hidden-on-phone` | P1 (filed P0, lowered by the PM) | ServicePM logo is not shown anywhere in the phone header (390 px) | servicepm-logo | done (76df6bc), re-tested: pass |
| `qa-bug-burnup-strip-count-mismatch` | P2 | Sprint strip and burn-up disagree on done/scope counts (4/18 vs 3 of 17) | sprint-burnup (+ task-relations) | done (76df6bc), re-tested: pass |
| `qa-bug-ask-result-sprint-sprint` | P2 | Ask the PM result says 'Sprint Sprint 3' for a filed task | board-request-assistant | done (76df6bc), re-tested: pass |
| `qa-bug-label-chip-no-ellipsis` | P2 | Long label chips on cards are cut off mid-word with no ellipsis | task-labels, design-cards | done (76df6bc), re-tested: pass |
| `qa-bug-phone-move-button-40px` | P2 | Card Move buttons are 40 px tall on phones, under the 44 px touch target | design-cards, design-phone | done (76df6bc), re-tested: pass |
| `qa-bug-touch-logo-link-24px` | P2 | On touch screens the header's home (logo) link is a 24 px target, not 44 px | design-touch-header | done (76df6bc), re-tested: pass |
| `qa-bug-settings-board-no-density` | P1 (filed P0, lowered by the PM) | Settings > Board has no density (or other display preferences) and does not save through the prefs API | board-settings | backlog (qa-fixes-s9-b) |
| `qa-bug-squad-strip-sprint-name-390` | P2 | On /squad/&lt;name&gt; at 390 px the collapsed sprint strip cuts the sprint name to its first letter (B..) | design-strips (squad pages) | backlog (qa-fixes-s9-b) |
| `qa-bug-serial-tests-run-qa-suite` | P2 | CHECK_SERIAL=1 scripts/check.sh also runs the tests/qa browser and CLI QA suites | tests-faster | backlog (filed by this report) |

The last one was found while writing `tests/qa/README.md`:
`scripts/run_tests.py --serial` uses `unittest` discovery from `tests/`,
which recurses into the `tests/qa` package (1663 tests found, 145 from
`tests/qa`), while the default parallel run only takes `tests/test*.py`.
It doesn't change any Sprint 9 result (tests-faster's done definition
holds in the default mode).

Other tasks labelled `qa` + `bug` that are not bugs QA filed:
`qa-fixes-s9-a` (done) and `qa-fixes-s9-b` (in progress), the PM's fix
batches. Labelled `bug` but not `qa`: `board-main-scroll-empty-space`,
`design-xs-plugin-example-pm-agent` (a Sprint 9 delivery, row 56),
`flaky-assistant-test-crash`.

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 24 | qa-s9-board-core | Board server prints full tracebacks when a browser drops a request (BrokenPipe/ConnectionReset) | accepted, task `board-server-prints-full-tracebacks-when-a-brows` |
| 25 | qa-s9-board-core | Activity shows two rows for every board quick edit | accepted, task `activity-shows-two-rows-for-every-board-quick-ed` |
| 27 | qa-s9-cli | Marking a parent with open sub-tasks a duplicate leaves its children pointing at a done duplicate | accepted, task `marking-a-parent-with-open-sub-tasks-a-duplicate` |
| 31 | qa-s9-board-pages | Detail sheet logs a 404 console error for every task without runs | accepted, task `detail-sheet-logs-a-404-console-error-for-every` |

## Not covered / caveats

From the part reports and this one:

- **Export/import** (storage-foundations, task-labels, task-relations):
  `pm board export|import` was removed before Sprint 9; nothing to test.
- **tests-faster**: the 3x claim can't be re-measured (the suite grew from
  about 750 to about 1400 tests; other suites shared the machine).
- **Real-DB-only rules** (plugins-trust-gaps: trust needs a terminal on the
  default DB): QA never points pm at the real DB; covered by
  tests/test_plugin_trust.py.
- **Paths covered by unit tests only**: merge-train held-task refusal,
  plugin cycles/versions, hook timeouts, the merge-off-main second-process
  read, project rename with a running worker / open request, squad
  liveness ps-failure and needs_resume.
- **worker-runner**: never run against a real codex binary (needs the
  user; triage #18 declined).
- **Drag and drop** between lanes was not driven (moves by keys, menus and
  the bulk bar).
- **board-display-options**: "applied before first paint without a flash"
  not measured.
- **board-request-assistant**: the multiple-choice question form, Retry
  after a failure and the running cost were not driven in a browser.
- **conflict-free-lists**: no pixel diff against the pre-change main.
- **Contrast** was measured on the text on screen per screenshot state and
  by `scripts/contrast_check.py`; chips not on screen were not measured.
- **feed-quiet-prefs**: the browser half (no feed rows after changing
  preferences on the board) was not driven; the CLI/API half was.
- **plugins-xs-board-wiring**: the burn-up disappearing when the plugin is
  disabled at runtime, and the console with each built-in disabled, were
  not checked in a browser.
- **Headless Chrome** marks the page hidden after Escape, pausing polling;
  the page harness turns on focus emulation (not a product bug).
- **Re-test on 76df6bc** covered the bug tests and their neighbours, not
  the full browser modules or the screenshot sweep.
- **design-strips fail** is this report's attribution of the /squad page
  bug (board-pages names the page, not a task).
- Older backlog bug `flaky-assistant-test-crash` looks fixed by
  assistant-test-flake; the PM may close it.
