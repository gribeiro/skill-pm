# QA helper processes that outlive a killed test (Sprint 20)

Task: `qa-test-under-load-leaves-cpu-burners` (P0). Kb entry:
`orphaned-test-processes-burn-the-machine`.

## What happened

`tests/qa/test_cli_sprint12.py` `FlakyServeStale.test_under_load` started
one `python -c "while True: pass"` per CPU with `subprocess.Popen` and
stopped them only in `addCleanup`. A run killed before its cleanup ran (a
unit timeout in `scripts/run_tests.py`, a stopped check, Ctrl-C at the wrong
moment) left ten burners with parent pid 1 at full CPU for 9.5 hours.
`scripts/qa/s15_cli_lib.py` `CpuLoad` also defaulted to one burner per CPU
(it had a deadline, but no parent check).

## The fix

New `scripts/qa/proc_guard.py`:

- `Burners(n, seconds, token)`: 2 to 4 burners whatever `n` is (never
  one per CPU). Each loops only while `os.getppid()` is still the pid that
  started it AND `time.time()` is before its deadline. Each runs in its own
  session (process group), which `stop()` kills. A module `atexit` kills
  every group still registered. Each burner has a random token in its argv,
  so tests find it in the process list by token, never by name.
- `popen(argv, ...)` and `watch(pid)`: for helpers whose code is not QA's
  (`pm serve`, headless Chrome, `BoardServer` copies). The helper runs in
  its own session. A watchdog process, in its own session too so that
  killing the test's group does not take it down, checks every 0.5 s that
  its parent is still the test process. When the test process is gone, or
  the deadline (30 min) has passed, it sends SIGTERM to the helper's whole
  group, then SIGKILL 2 s later. It exits by itself once the group is gone.
- `process_list()` / `pids_with(token)`: read `/bin/ps -axww`.

`test_under_load` now runs `under_load()`: 3 burners with a 300 s
deadline. `CpuLoad` is now a `Burners` (default 3, capped at 4).

## The proof

`tests/qa/test_no_orphans_s20.py`:

- `KilledMidLoad.test_sigkill_mid_load_leaves_no_burner`: a child Python
  runs the load part of `test_under_load` (the same `under_load()`) and
  prints the burner pids. The test sees the burners by their token, sends
  SIGKILL to the child, and asserts that within 5 s no process has the
  token. Negative control, not committed: with the parent check removed
  from the burner code, the test fails ("burners alive 5.3 s after the test
  process was SIGKILLed: [3 pids]"). Its cleanup then killed them.
- `KilledMidLoad.test_sigkill_leaves_no_watched_helper`: a helper started
  through `proc_guard.popen` that ignores SIGTERM and has a child of its
  own. After a SIGKILL of the test process, both are gone within 5 s.
- `NoBurnerPerCpu`: no `cpu_count(` anywhere in `tests/qa` or `scripts/qa`.
  `Burners` clamps to 2..4, `CpuLoad()` gives 3, and a burner ends at its
  deadline.

## Every helper checked (tests/qa, scripts/qa)

Long-lived helpers that depended on cleanup alone, and what changed:

| Where | What it starts | Change |
|---|---|---|
| tests/qa/test_cli_sprint12.py `test_under_load` | one `while True` burner per CPU | `under_load()`: 3 `Burners`, parent check + 300 s deadline, own groups, atexit |
| scripts/qa/s15_cli_lib.py `CpuLoad` (used by test_cli_s15, test_nudges_s18) | one burner per CPU, 60-120 s deadline | subclass of `Burners`: 3 by default, max 4, plus the parent check |
| tests/qa/test_cli_sprint12.py `HUNG_SERVER` | fake `pm serve`, `while True: accept()` | loops only while its parent is the test and for at most 300 s (0.5 s accept timeout) |
| tests/qa/test_cli_sprint9.py `ServerMixin.serve` (sprint 9-12 API tests) | `pm serve --port 0` | `proc_guard.popen` (watched) |
| tests/qa/test_cli_sprint10.py `BoardServerDroppedConnections.start` | `pm serve` / control `serve_forever` server | `proc_guard.popen` |
| scripts/qa/s11_secrets_lib.py `World.serve` | `pm serve --port 0` | `proc_guard.popen` |
| scripts/qa/s12_security_lib.py `Server` | `pm serve --port 0` | `proc_guard.popen` |
| scripts/qa/s16_kb_lib.py `serve` | `pm serve --port 0` | `proc_guard.popen` |
| scripts/qa/s18_nudges_lib.py `serve` | `pm serve --port 0` | `proc_guard.popen` |
| scripts/qa/s18_roadmap_lib.py `serve` | `pm serve --port 0` | `proc_guard.popen` |
| scripts/qa/s15_standalone_lib.py `popen` (serve at test_standalone_s15 :524, :559) | `pm ...` incl. `pm serve` | `proc_guard.popen` |
| scripts/qa/s18_guard_lib.py `popen` (serve at test_guard_server_s18 :237) | `pm worktree serve` (own session already) | `proc_guard.watch` |
| scripts/qa/board_pages_qa.py `CopyServer.start` | `BoardServer.serve_forever` copy (own session) | `proc_guard.watch` |
| scripts/qa/s18_board_lib.py `OldBoard.start` | old `BoardServer` (own session + atexit) | `proc_guard.watch` (atexit does not run on SIGKILL) |
| scripts/qa/board_pages_qa.py `Harness._open_chrome` (and `Browser`, s14 harness, test_security_s11 `BoardInChrome`) | headless Chrome | `proc_guard.watch(chrome.proc.pid)` |
| scripts/qa/s15_board_lib.py `Harness._open_chrome` (s15/s18 board harnesses, test_board_themes_s15) | headless Chrome | `proc_guard.watch` |
| scripts/qa/board_qa.py `Board` (and s16_kb_lib `KBBoard`) | headless Chrome | `proc_guard.watch` |
| tests/qa/test_board_scroll_bottom.py `setUpModule` | headless Chrome | `proc_guard.watch` |

Checked and left as they are (bounded, or run to completion):

- tests/qa/test_cli_sprint10.py `RUNNER` (:492): runner and grandchild
  `sleep(90)`: bounded at 90 s. The fake lead `QA_LEAD_MODE=sleep`: 120 s.
  The gate loop (:308): 1200 x 0.05 s.
- tests/qa/test_cli_sprint10.py `S10Case.popen` (merges, integrate): short
  pm commands that the test waits for.
- scripts/qa/s18_nudges_lib.py fake lead: each step waits at most 60 s or
  for the plan's `sleep`. `RequestWait` (:458) is `pm request wait
  --timeout`, which watches its own parent (pmtool/request_wait.py).
- scripts/qa/s15_cli_lib.py `race`, scripts/qa/s18_nudges_lib.py `race`,
  tests/qa/test_nudges_s18.py :248, :274, tests/qa/test_roadmap_s18.py
  :736, scripts/qa/s14_hosts_lib.py :106: short pm commands, waited with a
  timeout.
- `dead_pid()` helpers (s15_cli_lib :212, test_standalone_s15 :1137): run
  `pass`.
- The other `while True` loops in tests/qa and scripts/qa (test_board_core,
  test_board_s10/s11/s12, test_guard_server_s18 :1113, board_qa,
  s11_secrets_lib, s12_security_lib, s18_guard_lib, s18_nudges_lib) run
  inside the test process with timeouts. None of them is a child process.
- Detached servers and leads that pm starts itself (`pm serve --ensure`,
  `pm squad launch` in test_cli_sprint9/10/12, test_guard_server_s18,
  test_standalone_s15, test_security_s12, test_kb_s16, test_nudges_s18,
  test_cli_s15). QA does not start these with Popen. A server ends at the
  product's own deadline, `PM_SERVE_MAX_S=3600`, which tests/__init__.py
  sets for any env built from `os.environ`. That still allows up to an
  hour of an idle server after a SIGKILL. Not changed here.

## Product tests (tests/*.py, listed, not changed)

Filed as triage #231. These depend on cleanup alone:

- Headless Chrome through `board_shots.Chrome`, which runs in its own
  session and is stopped only by addClassCleanup or atexit. A later Chrome
  start sweeps it up. Started at tests/test_board_leftovers_3.py:165 (the
  shared `Browser`), test_board_display.py:395, test_board_prefs.py:465,
  test_board_settings.py:244, test_lan.py:750,
  test_serve_self_restart.py:479, test_squads_list_board_on_top.py:252 and
  test_squads_list_rows.py:319.
- Fake agents in hang mode, each a `while True` loop:
  - tests/fake_assistant.py:141, started via test_request_assistant.py
    :399, :418 and :451
  - tests/fake_analyst.py :125 and :194, started via test_insights_run.py
    :426, :442 and :642, and test_insights_ask.py :262, :365, :380 and
    :595
  - tests/fake_owner.py:90, started via test_roadmap_run.py:442
- `pm serve --ensure` with the deadline variables stripped:
  test_serve_lifeline.py :151 and :168.
- A multiprocessing poller that loops until `stop.set()`: db_procs.py:151
  (started at :200, used by test_db_contention.py:36).

These are bounded but long:

- Foreground `pm serve`, capped at 1 h: test_home_guards.py:62 and
  test_serve_self_restart.py:333 (with :188).
- `sleep 600`: test_pm_presence.py :94, :419 and :421, and the stub Chrome
  in test_chrome_cleanup.py.

## Tests run (machine load over 100, targeted only)

- `scripts/run_tests.py qa.test_no_orphans_s20`: 5 OK. After the SIGKILL,
  the burners were gone in about 0.5 s and the watched helper in about
  3 s.
- Negative control, not committed: with the burner's `getppid` check
  removed, the test fails with 3 burners still alive 5.3 s after the kill.
- `scripts/run_tests.py qa.test_cli_sprint12`: 41 tests.
  `FlakyServeStale.test_under_load` passes (3 burners, 22 s), and
  `ServeEnsureAndToken.test_status_on_a_hung_server_is_quick` passes. Two
  tests fail on pins that main changed on purpose, unrelated to this task
  (left for a QA tidy):
  - `InsightsMilestonesLeftovers.test_readme_settings_sections` expects
    "seven sections"; the README now lists nine (Network and Updates were
    added).
  - `ServeEnsureAndToken.test_ensure_status_stop_and_the_token`:
    `pm serve --status` now adds a line, "not reachable from your network
    (loopback only)".
- `qa.test_cli_sprint9.StorageFoundations`, `qa.test_cli_sprint9.TaskLabels`
  and `qa.test_cli_sprint10.BoardServerDroppedConnections`: OK.
- One class per changed lib, 31 tests, all OK:
  - `qa.test_kb_s16.TestBoardAPI`
  - `qa.test_roadmap_s18.TestBoardAPI`
  - `qa.test_security_s12.TokenShape`
  - `qa.test_standalone_s15.HomeRaces`
  - `qa.test_guard_server_s18.CommandsFromACopy`
  - `qa.test_nudges_s18.Rights`
  - `qa.test_cli_s15.RunAndRequestRaces`
- Chrome classes were not run (the browser tests need
  `PM_BROWSER_TESTS=1` and are not part of this targeted run). Every
  changed lib imports cleanly.
- A process list after the runs showed no process with a `qa-burner`,
  `qa-watch` or `qa-s20` token, and nothing from this worktree or its temp
  folders.
