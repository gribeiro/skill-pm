"""``ps`` that can't read a process's arguments is no answer
(flaky-insights-rights-refused).

On a loaded macOS machine ``ps -o command= -p PID`` now and then prints
only the process name in parentheses (``(Python)``) for a live process
whose arguments it could not read at that moment. A pm command the
Insights analyst ran (``pm insights show``, which settles the runs) read
that as "the run's wrapper is gone" and failed the running run as lost
("its process ended without finishing"), so
test_insights_run.TestRights failed with 'failed' != 'done' about one
run in fifteen under load. Such an answer now counts as "couldn't
check", like a ``ps`` that timed out: the next read checks again.
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import assistant
from pmtool import squad_runtime as sr

REAL_RUN = subprocess.run


def fake_ps(out, rc=0):
    """``subprocess.run`` answering a ``ps`` call with ``out``."""
    def run(argv, *a, **kw):
        if argv and argv[0] == "ps":
            return subprocess.CompletedProcess(argv, rc, stdout=out)
        return REAL_RUN(argv, *a, **kw)
    return run


class PsArgsUnread(unittest.TestCase):
    def test_what_counts_as_unread(self):
        for cmd in ("(Python)", "(Google Chrome He)", "(sleep)"):
            self.assertTrue(sr.args_unread(cmd), cmd)
        for cmd in ("python3 -I /x/pmtool/worker_wrap.py a - -- claude",
                    "()", "(a) (b)", "sleep (1)", "(x", "x)",
                    "<defunct>", "(Python) -c pass"):
            self.assertFalse(sr.args_unread(cmd), cmd)

    def test_ps_command_unread_is_unknown(self):
        with mock.patch("subprocess.run", fake_ps("(Python)\n")):
            self.assertEqual(sr.ps_command(os.getpid()), ("unknown", None))
            self.assertIsNone(sr.cmdline(os.getpid()))
        with mock.patch("subprocess.run", fake_ps("python3 x.py\n")):
            self.assertEqual(sr.ps_command(os.getpid()),
                             ("ok", "python3 x.py"))
        with mock.patch("subprocess.run", fake_ps("", rc=1)):
            self.assertEqual(sr.ps_command(os.getpid()), ("gone", None))

    def test_ps_commands_unread_is_unknown(self):
        out = "  11 (Python)\n  12 python3 -I worker_wrap.py\n"
        with mock.patch("subprocess.run", fake_ps(out)):
            self.assertEqual(sr.ps_commands([11, 12, 13]), {
                11: ("unknown", None),
                12: ("ok", "python3 -I worker_wrap.py"),
                13: ("gone", None)})

    def test_a_live_wrapper_is_not_taken_for_gone(self):
        # A live process that is not this process's child, as the
        # wrapper is for the analyst's own pm commands.
        p = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(30)"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        run = {"pid": p.pid, "exit_file": os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "no-such.exit.json")}
        with mock.patch("subprocess.run", fake_ps("(Python)\n")):
            self.assertTrue(assistant._wrapper_alive(p.pid))
            self.assertTrue(assistant._running(dict(run)))
        # Arguments read and not a wrapper: pid reuse, still gone.
        with mock.patch("subprocess.run", fake_ps("python3 -c sleep\n")):
            self.assertFalse(assistant._wrapper_alive(p.pid))


if __name__ == "__main__":
    unittest.main()
