"""QA helper processes cannot outlive a killed test run
(qa-test-under-load-leaves-cpu-burners, Sprint 20).

On 2026-11-29 a killed run of test_cli_sprint12's test_under_load left ten
``while True: pass`` burners, one per CPU, at full CPU for 9.5 hours: they
were stopped only in addCleanup, which never ran. These tests start the
load part of test_under_load (and a watched helper) in a child Python,
SIGKILL that child mid-load, and read the process list: nothing with the
run's random token may remain after 5 seconds. Processes are found by that
token in their argv, never by name.

Report: docs/qa/sprint-20/cpu-burners.md.

Run from the repo root:
    python3 scripts/run_tests.py qa.test_no_orphans_s20
"""

import os
import re
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from tests.qa.test_cli_sprint9 import ROOT, proc_guard

GRACE_S = 5.0

# The child: the load part of FlakyServeStale.test_under_load (the very
# function it calls), then a long wait in place of the product tests.
LOAD_CHILD = r"""
import os, sys, time
sys.path.insert(0, %(root)r)
from tests.qa.test_cli_sprint12 import under_load
b = under_load(os.environ["QA_BURN_TOKEN"]).start()
print(" ".join(str(p) for p in b.pids), flush=True)
time.sleep(120)
"""

# The child: a long-lived helper started through proc_guard.popen (as the
# QA pm serve helpers are), which ignores SIGTERM and has no deadline of
# its own; plus a grandchild in its group.
WATCH_CHILD = r"""
import os, subprocess, sys, time
sys.path.insert(0, os.path.join(%(root)r, "scripts", "qa"))
import proc_guard
token = os.environ["QA_WATCH_TOKEN"]
code = ("import signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)', sys.argv[1]])\n"
        "time.sleep(600)\n")
p = proc_guard.popen([sys.executable, "-c", code, token],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
print(p.pid, flush=True)
time.sleep(120)
"""


class KilledMidLoad(unittest.TestCase):

    def start_child(self, code, env_name):
        token = proc_guard.new_token("qa-s20-orphan")
        env = dict(os.environ)
        env[env_name] = token
        child = proc_guard.popen(
            [sys.executable, "-c", code % {"root": ROOT}], cwd=ROOT, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)

        def cleanup():
            # Safety net only (the assertions are made before this): kill
            # what this test started, by the pids it recorded or found.
            proc_guard.kill_group(child.pid)
            _state, rows = proc_guard.process_snapshot()
            for pid, _ppid, command in rows:
                if token not in command or pid == os.getpid():
                    continue
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            child.wait(10)
            child.stdout.close()
        self.addCleanup(cleanup)
        return child, token

    def wait_gone(self, token):
        """Pids still holding ``token`` after up to GRACE_S seconds."""
        end = time.monotonic() + GRACE_S
        left = proc_guard.pids_with(token)
        while left and time.monotonic() < end:
            time.sleep(0.25)
            left = proc_guard.pids_with(token)
        return left

    def wait_present(self, token, n, timeout=30):
        end = time.monotonic() + timeout
        found = proc_guard.pids_with(token)
        while len(found) < n and time.monotonic() < end:
            time.sleep(0.2)
            found = proc_guard.pids_with(token)
        return found

    def test_sigkill_mid_load_leaves_no_burner(self):
        child, token = self.start_child(LOAD_CHILD, "QA_BURN_TOKEN")
        line = child.stdout.readline()
        pids = [int(x) for x in line.split()]
        self.assertTrue(2 <= len(pids) <= 4, "burners started: %r" % line)
        # The finder sees them (by token) before the kill: the empty list
        # after it means something.
        found = self.wait_present(token, len(pids))
        self.assertEqual(sorted(found), sorted(pids))
        os.kill(child.pid, signal.SIGKILL)
        child.wait(10)
        t0 = time.monotonic()
        left = self.wait_gone(token)
        self.assertEqual(left, [], "burners alive %.1f s after the test "
                         "process was SIGKILLed: %r"
                         % (time.monotonic() - t0, left))

    def test_sigkill_leaves_no_watched_helper(self):
        child, token = self.start_child(WATCH_CHILD, "QA_WATCH_TOKEN")
        helper = int(child.stdout.readline())
        found = self.wait_present(token, 2)   # the helper and its child
        self.assertIn(helper, found)
        self.assertEqual(len(found), 2, found)
        os.kill(child.pid, signal.SIGKILL)
        child.wait(10)
        left = self.wait_gone(token)
        self.assertEqual(left, [], "watched helper (SIGTERM ignored) or its "
                         "child alive %.0f s after the test process was "
                         "SIGKILLed: %r" % (GRACE_S, left))


class NoBurnerPerCpu(unittest.TestCase):
    """No QA test sizes busy processes by the number of CPUs, and the
    burners clamp to 2..4 whatever they are asked for."""

    def test_no_cpu_count_in_qa(self):
        bad = []
        for top in ("tests/qa", "scripts/qa"):
            for dirpath, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if not name.endswith(".py") or name == os.path.basename(
                            __file__):
                        continue
                    path = os.path.join(dirpath, name)
                    with open(path, encoding="utf-8") as f:
                        for i, line in enumerate(f, 1):
                            if re.search(r"cpu_count\s*\(", line):
                                bad.append("%s:%d" % (
                                    os.path.relpath(path, ROOT), i))
        self.assertEqual(bad, [])

    def test_burners_clamp(self):
        self.assertEqual(proc_guard.Burners(64).n, 4)
        self.assertEqual(proc_guard.Burners(1).n, 2)
        self.assertEqual(proc_guard.Burners(os.cpu_count() or 10).n,
                         min(4, max(2, os.cpu_count() or 10)))
        import s15_cli_lib
        self.assertEqual(s15_cli_lib.CpuLoad().n, 3)

    def test_burner_ends_at_its_deadline(self):
        b = proc_guard.Burners(2, seconds=1.0).start()
        self.addCleanup(b.stop)
        end = time.monotonic() + 10
        while time.monotonic() < end and any(
                p.poll() is None for p in b.procs):
            time.sleep(0.1)
        self.assertEqual([p.poll() for p in b.procs], [0, 0])


class ProcessInspection(unittest.TestCase):
    def test_incomplete_process_lists_are_unknown(self):
        good = "%d %d %d S qa-readable" % (os.getpid(), os.getppid(), os.getuid())
        unread = "%d 1 %d S (Python)" % (os.getpid(), os.getuid())
        for result in (None, subprocess.CompletedProcess([], 0, ""),
                       subprocess.CompletedProcess([], 2, good),
                       subprocess.CompletedProcess([], 0, good + "\n" + unread)):
            with self.subTest(result=result), mock.patch.object(
                    proc_guard, "_ps", side_effect=[result, None]):
                self.assertEqual(proc_guard.process_snapshot()[0], "unknown")

    def test_ps_timeout_is_unknown(self):
        with mock.patch.object(subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ps", 5)):
            self.assertEqual(proc_guard.process_snapshot(), ("unknown", []))

    def test_unreadable_row_can_be_recovered(self):
        pid = os.getpid()
        original = "%d 1 %d S (Python)" % (pid, os.getuid())
        followup = "%d S qa-readable" % pid
        with mock.patch.object(proc_guard, "_ps", side_effect=[
                subprocess.CompletedProcess([], 0, original),
                subprocess.CompletedProcess([], 0, followup)]):
            self.assertEqual(proc_guard.process_snapshot(),
                             ("ok", [(pid, 1, "qa-readable")]))

    def test_unreadable_pid_is_only_gone_when_the_kernel_confirms_it(self):
        for result in (None, subprocess.CompletedProcess([], 1, ""),
                       subprocess.CompletedProcess([], 0, "(Python)")):
            with self.subTest(result=result), mock.patch.object(
                    proc_guard, "_ps", return_value=result):
                self.assertEqual(proc_guard.pid_field(os.getpid(), "command"),
                                 ("unknown", None))
                with mock.patch.object(os, "kill", side_effect=ProcessLookupError):
                    self.assertEqual(proc_guard.pid_field(os.getpid(), "command"),
                                     ("gone", None))


if __name__ == "__main__":
    unittest.main()
