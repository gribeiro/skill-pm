"""A machine sleep seen from inside a process, for tests (tests/clock_jump.py).

Python imports this module at start when this folder is on PYTHONPATH.
When PM_CLOCK_SKEW_FILE is set, time.time() then returns the real time
plus the seconds in that file (0 while it is missing or unreadable), read
at every call. Writing 900 into it makes every such process's wall clock
jump 15 minutes at once while time.monotonic() goes on as before: what
macOS processes see when the machine sleeps for 15 minutes (kb
machine-sleep-jumps-the-wall-clock).
"""
import os
import time

_FILE = os.environ.get("PM_CLOCK_SKEW_FILE")
if _FILE:
    _real = time.time

    def _skewed(_real=_real, _file=_FILE):
        try:
            with open(_file) as fh:
                return _real() + float(fh.read() or 0)
        except (OSError, ValueError):
            return _real()
    time.time = _skewed
