"""Jump the wall clock in test processes, as a machine sleep does.

On a Mac with its lid closed the machine sleeps for minutes at a time
while tests run: every process is frozen, time.monotonic() stops, and on
wake time.time() has jumped (kb machine-sleep-jumps-the-wall-clock). A
window measured in wall-clock time then looks passed although the
processes did nothing meanwhile.

Usage: ``clock = ClockJump(tmpdir)``; start a subprocess with
``env=clock.env()`` (its time.time() follows the skew file, through
``tests/clock_jump_site/sitecustomize.py``), call ``clock.patch(self)`` to
give this process the same clock, and ``clock.jump(900)`` for a
15-minute sleep: every such process sees the jump at its next call.
"""

import os
import subprocess
import time
from unittest import mock

SITE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "clock_jump_site")
ENV = "PM_CLOCK_SKEW_FILE"


class ClockJump:
    def __init__(self, folder):
        self.path = os.path.join(folder, "clock-skew")

    def env(self, base=None):
        """``base`` (default os.environ) with the skewed clock for a new
        Python process."""
        env = dict(os.environ if base is None else base)
        env["PYTHONPATH"] = os.pathsep.join(
            p for p in (SITE, env.get("PYTHONPATH")) if p)
        env[ENV] = self.path
        return env

    def popen(self, cmd, _real=subprocess.Popen, **kw):
        """``subprocess.Popen`` with ``env=self.env(env)``, also for a
        ``python -I`` command (isolated mode ignores PYTHONPATH, so ``-I``
        is dropped): patch it in where scripts/proc_watch.py starts its
        watchdog to put the watchdog on this clock."""
        kw["env"] = self.env(kw.get("env"))
        return _real([c for c in cmd if c != "-I"], **kw)

    def jump(self, seconds):
        """Every process on this clock sees time.time() ``seconds`` later
        than real time from its next call (a sleep that just ended)."""
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            f.write(str(float(seconds)))
        os.replace(tmp, self.path)

    def time(self, _real=time.time):
        try:
            with open(self.path) as f:
                return _real() + float(f.read() or 0)
        except (OSError, ValueError):
            return _real()

    def patch(self, case):
        """This process's time.time() follows the skew file until the end
        of test ``case``."""
        p = mock.patch("time.time", self.time)
        p.start()
        case.addCleanup(p.stop)
