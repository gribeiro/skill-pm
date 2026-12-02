section: Fixed
- A machine sleep no longer passes a test helper's watchdog deadline: `scripts/proc_watch.py` now counts
  `--deadline-s` seconds on the monotonic clock from its own start, instead of an epoch time that jumps on
  waking. On 2026-12-02 that jump stopped `tests/test_check_stops_cleanly.py`'s fake check before its
  tests started ("the fake tests did not start within 90 s", "left a helper process running").
- `tests/test_check_stops_cleanly.py` no longer depends on a wall-clock window: no `CHECK_MAX_S`
  backstop in its runs (bash's `SECONDS` counts a sleep), and the `timeout` test rings `timeout`'s timer
  with SIGALRM once the fake tests run instead of waiting 30 s. `CheckStops` takes about 5 s instead
  of 43 s and calls `ps` about 40 times instead of 140.
