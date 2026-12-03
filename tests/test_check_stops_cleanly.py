"""Nothing scripts/check.sh or scripts/run_tests.py starts outlives it
(task check-sh-fork-server-ends-with-its-parent).

Each test runs a copy of both scripts on a tiny fake tree in a temp folder:
three sleeping test classes, each starting one helper in its own process
group (no watchdog), so the fork server, three forked test processes and
three helpers are running. Then it signals or kills the top process only
and checks, by pid, that every process seen under it is gone within 10 s.

Everything here ends by itself even if this test crashes: the fake tests
and their helpers sleep FAKE_LIFE_S at most (then the fake check ends), and
the top process has a watchdog (scripts/proc_watch.py) that stops its group
when this test process is gone or at a deadline. Every wait and deadline is
on the monotonic clock: on this Mac a machine sleep jumps time.time() by
15 minutes while every process is frozen (kb
machine-sleep-jumps-the-wall-clock), so no CHECK_MAX_S backstop (bash's
SECONDS is wall clock) and no real `timeout` timer is waited for.
"""

import contextlib
import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import serve_procs
from tests.clock_jump import ClockJump

ROOT = Path(__file__).resolve().parent.parent
GONE_WITHIN_S = 10.0
FAKE_LIFE_S = 45
START_WAIT_S = 90    # for the fake tests to be running (a loaded machine)
TIMEOUT_N = 3600     # `timeout`'s own timer: never rings within a test

SLEEPY = '''import json, os, subprocess, sys, time, unittest

LIFE = float(os.environ.get("FAKE_LIFE_S", "45"))


def record_and_sleep(name):
    # A helper in this test process's group, which only the group kill
    # (or its own deadline) ends.
    helper = subprocess.Popen([sys.executable, "-c",
                               "import time; time.sleep(%r)" % LIFE])
    rec = os.path.join(os.environ["FAKE_RECORDS"], name)
    with open(rec + ".tmp", "w") as f:
        json.dump({"pid": os.getpid(), "ppid": os.getppid(),
                   "helper": helper.pid}, f)
    os.replace(rec + ".tmp", rec + ".json")
    time.sleep(LIFE)
    helper.wait()


class A(unittest.TestCase):
    def test_sleep(self):
        record_and_sleep("A")


class B(unittest.TestCase):
    def test_sleep(self):
        record_and_sleep("B")


class C(unittest.TestCase):
    def test_sleep(self):
        record_and_sleep("C")
'''

PM = """#!/usr/bin/env python3
import sys
if "--json" in sys.argv:
    print('{"tasks": [{"slug": "a"}]}')
"""


def ps_rows():
    """{pid: (ppid, stat, command)} of every process, from one ps."""
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,stat=,command="],
                         capture_output=True, text=True, timeout=60).stdout
    rows = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), parts[2], parts[3])
    return rows


class Tracker:
    """Every process seen under ``top`` (by parent pid, from repeated ps
    snapshots) and every pid the fake tests recorded, with its command."""

    def __init__(self, top, records):
        self.top, self.records = top, records
        self.seen = {}            # pid -> command
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def snapshot(self):
        rows = ps_rows()
        kids = {}
        for pid, (ppid, _, _) in rows.items():
            kids.setdefault(ppid, []).append(pid)
        todo = [self.top]
        while todo:
            pid = todo.pop()
            if pid in rows and pid not in self.seen:
                self.seen[pid] = rows[pid][2]
            todo += kids.get(pid, [])
        for rec in self.recorded():
            for key in ("pid", "helper"):
                pid = rec[key]
                if pid in rows and pid not in self.seen:
                    self.seen[pid] = rows[pid][2]
        return rows

    def recorded(self):
        out = []
        for p in sorted(Path(self.records).glob("*.json")):
            try:
                out.append(json.loads(p.read_text()))
            except (OSError, ValueError):
                pass
        return out

    def loop(self):
        while not self.stop.is_set():
            try:
                self.snapshot()
            except (OSError, subprocess.SubprocessError):
                pass
            self.stop.wait(0.3)

    def alive(self):
        """[(pid, command)] of the processes seen that still run (same
        command: a reused pid is another process; an unreadable command
        line, ``(Python)``, counts as alive)."""
        rows = ps_rows()
        left = []
        for pid, cmd in self.seen.items():
            row = rows.get(pid)
            if row is None or row[1].startswith("Z"):
                continue
            if row[2] == cmd or row[2].startswith("("):
                left.append((pid, cmd))
        return left

    def close(self):
        self.stop.set()
        self.thread.join(10)


class FakeTree(unittest.TestCase):
    """A copy of check.sh and run_tests.py over three sleeping tests."""

    def setUp(self):
        if not hasattr(os, "killpg"):
            self.skipTest("POSIX process groups needed")
        self.tree = Path(os.path.realpath(tempfile.mkdtemp(prefix="fake-")))
        self.addCleanup(shutil.rmtree, self.tree, True)
        for d in ("scripts", "pmtool", "bin", "tests", "records", "tmp"):
            (self.tree / d).mkdir()
        (self.tree / "pmtool" / "__init__.py").write_text("")
        for name in ("check.sh", "run_tests.py", "check_machine.py"):
            shutil.copy(ROOT / "scripts" / name, self.tree / "scripts" / name)
        for name in ("changelog.py", "logo.py", "reference.py"):
            (self.tree / "scripts" / name).write_text("")
        (self.tree / "tests" / "test_sleepy.py").write_text(SLEEPY)
        pm = self.tree / "bin" / "pm"
        pm.write_text(PM)
        pm.chmod(pm.stat().st_mode | stat.S_IXUSR)
        # Known times, so each class is a work item of its own (three test
        # processes forked by the fork server, not one shared process).
        (self.tree / "tmp" / "claude-pm-test-times.json").write_text(
            json.dumps({f"test_sleepy.{c}.test_sleep": 5.0 for c in "ABC"}))
        self.records = self.tree / "records"
        self.out = self.tree / "out.txt"

    def start(self, cmd, clock=None, **env):
        """Start ``cmd`` in the fake tree, in a session of its own (so a
        signal to it reaches it alone): (Popen, Tracker). With ``clock``
        (a ClockJump) every Python process of the run and the watchdog
        are on that clock."""
        full = dict(os.environ, TMPDIR=str(self.tree / "tmp"),
                    FAKE_RECORDS=str(self.records),
                    FAKE_LIFE_S=str(FAKE_LIFE_S), CHECK_JOBS="3",
                    CHECK_RETRY="0")
        full.pop("PM_CHECK_RUNNING", None)
        full.pop("CHECK_MAX_S", None)
        full.update(env)
        if clock:
            full = clock.env(full)
        with open(self.out, "w") as out:
            proc = subprocess.Popen(cmd, cwd=str(self.tree), env=full,
                                    stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL,
                                    start_new_session=True)
        self.addCleanup(self._reap, proc)
        pw = serve_procs.proc_watch()
        with (mock.patch.object(pw.subprocess, "Popen", clock.popen)
              if clock else contextlib.nullcontext()):
            pw.watch(proc.pid, label="fake check",
                     deadline_s=FAKE_LIFE_S + 60)
        tracker = Tracker(proc.pid, self.records)
        tracker.proc = proc
        self.addCleanup(tracker.close)
        return proc, tracker

    def _reap(self, proc):
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
        proc.wait(30)

    def runner(self, *args):
        return [sys.executable, str(self.tree / "scripts" / "run_tests.py"),
                "--jobs", "3", *args]

    def check_sh(self):
        return ["bash", str(self.tree / "scripts" / "check.sh")]

    def wait_running(self, tracker, n=3):
        """Until ``n`` fake tests run (and the tracker has seen them)."""
        end = time.monotonic() + START_WAIT_S
        while time.monotonic() < end:
            if tracker.proc.poll() is not None:
                self.fail("the fake tests did not start: the run ended "
                          f"(exit code {tracker.proc.returncode}):\n"
                          + self.output())
            recs = tracker.recorded()
            if len(recs) >= n:
                tracker.snapshot()
                if all(r["pid"] in tracker.seen and r["helper"] in
                       tracker.seen for r in recs):
                    return recs
            time.sleep(0.2)
        self.fail(f"the fake tests did not start within {START_WAIT_S} s:\n"
                  + self.output())

    def output(self):
        try:
            return self.out.read_text(errors="replace")
        except OSError:
            return ""

    def assert_all_gone(self, proc, tracker, since, what, min_seen=7):
        """Every process seen is gone within GONE_WITHIN_S of ``since``
        (and at least ``min_seen`` were seen: the runner, the fork server,
        three test processes and their helpers)."""
        tracker.snapshot()
        tracker.stop.set()
        left = []
        while True:
            proc.poll()   # reap the top: a zombie is not a survivor
            left = tracker.alive()
            if not left or time.monotonic() - since > GONE_WITHIN_S:
                break
            time.sleep(0.2)
        took = time.monotonic() - since
        self.assertEqual(left, [], f"{what}: still running {took:.1f} s "
                                   f"later:\n{self.output()}")
        self.assertGreaterEqual(len(tracker.seen), min_seen, tracker.seen)
        return took


class RunnerStops(FakeTree):
    """scripts/run_tests.py: TERM, INT and HUP, a SIGKILL of the runner
    alone, its parent going away and the fork server dying."""

    def test_term_int_hup_stop_every_process(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=sig.name):
                shutil.rmtree(self.records)
                self.records.mkdir()
                proc, tracker = self.start(self.runner())
                recs = self.wait_running(tracker)
                # Three test processes forked by the fork server.
                servers = {r["ppid"] for r in recs}
                self.assertEqual(len(servers), 1, recs)
                self.assertIn("--fork-server", tracker.seen[servers.pop()])
                t0 = time.monotonic()
                os.kill(proc.pid, sig)
                self.assert_all_gone(proc, tracker, t0, sig.name)
                self.assertEqual(proc.wait(30), 128 + sig)
                out = self.output()
                self.assertIn(f"it received {sig.name}", out)
                self.assertIn("still running when it stopped: "
                              "test_sleepy.A, test_sleepy.B, test_sleepy.C",
                              out)

    def test_sigkill_of_the_runner_alone(self):
        proc, tracker = self.start(self.runner())
        self.wait_running(tracker)
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGKILL)
        self.assert_all_gone(proc, tracker, t0, "SIGKILL")

    def test_sigkill_of_the_runner_without_a_fork_server(self):
        proc, tracker = self.start(self.runner(), PM_TEST_FORK="0")
        recs = self.wait_running(tracker)
        self.assertEqual({r["ppid"] for r in recs}, {proc.pid})
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGKILL)
        self.assert_all_gone(proc, tracker, t0, "SIGKILL, spawned")

    def test_its_parent_going_away(self):
        script = " ".join(map(shlex.quote, self.runner())) + " & wait"
        proc, tracker = self.start(["/bin/sh", "-c", script])
        self.wait_running(tracker)
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGKILL)   # the runner's parent
        self.assert_all_gone(proc, tracker, t0, "parent SIGKILLed")
        self.assertIn("the process that started it is gone", self.output())

    def test_a_killed_fork_server_takes_its_test_processes(self):
        proc, tracker = self.start(self.runner())
        recs = self.wait_running(tracker)
        server = recs[0]["ppid"]
        forked = [r["pid"] for r in recs] + [r["helper"] for r in recs]
        os.kill(server, signal.SIGKILL)
        t0 = time.monotonic()
        while time.monotonic() - t0 < GONE_WITHIN_S:
            rows = ps_rows()
            if not [p for p in forked
                    if p in rows and not rows[p][1].startswith("Z")]:
                break
            time.sleep(0.2)
        rows = ps_rows()
        self.assertEqual([p for p in forked if p in rows
                          and not rows[p][1].startswith("Z")], [])
        # The runner starts those work items again on their own; then
        # it is stopped and nothing is left either.
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        self.assert_all_gone(proc, tracker, t0, "TERM after server died")


class CheckStops(FakeTree):
    """scripts/check.sh: TERM, INT and HUP to it alone keep the log and
    stop everything; so do a SIGKILL, `timeout` and CHECK_MAX_S."""

    def kept_log(self):
        out = self.output()
        line = [l for l in out.splitlines()
                if l.startswith("check.sh: the log is kept: ")]
        self.assertEqual(len(line), 1, out)
        path = Path(line[0].split(": ", 2)[2])
        self.assertTrue(path.is_file(), out)
        self.addCleanup(shutil.rmtree, path.parent, True)
        return path.read_text(errors="replace")

    def test_term_int_hup_stop_every_process_and_keep_the_log(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=sig.name):
                shutil.rmtree(self.records)
                self.records.mkdir()
                proc, tracker = self.start(self.check_sh())
                self.wait_running(tracker)
                t0 = time.monotonic()
                os.kill(proc.pid, sig)   # check.sh alone, not its group
                self.assert_all_gone(proc, tracker, t0, sig.name)
                self.assertEqual(proc.wait(30), 128 + sig)
                out = self.output()
                self.assertIn("check.sh: stopped during the tests step: it "
                              f"received {sig.name}.", out)
                log = self.kept_log()
                self.assertIn("[run_tests] stopped after", log)
                self.assertIn("test_sleepy.A", log)

    def test_sigkill_of_check_sh_alone(self):
        # Across a machine sleep right after the start (2026-12-02: the
        # watchdog's wall-clock deadline then stopped the fake check before
        # its tests started): the run and its watchdog see time.time() jump
        # 15 minutes, as on waking (tests/clock_jump.py).
        clock = ClockJump(str(self.tree))
        proc, tracker = self.start(self.check_sh(), clock=clock)
        clock.jump(900)
        self.wait_running(tracker)
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGKILL)
        self.assert_all_gone(proc, tracker, t0, "SIGKILL of check.sh")

    def test_check_max_s_stops_it_with_a_sentence(self):
        proc, tracker = self.start(self.check_sh(), CHECK_MAX_S="1")
        self.assertEqual(proc.wait(START_WAIT_S), 124, self.output())
        # Stopped in whichever step it was in (on a loaded machine maybe
        # before the tests started).
        self.assert_all_gone(proc, tracker, time.monotonic(), "CHECK_MAX_S",
                             min_seen=1)
        out = self.output()
        self.assertRegex(out, r"check\.sh: stopped during the \w+ step: it "
                              r"ran for \d+ s, past CHECK_MAX_S=1\.")
        self.kept_log()

    def test_check_max_s_must_be_a_number(self):
        proc, tracker = self.start(self.check_sh(), CHECK_MAX_S="soon")
        self.assertEqual(proc.wait(60), 2)
        tracker.close()
        self.assertIn("CHECK_MAX_S must be a whole number", self.output())

    def test_timeout_ends_the_whole_run(self):
        timeout = shutil.which("timeout") or shutil.which("gtimeout")
        if not timeout:
            self.skipTest("no timeout command")
        proc, tracker = self.start([timeout, str(TIMEOUT_N)]
                                   + self.check_sh())
        self.wait_running(tracker)
        # Its timer rings now: SIGALRM is the timer's own signal, and
        # timeout handles it as the time being up (TERM to check.sh and
        # its group, exit code 124), without waiting N seconds of a timer
        # that may count a machine sleep.
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGALRM)
        self.assertEqual(proc.wait(GONE_WITHIN_S + 30), 124, self.output())
        # timeout returns once check.sh is gone: within its stopping.
        self.assertLess(time.monotonic() - t0, GONE_WITHIN_S)
        self.assert_all_gone(proc, tracker, t0, "timeout")
        self.kept_log()


if __name__ == "__main__":
    unittest.main()
