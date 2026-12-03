"""Helper processes a test starts end by themselves when the test process
is gone (test-helpers-cannot-outlive-a-killed-run).

A SIGKILLed test runs no cleanup (``addCleanup``, ``atexit``, signal
handlers), so each helper needs a way of its own:

* scripts/proc_watch.py: a watchdog per helper that stops the helper's
  process group the moment its starter is gone (headless Chrome through
  board_shots.Chrome, the stand-in ``sleep`` processes);
* ``$PM_TEST_PID``: the fake agents' ``hang`` modes (and board servers,
  tests/test_serve_lifeline.py) end once that pid is gone;
* scripts/run_tests.py fails a test process that leaves a helper behind
  (its watchdog's report, or any process naming its temp folder) and
  stops it.
"""

import ast
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

from tests import serve_procs
from tests.clock_jump import ClockJump

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PW = serve_procs.proc_watch()
FAKES = ("fake_assistant.py", "fake_analyst.py", "fake_owner.py",
         "fake_skill_drafter.py")

# A helper that ignores SIGTERM and has a child in its group: the
# watchdog must still stop both.
HELPER = textwrap.dedent('''\
    import signal, subprocess, sys, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print(kid.pid, flush=True)
    time.sleep(120)
''')

# A test process: starts the helper through proc_watch.popen, says the
# pids, then waits to be killed.
DRIVER = textwrap.dedent('''\
    import importlib.util, json, subprocess, sys, time
    spec = importlib.util.spec_from_file_location("pw", %(pw)r)
    pw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pw)
    h = pw.popen([sys.executable, %(helper)r], stdout=subprocess.PIPE, text=True)
    kid = int(h.stdout.readline())
    print(json.dumps({"helper": h.pid, "kid": kid}), flush=True)
    time.sleep(120)
''')


def running(pid):
    """Whether ``pid`` is a live process (not a zombie), from ``ps``."""
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def ps_rows(pids):
    out = subprocess.run(["ps", "-o", "pid=,ppid=,stat=,command=", "-p",
                          ",".join(str(p) for p in pids)],
                         capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if l.strip()]


def wait_gone(pids, limit):
    """Seconds until none of ``pids`` runs, or None after ``limit``."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        if not any(running(p) for p in pids):
            return time.monotonic() - t0
        time.sleep(0.05)
    return None


def kill_all(pids):
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass


class WatchdogStopsHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-procwatch-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.report = os.path.join(self.tmp, "report.log")
        with open(os.path.join(self.tmp, "helper.py"), "w") as f:
            f.write(HELPER)
        self.driver = os.path.join(self.tmp, "driver.py")
        with open(self.driver, "w") as f:
            f.write(DRIVER % {"pw": PW.__file__,
                              "helper": os.path.join(self.tmp, "helper.py")})

    def read_report(self):
        try:
            with open(self.report) as f:
                return f.read()
        except OSError:
            return ""

    def test_sigkill_of_the_test_process_stops_its_helper(self):
        env = dict(os.environ, PM_TEST_LEFTOVERS=self.report)
        p = subprocess.Popen([sys.executable, self.driver], env=env,
                             stdout=subprocess.PIPE, text=True,
                             stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        pids = json.loads(p.stdout.readline())
        helpers = [pids["helper"], pids["kid"]]
        self.addCleanup(kill_all, helpers)
        self.assertTrue(all(running(x) for x in helpers), ps_rows(helpers))
        p.kill()            # SIGKILL: no cleanup of the driver's runs
        p.wait()
        took = wait_gone(helpers, 10.0)
        self.assertIsNotNone(took, "still running 10 s after the SIGKILL:\n"
                             + "\n".join(ps_rows(helpers)))
        self.assertEqual(ps_rows(helpers), [])
        self.assertIn("pid %d (process group): stopped by its watchdog, the "
                      "process that started it is gone" % pids["helper"],
                      self.read_report())
        if os.environ.get("PM_PROC_WATCH_REPORT"):
            print("\nhelpers gone %.2f s after the SIGKILL" % took)

    def test_without_the_watchdog_the_helper_outlives_it(self):
        # The control: the same SIGKILL with the watchdog off.
        env = dict(os.environ, PM_PROC_WATCH="0")
        env.pop("PM_TEST_LEFTOVERS", None)
        p = subprocess.Popen([sys.executable, self.driver], env=env,
                             stdout=subprocess.PIPE, text=True,
                             stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        pids = json.loads(p.stdout.readline())
        helpers = [pids["helper"], pids["kid"]]
        self.addCleanup(kill_all, helpers)
        p.kill()
        p.wait()
        self.assertIsNone(wait_gone(helpers, 2.0))
        kill_all(helpers)

    def test_a_helper_stopped_normally_ends_its_watchdog_quietly(self):
        with mock.patch.dict(os.environ, {"PM_TEST_LEFTOVERS": self.report}):
            h = PW.popen(["sleep", "30"])
        w = PW._KEEP[-1]
        self.addCleanup(lambda: h.poll() is None and (h.kill(), h.wait()))
        self.assertIsNone(w.poll())
        h.kill()
        h.wait()
        w.wait(10)
        self.assertEqual(w.returncode, 0)
        self.assertEqual(self.read_report(), "")

    def test_stopped_then_its_starter_ends_at_once_no_report(self):
        # The starter stops and reaps its helper and exits within the same
        # tick of the watchdog: that is not a helper left behind.
        code = ("import importlib.util, sys, time\n"
                "spec = importlib.util.spec_from_file_location('pw', %r)\n"
                "pw = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(pw)\n"
                "hs = [pw.popen(['sleep', '30']) for _ in range(3)]\n"
                "time.sleep(1)\n"   # each watchdog is in its loop
                "for h in hs:\n"
                "    h.kill(); h.wait()\n" % PW.__file__)
        env = dict(os.environ, PM_TEST_LEFTOVERS=self.report)
        subprocess.run([sys.executable, "-c", code], env=env, timeout=60,
                       stdin=subprocess.DEVNULL, check=True)
        time.sleep(1.5)   # the watchdogs' ticks
        self.assertEqual(self.read_report(), "")

    def test_released_it_stops_what_is_left_without_a_report(self):
        # Its starter stopped the helper itself (Chrome.close()); members
        # of the group not yet gone are not reported as left behind.
        h = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(lambda: h.poll() is None and (h.kill(), h.wait()))
        w = PW.watch(h.pid, report=self.report)
        PW.release(w)
        self.assertEqual(h.wait(10), -signal.SIGTERM)
        self.assertEqual(w.wait(10), 0)
        self.assertEqual(self.read_report(), "")

    def test_a_deadline_stops_the_helper(self):
        h = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(lambda: h.poll() is None and (h.kill(), h.wait()))
        w = PW.watch(h.pid, label="sleeper", deadline_s=0.5,
                     report=self.report)
        self.assertEqual(h.wait(10), -signal.SIGTERM)
        w.wait(10)
        self.assertIn("sleeper pid %d (process group): stopped by its "
                      "watchdog, its deadline passed" % h.pid,
                      self.read_report())

    def test_a_machine_sleep_does_not_pass_the_deadline(self):
        # A 15-minute sleep jumps time.time() while the watchdog is frozen
        # (kb machine-sleep-jumps-the-wall-clock): the deadline is on the
        # monotonic clock, so the helper still runs on waking (on
        # 2026-12-02 a wall-clock deadline stopped test_check_stops_cleanly's
        # fake check this way).
        clock = ClockJump(self.tmp)
        clock.patch(self)
        h = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(lambda: h.poll() is None and (h.kill(), h.wait()))
        with mock.patch.object(PW.subprocess, "Popen", clock.popen):
            w = PW.watch(h.pid, label="sleeper", deadline_s=60,
                         report=self.report)
        self.addCleanup(lambda: w.poll() is None and (w.kill(), w.wait()))
        clock.jump(900)
        time.sleep(4 * PW.TICK_S + 0.5)
        self.assertIsNone(h.poll(), self.read_report())
        self.assertIsNone(w.poll())
        PW.release(w)
        self.assertEqual(h.wait(10), -signal.SIGTERM)
        self.assertEqual(w.wait(10), 0)
        self.assertEqual(self.read_report(), "")

    def test_a_helper_in_our_group_is_stopped_alone(self):
        # Not started in a session of its own: only its pid is signalled,
        # never the group this test process is in.
        h = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: h.poll() is None and (h.kill(), h.wait()))
        w = PW.watch(h.pid, deadline_s=0.5, report=self.report)
        self.assertNotIn("--group %d" % os.getpgrp(), " ".join(w.args))
        self.assertIn("--group 0", " ".join(w.args))
        h.wait(10)
        w.wait(10)
        self.assertIn("pid %d: stopped" % h.pid, self.read_report())

    def test_off_switch(self):
        with mock.patch.dict(os.environ, {"PM_PROC_WATCH": "0"}):
            self.assertIsNone(PW.watch(os.getpid()))


def qa_proc_guard():
    """scripts/qa/proc_guard.py, the QA squad's twin of proc_watch."""
    path = os.path.join(ROOT, "scripts", "qa", "proc_guard.py")
    spec = importlib.util.spec_from_file_location("qa_proc_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class QaGuardSurvivesASleep(unittest.TestCase):
    """scripts/qa/proc_guard.py's deadlines (a watched helper's and a
    burner's) are counted on the monotonic clock: a 15-minute machine
    sleep jumps time.time() while every process is frozen (kb
    machine-sleep-jumps-the-wall-clock) and must not end a QA helper
    early. Until 2026-12-02 both were epoch deadlines compared with
    time.time(), as scripts/proc_watch.py's was."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-qaguard-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pg = qa_proc_guard()
        self.addCleanup(self.pg._kill_all)
        self.clock = ClockJump(self.tmp)
        self.clock.patch(self)
        # Every process proc_guard starts (watchdog, burners) runs on the
        # jumped clock.
        p = mock.patch.object(self.pg.subprocess, "Popen", self.clock.popen)
        p.start()
        self.addCleanup(p.stop)

    def test_a_sleep_does_not_pass_a_watched_helpers_deadline(self):
        h = self.pg.popen(["sleep", "30"], deadline_s=60,
                          stdin=subprocess.DEVNULL)
        w = h.qa_watchdog
        self.addCleanup(lambda: w.poll() is None and (w.kill(), w.wait()))
        self.addCleanup(self.pg.stop, h)
        self.clock.jump(900)
        time.sleep(2.0)     # the watchdog looks every 0.5 s
        self.assertIsNone(h.poll(), "the watchdog stopped the helper")
        self.assertIsNone(w.poll())
        self.pg.stop(h)     # the helper's group gone: the watchdog ends
        self.assertEqual(w.wait(10), 0)

    def test_a_sleep_does_not_pass_a_burners_deadline(self):
        b = self.pg.Burners(2, seconds=60).start()
        self.addCleanup(b.stop)
        self.clock.jump(900)
        time.sleep(1.0)
        self.assertEqual([p.poll() for p in b.procs], [None, None],
                         "a burner ended at the jump")
        b.stop()


def hang_source(fake):
    """The fake's ``hang_until_test_ends`` and the imports it needs."""
    with open(os.path.join(HERE, fake)) as f:
        src = f.read()
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
              and n.name == "hang_until_test_ends")
    return ("import os, sys, time\n" + ast.get_source_segment(src, fn)
            + "\nhang_until_test_ends()\n")


class FakeAgentsHangBounded(unittest.TestCase):
    """tests/fake_*.py's ``hang`` modes: no endless loop; each ends once
    its test process is gone, or at its deadline."""

    def test_no_fake_loops_for_ever(self):
        for fake in FAKES:
            with open(os.path.join(HERE, fake)) as f:
                src = f.read()
            self.assertNotIn("while True", src, fake)
            self.assertIn("hang_until_test_ends()\n", src, fake)

    def run_hang(self, fake, **env):
        e = dict(os.environ, **env)
        return subprocess.Popen([sys.executable, "-I", "-c",
                                 hang_source(fake)], env=e,
                                stderr=subprocess.PIPE, text=True,
                                stdin=subprocess.DEVNULL)

    def test_ends_when_the_test_process_is_gone(self):
        for fake in FAKES:
            with self.subTest(fake):
                owner = subprocess.Popen(["sleep", "30"])
                self.addCleanup(lambda o=owner: o.poll() is None and
                                (o.kill(), o.wait()))
                h = self.run_hang(fake, PM_TEST_PID=str(owner.pid))
                self.addCleanup(lambda h=h: h.poll() is None and
                                (h.kill(), h.wait()))
                time.sleep(0.5)
                self.assertIsNone(h.poll(), "ended with its owner there")
                owner.kill()
                owner.wait()
                self.assertEqual(h.wait(10), 4)
                self.assertIn("the test process is gone", h.stderr.read())
                h.stderr.close()

    def test_ends_at_its_deadline(self):
        for fake in FAKES:
            with self.subTest(fake):
                h = self.run_hang(fake, PM_TEST_PID=str(os.getpid()),
                                  PM_TEST_HELPER_MAX_S="0.5")
                self.addCleanup(lambda h=h: h.poll() is None and
                                (h.kill(), h.wait()))
                self.assertEqual(h.wait(10), 4)
                self.assertIn("hung for 0.5s", h.stderr.read())
                h.stderr.close()


PROBE = textwrap.dedent('''\
    """Tests that leave helpers behind, for scripts/run_tests.py to catch."""
    import importlib.util, os, subprocess, sys, unittest

    spec = importlib.util.spec_from_file_location("pw", %(pw)r)
    pw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pw)
    OUT = %(out)r


    def note(name, pid):
        with open(OUT, "a") as f:
            f.write("%%s %%d\\n" %% (name, pid))


    class Probe(unittest.TestCase):
        def test_leaves_a_watched_helper(self):
            note("watched", pw.popen(["sleep", "60"]).pid)

        def test_leaves_a_process_naming_its_folder(self):
            p = subprocess.Popen([sys.executable, "-c",
                                  "import sys, time; time.sleep(60)",
                                  os.environ["TMPDIR"]])
            note("named", p.pid)
''')


class RunnerFailsALeftHelper(unittest.TestCase):
    """A real scripts/run_tests.py run of a module whose tests leave two
    helpers behind: it fails and both are gone when it returns."""

    def test_run_fails_and_stops_them(self):
        tmp = tempfile.mkdtemp(prefix="pm-probe-")
        self.addCleanup(shutil.rmtree, tmp, True)
        mod = "leftover_probe_%d" % os.getpid()
        out = os.path.join(tmp, "pids.txt")
        with open(os.path.join(tmp, mod + ".py"), "w") as f:
            f.write(PROBE % {"pw": PW.__file__, "out": out})
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_TEST_LEFTOVERS",)}
        env["PYTHONPATH"] = tmp
        env["PM_TEST_FORK"] = "0"
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                         "run_tests.py"),
                            mod, "--slowest", "0"], env=env, cwd=tmp,
                           capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL)
        with open(out) as f:
            pids = dict((n, int(p)) for n, p in
                        (l.split() for l in f if l.strip()))
        self.addCleanup(kill_all, pids.values())
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("(left a helper process running)", r.stdout)
        self.assertIn("sleep pid %d (process group): stopped by its watchdog, "
                      "the process that started it is gone" % pids["watched"],
                      r.stdout)
        self.assertIn("pid %d: " % pids["named"], r.stdout)
        self.assertIn("Ran 2 tests", r.stdout)
        self.assertEqual(ps_rows(pids.values()), [])


if __name__ == "__main__":
    unittest.main()
