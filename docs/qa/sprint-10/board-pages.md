# QA Sprint 10: Settings, prefs, transcripts, full pages suite

QA task `qa-s10-board-pages`. **Main sha tested: 87ef55d** (branch
`pm/qa-s10-board-pages` made from it; no product file changed).

Result: the 3 delivered tasks pass (settings-gaps, board-prefs-server,
transcripts-plain-logs) and the 3 re-tested bugs are fixed. The full
Sprint 9 pages suite found two failures of the Sprint 9 task
board-auto-refresh, both filed: **an idle board no longer reloads itself
after `pm serve` restarts with a new build**
(`qa-bug-auto-refresh-idle-blocked-by-sprint-combo`, P0, a regression from
the Sprint combobox), and **the "new version" Reload button can't be
clicked while the detail sheet is open**
(`qa-bug-reload-button-inert-under-sheet`, P0, hidden in Sprint 9 by the
idle reload). Every page x width x theme row passes; accessibility passes.

`scripts/check.sh` (`pm test` on this branch): PASS (compile, changelog,
tests, smoke), 349.3 s.

## Full `tests/qa/test_board_pages.py` on 87ef55d

| Run | Result |
|---|---|
| 1. As it was on main | **setUpModule error, 0 tests ran**: `board_shots.STORE_KEY` is gone (board-prefs-server moved the last project from localStorage to the pref `board.last-project`) |
| 2. Harness fixed (test side only) | 55 tests: **1 failure** (`TestBoardAutoRefresh`: page did not reload itself when idle; a real regression, see bugs), 1 expected failure, **1 unexpected success** (`test_squad_strip_sprint_name_readable_390`: fixed) |
| 3. After the test-side changes below | **57 tests, OK (2 expected failures**, one per new bug), 386 s |

Test-side changes, each caused by an intended product change or a fix:

- `scripts/qa/board_pages_qa.py`: the harness sets the last project with
  `PUT /api/prefs {"scope": "global", "key": "board.last-project"}`
  instead of a localStorage key (board-prefs-server, d02899f).
- `test_board_section_has_density`: no longer expectedFailure
  (qa-bug-settings-board-no-density, fixed by settings-gaps f19fb8d and
  board-prefs-server d02899f). Its old selector `[data-section=board]`
  matched the Settings nav link (text "Board"), so it could not see the
  density control even now; it checks the density buttons and their label.
- `test_squad_strip_sprint_name_readable_390`: no longer expectedFailure
  (qa-bug-squad-strip-sprint-name-390, fixed in qa-fixes-s9-b 53ef29c).
- `assertNoErrors` no longer ignores 404s from `/api/transcript/`
  (detail-sheet-logs-a-404-console-error-for-every, fixed in 53ef29c).
- `TestBoardAutoRefresh` split in three over one probe run: the stale
  banner, the note shown instead of reloading with a sheet open, and no
  reload while busy still pass; `test_idle_reload_keeps_url` and
  `test_reload_button_works_with_sheet_open` are expectedFailure for the
  two new bugs. The probe now also records whether the Reload button can
  be hit with the sheet open (`button_hit`): in Sprint 9 "the button
  reloads" passed only because the click closed the sheet and the idle
  reload then ran.

## How it was tested

- `scripts/qa/board_pages_qa.py` (extended): temp `PM_DB` / `PM_HOME` /
  `PM_SECRETS=file`, `pmtool.server.BoardServer` on a free port with
  plugins mounted, headless Chrome over CDP (client from
  `scripts/board_shots.py`). New for Sprint 10: `seed_s10` (projects
  `cli-twin`, `adopt`, `adopt-cli` for the QA switch; a finished codex-style
  `transcript.log` with ANSI colours, a `\r` progress bar, an OpenAI key and
  `exit.json`; a running command-runner `transcript.log`; a mixed log with a
  plain banner, stream-json and plain stderr lines; a task with no runs),
  `Browser` (a second Chrome with its own `--user-data-dir` on the same
  server), a localStorage spy (wraps `Storage.prototype` before any page
  script and records the calling file of every localStorage call), and
  network request/response logging.
- `tests/qa/test_board_pages_s10.py` (new, unittest, skips without Chrome,
  temp DB only): **31 tests, OK (1 expected failure,
  `TestAutoRefreshIdle`)**, 300 s. Run from the repo root:
  `python3 -m unittest discover -s tests/qa -t . -p 'test_board_pages_s10.py'`.
- `pm` CLI runs (`pm -p <project> --json project set --qa`, `project show`)
  get the temp `PM_DB` and no `PM_AGENT`.
- `scripts/qa/s10_refresh_debug.py`: the diagnostic that found the cause of
  the auto-refresh regression. `scripts/qa/s10_copy_shots.py` copies the
  representative screenshots.
- Every screenshot named below was looked at.

## Delivered tasks

| Task | What was checked (main path; edge cases) | Result | Bug |
|---|---|---|---|
| settings-gaps | **QA switch** (Settings > Project, "QA at sprint end"): on for `demo` from the board says "Saved. Created squad qa."; `pm project show --json` `qa` for `demo` equals the CLI twin after `pm project set --qa` (`enabled`, `squad`, `scope`, `squad_exists`) and the two squads have the same goal and scope; off keeps the squad (= `--no-qa`); on again says "Saved" (adopted, not created twice); a reload shows the DB state. Adopt: project `adopt` with its own `qa` squad (scope `custom/qa/**`, own goal): on keeps that squad unchanged, same result as `pm project set --qa` on `adopt-cli` (`created_squad` false). **Board options** (Settings > Board): Card density Compact sets `#board[data-density=compact]` and the Display popover shows Compact (same setter); Activity rail off: at 1440 the rail leaves the page (`html.activity-rail-hidden`), the header's Activity button opens it as a drawer; burn-up off: the strip's Burn-up is folded (`aria-expanded=false`, body hidden), unfolding on the board turns the Settings switch back on; Show closed sprints on shows in the header checkbox, unticking the header box unticks Settings. Each saves its pref (`board.display`, `board.activity-rail`, `board.burnup-open`, `board.show-closed`). 390/1024/1440 light and dark: see the matrix | PASS | |
| board-prefs-server | Two Chrome instances with separate temp profiles on one server. In A: Dark, Compact, Show closed, Activity rail off, burn-up off, Display group by priority. B reloaded shows all of them (`data-theme=dark`, compact cards, grouped by P0/P1/P2, Show closed ticked, rail hidden, burn-up folded) and its Settings > Board has the same switches. B then turns Show closed off, the rail on and density back to Comfortable; A reloaded shows that. Theme: per device with a shared default, as designed: B (no pick of its own) followed A's Dark; B's Light pick does not change A (A has its own pick); a third fresh profile opens in Light (the latest pick). localStorage: the spy saw calls only from `/prefs.js` and `/theme.js` on `/`, `/settings/board`, `/triage`, `/squads`, `/settings/models` after opening a sheet, the command menu and the theme switch, in both browsers; keys left: `pm-prefs`, `pm-theme`, and prefs.js's first-paint caches `pm-local-board:display` and `pm-local-board:views`. Migration: a profile with the Sprint 9 keys (`pm-local-board:show-closed`, `:burnup`, `:activity-rail`) saves them as prefs on first load and drops the old keys | PASS | |
| transcripts-plain-logs | Finished codex run (plain `transcript.log` + `exit.json`): Output blocks split on blank lines, ANSI colours stripped, the `\r` progress bar keeps its last state ("Progress: 100%"), the OpenAI key shows as `[masked]` (page and API), last item "Exit (failed) Exited with status 1"; header says "3 output blocks"; API `counts.output` > 0, nothing skipped. Running command-runner log: lines appended while the viewer is open appear (new Output blocks, none shown twice), twice. Mixed log: the plain banner and stderr lines are Output blocks between the parsed System / Agent / Tool rows, secrets masked; a plain line and a JSON line appended while open both appear. Transcript button on all three cards. Viewer at 390/1024/1440 light and dark: no layout problem | PASS | |

## Re-tested bugs

| Bug | Check | Result |
|---|---|---|
| qa-bug-settings-board-no-density | Settings > Board has Card density (Comfortable / Compact), Show closed, Activity rail, burn-up; clicking Compact and Show closed sends `PUT /api/prefs` (network log) and the prefs are in the DB; no "Kept in this browser" text (only the theme is per device, as the page says). Also `test_board_pages.py::test_board_section_has_density` | FIXED |
| qa-bug-squad-strip-sprint-name-390 | `/squad/web` at 390 light and dark: `#sprint-name` shows at least half its text (was "B.."). Also `test_squad_strip_sprint_name_readable_390` | FIXED |
| detail-sheet-logs-a-404-console-error-for-every | Opening a task without runs (`qa-no-runs`) at 1440 and 390: no request to `/api/transcript/demo/qa-no-runs`, no 4xx response, no console error. Edge: a task with a run but no transcript (`qa-comments`): no 4xx, no console error | FIXED |

## Pages x width x theme

Checks per row: no sideways scroll, nothing off-screen, no clipped text, no
overlapping siblings in toolbars, header on one row at 1024 and up, no page
errors; screenshots looked at. The Sprint 9 pages come from the full
`test_board_pages.py` run (`TestPageMatrix`); Settings > Board, the QA row
and the plain-log viewer from `test_board_pages_s10.py`.

| Page | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board `/` | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings `/settings` (with the QA row) | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Board `/settings/board` | PASS | PASS | PASS | PASS | PASS | PASS |
| Models `/settings/models` | PASS | PASS | PASS | PASS | PASS | PASS |
| Plugins `/settings/plugins` | PASS | PASS | PASS | PASS | PASS | PASS |
| Triage `/triage` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squads `/squads` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squad `/squad/web` | PASS | PASS | PASS | PASS | PASS | PASS |
| Transcript viewer, plain log | PASS | PASS | PASS | PASS | PASS | PASS |

## Accessibility

| Check | Result | Bug |
|---|---|---|
| Keyboard Tab order on `/settings/board`: header, Settings nav, Theme (System, Light, Dark), Card density (Comfortable, Compact), Show closed sprints, Activity rail, burn-up graph, in page order; after the last control Tab wraps to the skip link. On `/settings` the QA switch comes right after Test command. Every stop named, with a visible focus ring, never `<body>`. Sprint 9's walks on `/`, `/settings`, `/triage`, `/squads` pass too | PASS | |
| Keyboard use: Space ticks and unticks Show closed (pref saved each time); Enter and Space press the density buttons (`aria-pressed`) | PASS | |
| Escape closes the plain-log transcript viewer, the Display popover (focus back on Display) and the detail sheet of a task without runs (focus back on its card title); Sprint 9's Escape checks (sheet, command menu, New task) pass | PASS | |
| `Accessibility.getFullAXTree`: no unnamed interactive node on `/settings/board`, `/settings` and the open plain-log viewer (`dialog`); checkboxes named "Show closed sprints", "Show the Activity rail on wide screens", "Show the burn-up graph", "QA at sprint end"; groups "Theme" and "Card density"; Comfortable / Compact expose a pressed state; Sprint 9's pass over every page and the sheet passes | PASS | |
| `scripts/contrast_check.py`: 572 pairs (286 light, 286 dark), 0 under the threshold | PASS | |

## Bugs filed

| Slug | Priority | What |
|---|---|---|
| qa-bug-auto-refresh-idle-blocked-by-sprint-combo | P0 | An idle board never reloads itself after `pm serve` restarts with a new build (board-auto-refresh's done definition); it only shows "A new version of the board is ready. Reload". `window.pmBoardRefresh.safeReason()` is `"typed"` on an idle board: stale.js compares visible text inputs with their DOMContentLoaded values, and the Sprint combobox input `#sprint-combo` (sprint-combobox, 899f8dd) is filled with "Board polish (active)" after that. P0 only because a delivered done definition no longer holds; the Reload button works. Screenshot: `docs/qa/shots/sprint-10/pages/auto-refresh-idle-no-reload-1440-light.png`. Tests: `test_board_pages.py::TestBoardAutoRefresh::test_idle_reload_keeps_url`, `test_board_pages_s10.py::TestAutoRefreshIdle::test_idle_board_is_safe_to_reload` (expectedFailure) |
| qa-bug-reload-button-inert-under-sheet | P0 | With the detail sheet open (modal), the "A new version of the board is ready. Reload" note is in the inert page under it: `elementFromPoint` at the button is `DIALOG#detail`, a click closes the sheet and nothing reloads. board-auto-refresh asks for a one-click Reload button in exactly that case. Screenshot: `docs/qa/shots/sprint-10/pages/auto-refresh-reload-under-sheet-1440-light.png`. Test: `test_board_pages.py::TestBoardAutoRefresh::test_reload_button_works_with_sheet_open` (expectedFailure); diagnostic `python3 scripts/qa/s10_refresh_debug.py --sheet` |

## Notes for the next run

- CDP events (network, console) are read only while a call waits for its
  reply; read the request/error lists after a call (`pump()` in the s10
  tests), or a check can pass on an empty list.
- The harness's `key("Enter")` sends a rawKeyDown with no text, so Chrome
  does not click a focused button; the s10 tests use `press_enter()`.
- Screenshots: the two bug shots and one representative set (Settings >
  Board 1440 light and 390 dark, the QA switch on, the plain / live / mixed
  transcript viewer, browser B after A's choices, the board with the rail
  off, `/squad/web` at 390 dark) are in `docs/qa/shots/sprint-10/pages/`
  (`python3 scripts/qa/s10_copy_shots.py` copies them); the full set is
  written to `<tmp>/pm-qa-s10-pages/tests/` and `<tmp>/pm-qa-s9-pages/tests/`.
- `tests/qa/README.md` doesn't list `test_board_pages_s10.py` or the new
  `scripts/qa/s10_*.py` helpers yet (outside this task's files).
