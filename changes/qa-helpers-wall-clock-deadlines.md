section: Fixed
- A machine sleep no longer ends a QA helper early: `scripts/qa/proc_guard.py`'s watchdog (`watch()`,
  `popen()`) and its CPU burners (`Burners`) now get their limit in seconds and count it on the monotonic
  clock from their own start, instead of an epoch time compared with `time.time()`, which jumps about
  15 minutes on waking. `scripts/proc_watch.py` had the same bug. New test:
  `tests/test_helpers_end_with_their_test.py` `QaGuardSurvivesASleep`.
- The QA squad's waits count on the monotonic clock: `scripts/qa/s18_nudges_lib.py` (the fake lead's
  file wait, `Waiter.wait_exit`), `scripts/qa/s14_hosts_lib.py` (the terminal run's timeout),
  `tests/qa/test_board_core.py`, and the same simple deadline loops in `s15_standalone_lib.py`,
  `s15_cli_lib.py`, `s15_migrate_kill.py`, `s19_home_lib.py`, `s18_tidy_squads_probe.py`,
  `test_board_s10.py`, `test_board_s11.py`, `test_board_s12.py`, `test_board_s18.py`,
  `test_board_s19.py`, `test_cli_sprint9.py` and `test_cli_sprint12.py`'s hung server. Timestamps
  compared with stored data stay on the wall clock.
