- The PM reads board requests within minutes, also while it waits on long
  workers: `pm request wait [--timeout SECONDS] [--interval SECONDS]
  [--parent-pid PID]` blocks until something waits on the PM (exit 0 with
  `needs_pm`, at once if something already waits), the timeout passes (1;
  default 30 minutes, never more than an hour) or the session that started
  it is gone (3); `--timeout 0` checks once. It reads only and checks with
  `PRAGMA data_version` between full checks. The /pm skill leaves it
  running in the background whenever it waits on workers, so its exit wakes
  the session, and acks each request at once (`pmtool/request_wait.py`).
- `pm status`, `pm next`, `pm review`, `pm merge` and `pm run finish` lead
  with what waits on the PM: a first line "Waiting on the PM, handle first:
  ..." and a top-level `needs_pm` field in `--json` (absent when nothing
  waits), for the user and the PM session only (`pmtool/needs_pm.py`).
- The request texts on the board say when the PM reads a request: "within
  a few minutes while a PM session is running" instead of "on its next
  check". Nothing reads a request while no PM session runs.
