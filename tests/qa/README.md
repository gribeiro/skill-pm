# QA regression suite

The QA squad's own tests (scope: `tests/qa/**`, `scripts/qa/**`,
`docs/qa/**`). They check delivered done definitions end to end, against
throwaway data only: every test sets its own `PM_DB`, `PM_HOME`, `HOME` and
`PM_SECRETS=file` in a temp dir and serves the board on a free port. They
never open the real DB (`~/.claude/pm/pm.db`), the Keychain or the live
board on port 8765, and never call a model (the request assistant is
`tests/fake_assistant.py` or a missing binary).

## Running

From the repo root:

```sh
python3 -m unittest discover -s tests/qa -t .            # everything, ~40 min
python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint9.py   # one file
python3 -m unittest discover -s tests/qa -t . -k test_logo              # by name
python3 -m unittest discover -s tests/qa -t . -p test_board_s10.py -k ManualOrderDrag  # one class
```

Each module on its own (times from Sprint 10 QA, on a shared machine):

| Module | Command (`-p`) | Needs | Time |
| --- | --- | --- | --- |
| `test_cli_sprint9.py` | `-p test_cli_sprint9.py` | git, python3 | ~9 min |
| `test_cli_sprint10.py` | `-p test_cli_sprint10.py` | git, python3, node (runs board JS on API data) | ~9 min |
| `test_board_core.py` | `-p test_board_core.py` | Chrome | ~3 min |
| `test_board_s10.py` | `-p test_board_s10.py` | Chrome | ~5 min |
| `test_board_pages.py` | `-p test_board_pages.py` | Chrome | ~6.5 min |
| `test_board_pages_s10.py` | `-p 'test_board_pages_s10.py'` | Chrome | ~5 min |

- `-t .` matters: the modules are imported as `tests.qa.*`.
- The browser modules (`test_board_core.py`, `test_board_pages.py`,
  `test_board_s10.py`, `test_board_pages_s10.py`) need Google Chrome or
  Chromium (found the way `scripts/board_shots.py` finds it) and **skip**
  without it. The CLI modules need only git and python3 (plus node for a
  few `test_cli_sprint10.py` checks).
- Run the browser modules one at a time: run alongside other heavy suites
  they can hit "page did not finish rendering in 20s".
- These are **not part of the default `scripts/check.sh`** / `pm test`:
  `scripts/run_tests.py` (parallel and, since repo-leftovers-4, `--serial`
  too) only collects `tests/test*.py`. `scripts/run_tests.py --qa` (or
  `CHECK_QA=1 scripts/check.sh`) adds the `tests/qa` modules.
- `@unittest.expectedFailure` marks an open bug; the comment names its
  slug. A fixed bug shows up as an "unexpected success", which fails the
  run: remove the marker, leave a comment naming the bug and the fix
  commit, and say so in the sprint's QA report.

## Files

| File | Covers |
| --- | --- |
| `test_cli_sprint9.py` | Sprint 9 CLI and API done definitions (one class per task: storage, merge train, plugins kernel/CLI/hooks/trust/example/built-ins, labels, triage, relations, templates, auto-archive, sprint updates, model registry, worker runner, QA on sprint close, merge off main, project rename, feed prefs, squad liveness). Runs the worktree's `bin/pm` in subprocesses in temp git repos; API checks start their own `pm serve --port 0`. Report: `docs/qa/sprint-9/cli.md`. |
| `test_board_core.py` | Sprint 9 board core in headless Chrome: closed sprints, command menu, quick edits and undo, burn-up, new task, Ask the PM, labels, display options, saved views, inbox, bulk edit, relations, the design tasks (header, cards, sheet, strips, phone, touch header, sweep), the logo. Report: `docs/qa/sprint-9/board-core.md`. |
| `test_board_pages.py` | Sprint 9 board pages in headless Chrome: Settings, Models form, Plugins (with a sample plugin), Triage, comments, git links, transcripts, templates, sprint updates, auto-archive, auto-refresh, Squads pages, and accessibility (Tab order, Escape, AX tree names/roles, contrast). Report: `docs/qa/sprint-9/board-pages.md`. |
| `test_cli_sprint10.py` | Sprint 10 CLI and API: lead-foreground-workers, squad-no-budget, merge-lock-per-target, cli-leftovers-3, board-prefs-server (API), settings-gaps (QA route), inbox-important-only (API/CLI), feed-noise-2 (runs the board's feed.js / sprint.js in Node on real API data), the Sprint 9 relation bugs, dropped connections in `pm serve`, the serial test plan. Builds on `S9Case` from `test_cli_sprint9.py`. Report: `docs/qa/sprint-10/cli.md`. |
| `test_board_s10.py` | Sprint 10 board core in headless Chrome: real drag and drop for manual order (`Board.drag`), keyboard and phone Move menu, the Sprint combobox (36 sprints), the Inbox sections and roll-ups, one feed row per edit, scrolling to the bottom (phone expectedFailures), header icons, board-leftovers-3 items. Report: `docs/qa/sprint-10/board-core.md`. |
| `test_board_pages_s10.py` | Sprint 10 pages in headless Chrome: Settings > Board and the QA switch (vs the CLI twin), prefs in two browser profiles (separate `--user-data-dir`) with a localStorage spy and the Sprint 9 key migration, plain-log transcripts (finished, live, mixed), the idle auto-refresh, the matrix and accessibility of the new surfaces. Report: `docs/qa/sprint-10/board-pages.md`. |

## Harness and helper scripts (`scripts/qa/`)

| Script | What it does |
| --- | --- |
| `board_qa.py` | Seeds a realistic temp DB, serves it with `pmtool.server.BoardServer`, drives Chrome over CDP (keys, mouse, touch, themes, widths). `python3 scripts/qa/board_qa.py sweep --out DIR` shoots 14 surfaces at 390/1024/1440 in light and dark and checks overflow, header rows, overlaps and contrast. |
| `board_pages_qa.py` | Same idea for the pages: temp DB, git repo, transcripts, a sample plugin. `python3 scripts/qa/board_pages_qa.py --out DIR` shoots every page at the three widths and both themes and writes `results.json`. |
| `s9_probe.py` | Runs the worktree's `bin/pm` against a throwaway DB for ad-hoc probing (`DB CWD pm-args...` or `--script DB CWD FILE`); refuses the real DB. |
| `s9_cli_defs.py` | Prints done definitions (`pm task show SLUG --json`, read-only). |
| `s9_sprint_tasks.py` | Prints a sprint's delivered tasks (`retro.done`) with titles: `python3 scripts/qa/s9_sprint_tasks.py "Sprint 9"` (`--defs` adds done definitions). Use it so the report has one row per delivered task. |
| `s9_bugs.py` | Lists tasks labelled `qa` + `bug` and all triage items (read-only), for the report's bug list. |
| `board_qa.py` (Sprint 10 additions) | `EventCDP` keeps CDP events (e.g. `Input.dragIntercepted`); `Board.drag(src, to, end="drop"\|"escape")` makes a real HTML5 drag: mouse pressed on the grip and moved with the button held, `Input.setInterceptDrags` hands the drag back, the rest is replayed with `Input.dispatchDragEvent` carrying Chrome's own drag data; `seed_s10` (36 sprints, merges, a QA bug, comments); `lane_ids`, `db_order`, `card_point`, `set_order`. |
| `board_pages_qa.py` (Sprint 10 additions) | `seed_s10` (QA-switch projects, plain/live/mixed transcript logs, a task with no runs), `Browser` (a second Chrome profile on the same server), a localStorage spy, network logging; sets the last project with `PUT /api/prefs` (`board.last-project`). |
| `s10_core_shots.py` | `python3 scripts/qa/s10_core_shots.py OUTDIR`: Sprint 10 board-core screenshots (drag held, combobox, Inbox, phone bottom, bulk confirm, Filters disclosure) at 390/1024/1440, light and dark. |
| `s10_probe_drag.py` | `python3 scripts/qa/s10_probe_drag.py [OUTDIR]`: prints the page's drag events for a mouse drag and a touch long-press (shows why touch drag can't be driven headless). |
| `s10_probe_misc.py` | `python3 scripts/qa/s10_probe_misc.py OUTDIR WHAT...` with WHAT in `detail-sprint`, `bulk-confirm`, `multi-drag`, `phone-bottom`: one-off probes with screenshots. |
| `s10_refresh_debug.py` | `python3 scripts/qa/s10_refresh_debug.py [SHOT_DIR]` (`--sheet` for the Reload-under-the-sheet case): the auto-refresh diagnostic (prints `pmBoardRefresh.safeReason()` and what blocks an idle reload). |
| `s10_copy_shots.py` | `python3 scripts/qa/s10_copy_shots.py [SRC_DIR]`: copies the representative pages screenshots into `docs/qa/shots/sprint-10/pages/`. |

The `s9_*` helpers take a sprint or slugs as arguments and work for later
sprints too (`python3 scripts/qa/s9_sprint_tasks.py "Sprint 10"`).
