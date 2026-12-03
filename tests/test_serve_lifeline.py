"""A board server a test starts can't outlive the test
(test-leaves-detached-board-servers).

* pmtool/serve_lifeline.py: a detached server ends by itself when its home
  folder is gone, its test deadline has passed or the test process that
  started it (``$PM_TEST_PID``) is gone; the user's board (home folder
  there, neither variable) never does.
* tests/serve_procs.py: finds and stops ``pm serve`` processes by the temp
  folder their command line names, and nothing else.
* scripts/run_tests.py: a test process that leaves one behind fails the
  run, and the server is stopped.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import plugin_trust, serve_lifeline, server
from tests import serve_procs
from tests.test_serve_ensure import free_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "bin", "pm")

# Looks like a board server on the command line (``<dir>/bin/pm serve``);
# says it runs (``<dir>/ready``), sleeps, and ends by itself when its parent
# goes or after 60 s.
FAKE_SERVE = """import os, sys, time
parent = os.getppid()
open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(sys.argv[0]))), "ready"), "w").close()
end = time.monotonic() + 60
while os.getppid() == parent and time.monotonic() < end:
    time.sleep(0.1)
"""


def fake_serve(folder):
    """A process whose command line is ``<folder>/bin/pm serve --port 0``,
    returned once it runs its script. Popen returns after the first exec;
    a framework python then execs again (bin/python3.x into Python.app),
    and ps shows no arguments for a process inside an exec ("(Python)"),
    so a ps read straight after Popen can miss it."""
    os.makedirs(os.path.join(folder, "bin"), exist_ok=True)
    script = os.path.join(folder, "bin", "pm")
    ready = os.path.join(folder, "ready")
    with open(script, "w") as f:
        f.write(FAKE_SERVE)
    p = subprocess.Popen([sys.executable, script, "serve", "--port", "0"],
                         stdin=subprocess.DEVNULL)
    deadline = time.monotonic() + 60
    while not os.path.exists(ready):
        if p.poll() is not None or time.monotonic() > deadline:
            if p.poll() is None:
                p.kill()
            p.wait()
            raise AssertionError("the fake pm serve did not start "
                                 "(exit status %s)" % p.returncode)
        time.sleep(0.02)
    return p


def gone(pid, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not serve_procs._alive(pid):
            return True
        time.sleep(0.1)
    return False


class LifelineRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_deadline_from_the_environment(self):
        self.assertIsNone(serve_lifeline.deadline_from({}))
        for bad in ("", "x", "0", "-5"):
            self.assertIsNone(serve_lifeline.deadline_from(
                {"PM_SERVE_MAX_S": bad}), bad)
        self.assertEqual(serve_lifeline.deadline_from(
            {"PM_SERVE_MAX_S": "60"}, now=1000.0), 1060.0)
        # A successor's absolute deadline wins over a fresh one.
        self.assertEqual(serve_lifeline.deadline_from(
            {"PM_SERVE_MAX_S": "60", "PM_SERVE_DEADLINE": "1500.5"},
            now=1000.0), 1500.5)

    def test_the_users_board_never_ends(self):
        # Its home is there and nothing sets a deadline.
        line = serve_lifeline.Lifeline(self.tmp, env={})
        self.assertIsNone(line.deadline)
        self.assertIsNone(line.why_end(now=time.time() + 10 ** 9))
        self.assertEqual(line.env_for_successor({"A": "1"}), {"A": "1"})

    def test_home_gone_or_deadline_passed(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        line = serve_lifeline.Lifeline(home, env={"PM_SERVE_MAX_S": "10"})
        self.assertIsNone(line.why_end())
        self.assertIn("deadline", line.why_end(now=line.deadline))
        env = line.env_for_successor({})
        self.assertEqual(float(env["PM_SERVE_DEADLINE"]),
                         round(line.deadline, 3))
        os.rmdir(home)
        self.assertEqual(line.why_end(),
                         "its home folder %s is gone" % home)

    def test_test_process_gone(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        line = serve_lifeline.Lifeline(self.tmp,
                                       env={"PM_TEST_PID": str(dead.pid)})
        self.assertIsNone(line.deadline)
        self.assertEqual(line.why_end(), "the test process that started it "
                         "(PM_TEST_PID=%d) is gone" % dead.pid)
        alive = serve_lifeline.Lifeline(
            self.tmp, env={"PM_TEST_PID": str(os.getppid())})
        self.assertIsNone(alive.why_end())
        for bad in ("", "x", "0", "1", "-3"):   # never init, never nonsense
            self.assertIsNone(serve_lifeline.Lifeline(
                self.tmp, env={"PM_TEST_PID": bad}).owner, bad)
        # A server in the test process itself: its own pid is no owner.
        self.assertIsNone(serve_lifeline.Lifeline(
            self.tmp, env={"PM_TEST_PID": str(os.getpid())}).owner)

    def test_foreground_watch_only_with_a_deadline(self):
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        self.addCleanup(srv.server_close)
        self.assertIsNone(serve_lifeline.watch_foreground(
            srv, self.tmp, 0.05, env={}))
        home = os.path.join(self.tmp, "fg-home")
        os.makedirs(home)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        watch = serve_lifeline.watch_foreground(
            srv, home, 0.05, env={"PM_SERVE_MAX_S": "3600"})
        self.assertIsNotNone(watch)
        time.sleep(0.3)
        self.assertTrue(t.is_alive())
        with mock.patch("sys.stderr"):
            os.rmdir(home)
            t.join(30)
            watch.join(30)
        self.assertFalse(t.is_alive(), "the server kept serving")

    def test_foreground_watch_with_a_test_process(self):
        owner = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: owner.poll() is None and
                        (owner.kill(), owner.wait()))
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        self.addCleanup(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        watch = serve_lifeline.watch_foreground(
            srv, self.tmp, 0.05, env={"PM_TEST_PID": str(owner.pid)})
        self.assertIsNotNone(watch)
        time.sleep(0.3)
        self.assertTrue(t.is_alive())
        with mock.patch("sys.stderr"):
            owner.kill()
            owner.wait()
            t.join(30)
            watch.join(30)
        self.assertFalse(t.is_alive(), "the server outlived its test process")


class DetachedServerEndsTest(unittest.TestCase):
    """A real ``pm serve --ensure`` (detached) in a temp home."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-lifeline-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(serve_procs.stop_under, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS
               and k not in ("PM_SERVE_MAX_S", "PM_SERVE_DEADLINE")}
        env.update(HOME=os.path.join(self.tmp, "user"), PM_SECRETS="file",
                   PM_HOME=self.home, PM_DB=os.path.join(self.home, "pm.db"),
                   PM_NO_PLUGINS="1", PM_AUTO_UPDATE="0",
                   PYTHONDONTWRITEBYTECODE="1", PM_SERVE_RECHECK_S="0.2")
        env.update(extra)
        return env

    def ensure(self, **extra):
        p = subprocess.run([sys.executable, PM, "--json", "serve", "--ensure",
                            "--port", str(free_port())], cwd=self.tmp,
                           env=self.env(**extra), capture_output=True,
                           text=True, timeout=180, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_ends_when_its_home_folder_is_gone(self):
        pid = self.ensure()["pid"]
        time.sleep(1)  # several ticks with the folder there
        self.assertTrue(server._pid_alive(pid))
        shutil.rmtree(self.home)
        self.assertTrue(gone(pid), "the server outlived its home folder")

    def test_ends_at_its_deadline(self):
        pid = self.ensure(PM_SERVE_MAX_S="15")["pid"]
        self.assertTrue(gone(pid), "the server outlived its deadline")
        self.assertFalse(os.path.exists(os.path.join(self.home,
                                                     "serve.json")))
        with open(os.path.join(self.home, "serve.log")) as f:
            self.assertIn("stopping: its deadline (PM_SERVE_DEADLINE) has "
                          "passed", f.read())

    def test_ends_when_its_test_process_is_gone(self):
        # A test SIGKILLed mid-run: no cleanup, its folder stays.
        owner = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: owner.poll() is None and
                        (owner.kill(), owner.wait()))
        pid = self.ensure(PM_TEST_PID=str(owner.pid))["pid"]
        time.sleep(1)  # several ticks with its test process there
        self.assertTrue(server._pid_alive(pid))
        owner.kill()
        owner.wait()
        self.assertTrue(gone(pid, timeout=30),
                        "the server outlived its test process")
        with open(os.path.join(self.home, "serve.log")) as f:
            self.assertIn("stopping: the test process that started it",
                          f.read())

    def test_without_either_it_keeps_serving(self):
        # The user's board: folder there, no deadline (the env keeps
        # $PM_TEST_PID, this live test process, so it ends with it).
        out = self.ensure()
        time.sleep(2)  # ten ticks
        self.assertTrue(server._pid_alive(out["pid"]))
        self.assertEqual(server._info("127.0.0.1", out["port"])["pid"],
                         out["pid"])


class ServeProcsTest(unittest.TestCase):
    def test_serve_command_lines(self):
        yes = ("python3 /x/bin/pm serve --port 0",
               "/usr/bin/python3 /x/bin/pm --repo /t serve --json --detached",
               "python3 -m pmtool serve")
        no = ("python3 scripts/run_tests.py test_serve_ensure",
              "python3 /x/bin/pm status", "python3 -c pass serve",
              "/x/board-serve/bin/python3 app.py")
        for c in yes:
            self.assertTrue(serve_procs.is_serve_cmd(c), c)
        for c in no:
            self.assertFalse(serve_procs.is_serve_cmd(c), c)

    def test_only_the_named_folder(self):
        rows = [(11, "python3 /w/bin/pm --repo /t/unit-a serve --port 0"),
                (12, "python3 /w/bin/pm --repo /t/unit-ab serve --port 0"),
                (13, "python3 /t/unit-a/co/bin/pm serve --port 0"),
                (14, "python3 /w/bin/pm --repo /t/unit-a status"),
                (15, "python3 /w/bin/pm --repo /live serve --port 8765"),
                (os.getpid(), "python3 /t/unit-a/bin/pm serve")]
        self.assertEqual([p for p, _ in serve_procs.left_under(
            "/t/unit-a", rows=rows)], [11, 13])
        self.assertEqual(serve_procs.left_under(rows=rows), [])

    def test_finds_and_stops_a_real_one(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = fake_serve(os.path.join(tmp, "co"))
        self.addCleanup(p.wait)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        found = serve_procs.left_under(tmp)
        self.assertEqual([pid for pid, _ in found], [p.pid])
        # Named through its resolved path too (/var is /private/var).
        self.assertEqual(serve_procs.left_under(os.path.realpath(tmp)),
                         found)
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        self.assertEqual(serve_procs.left_under(other), [])
        self.assertEqual(serve_procs.stop_under(tmp), found)
        p.wait(30)
        self.assertEqual(serve_procs.left_under(tmp), [])


spec = importlib.util.spec_from_file_location(
    "run_tests_leak_check", os.path.join(ROOT, "scripts", "run_tests.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


class RunnerLeakCheckTest(unittest.TestCase):
    """scripts/run_tests.py fails a test process that leaves a pm serve
    naming its folder behind, and stops it."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, True)

    def test_a_left_server_fails_the_unit_and_is_stopped(self):
        started = []

        def unit(cmd, work, env, live, timeout, on_timeout):
            started.append(fake_serve(os.path.join(str(work), "tmp", "co")))
            return "", 0
        self.addCleanup(lambda: [p.kill() or p.wait() for p in started
                                 if p.poll() is None])
        with mock.patch.object(rt, "_spawn_unit", unit), \
                mock.patch.object(rt, "_FORK", None):
            label, data, _ = rt.run_unit(["test_x"], 1, self.base, "test_x")
        self.assertEqual(len(started), 1)
        leaks = [e for e in data["errors"]
                 if e[0] == "test_x (left a board server running)"]
        self.assertEqual(len(leaks), 1, data["errors"])
        self.assertIn("pid %d: " % started[0].pid, leaks[0][1])
        self.assertTrue(rt.is_bad(data))
        started[0].wait(30)  # stopped by the check

    def test_nothing_left_nothing_said(self):
        with mock.patch.object(rt, "_spawn_unit",
                               lambda *a: ("", 0)), \
                mock.patch.object(rt, "_FORK", None):
            label, data, _ = rt.run_unit(["test_x"], 1, self.base, "test_x")
        self.assertFalse([e for e in data["errors"]
                          if "left a board server" in e[0]])


if __name__ == "__main__":
    unittest.main()
