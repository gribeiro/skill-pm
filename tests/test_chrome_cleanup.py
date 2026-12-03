"""scripts/board_shots.py's headless Chrome cleans up after itself
(scripts/chrome_procs.py): its whole process tree is stopped and its temp
profile removed on close, at a normal exit, after an uncaught exception
and on SIGTERM/SIGINT/SIGHUP of the process that drives it; a sweep removes
what a killed driver left, and only that (matched by the profile directory
named in the command line, never by process name).

These run a stub Chrome (a Python script that writes DevToolsActivePort
and starts helpers, one in the browser's process group and one that left
it), so they need no Chrome. The same checks with a real Chrome run with
PM_BROWSER_TESTS=1. Every test uses its own PM_CHROME_ROOT."""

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
from pathlib import Path
from unittest import mock

from tests.test_board_leftovers_3 import BROWSER, load_shots

ROOT = Path(__file__).resolve().parent.parent

STUB = textwrap.dedent('''\
    #!%(python)s
    # A stand-in for Chrome: DevToolsActivePort, two helpers, then sleep
    # (180 s at most: a last resort, after its owner's watchdog and the sweep).
    import os, subprocess, sys, time
    args = sys.argv[1:]
    prof = [a.split("=", 1)[1] for a in args if a.startswith("--user-data-dir=")][0]
    if "--helper" in args:
        time.sleep(180)
        sys.exit(0)
    me = [sys.executable, os.path.abspath(__file__), "--helper", "--user-data-dir=" + prof]
    subprocess.Popen(me, stdin=subprocess.DEVNULL)                          # in the group
    subprocess.Popen(me + ["--left"], stdin=subprocess.DEVNULL, start_new_session=True)
    with open(os.path.join(prof, "DevToolsActivePort"), "w") as f:
        f.write("1\\n/devtools/browser/stub\\n")
    time.sleep(180)
''')

DRIVER = textwrap.dedent('''\
    import importlib.util, json, signal, sys, time, os
    sys.path.insert(0, %(root)r)
    # As a process started from a terminal: whatever the test runner
    # inherited, these signals have their usual effect.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    spec = importlib.util.spec_from_file_location("board_shots", %(shots)r)
    bs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bs)
    mode, binary = sys.argv[1], sys.argv[2]
    c = bs.Chrome(binary)
    c.wait_port(60)
    print(json.dumps({"profile": str(c.profile_dir), "pid": c.proc.pid}), flush=True)
    if mode == "raise":
        raise RuntimeError("boom")
    if mode == "wait":
        print("ready", flush=True)
        time.sleep(600)
''')

SCOPED_PS = textwrap.dedent('''\
    #!%(python)s
    import os, sys
    from pathlib import Path

    args = sys.argv[1:]
    pids = Path(%(pids)r)
    if args == ["-axww", "-o", "pid=,uid=,command="] and pids.exists():
        # Include ps itself so an empty scope still yields a valid listing.
        selected = pids.read_text().split() + [str(os.getpid())]
        args = ["-ww", "-p", ",".join(selected), *args[1:]]
    os.execv(%(ps)r, [%(ps)r, *args])
''')


def users_of(cp, profile):
    """Pids of live (not zombie) processes naming this profile."""
    return live_pids(cp.profile_pids(profile))


def live_pids(pids):
    out = []
    for pid in pids:
        st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                            text=True).stdout.strip()
        if st and not st.startswith("Z"):
            out.append(pid)
    return out


class ChromeCleanupCase(unittest.TestCase):
    def setUp(self):
        self.shots = load_shots()
        self.cp = self.shots.chrome_procs()
        self.tmp = tempfile.mkdtemp(prefix="pm-chrome-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "root")
        env = mock.patch.dict(os.environ, {"PM_CHROME_ROOT": self.root})
        env.start()
        self.addCleanup(env.stop)
        self.stub = os.path.join(self.tmp, "chrome")
        with open(self.stub, "w") as f:
            f.write(STUB % {"python": sys.executable})
        os.chmod(self.stub, 0o755)
        self.driver = os.path.join(self.tmp, "driver.py")
        with open(self.driver, "w") as f:
            f.write(DRIVER % {"root": str(ROOT), "shots": str(ROOT / "scripts" / "board_shots.py")})
        # Whatever a failing test left: only this test's root.
        self.addCleanup(self.cp.sweep, self.root)

    def binary(self):
        return self.stub

    def wait_gone(self, profile, timeout=15.0):
        """True once nothing uses the profile and the directory is gone."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not users_of(self.cp, profile) and not os.path.exists(profile):
                return True
            time.sleep(0.05)
        return False

    def wait_users(self, profile, n, timeout=15.0):
        """Return the observed pids once at least n are live."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pids = users_of(self.cp, profile)
            if len(pids) >= n:
                return pids
            time.sleep(0.05)
        return []

    def start_driver(self, mode, watchdog=True, extra_env=None):
        """The driver; without ``watchdog`` its Chrome has none
        (scripts/proc_watch.py), as when the watchdog itself was killed:
        then only the sweep can clean up."""
        env = dict(os.environ)
        # Its watchdog stopping the stub is what is tested, not a leftover
        # of this test process for scripts/run_tests.py to report.
        env.pop("PM_TEST_LEFTOVERS", None)
        if not watchdog:
            env["PM_PROC_WATCH"] = "0"
        env.update(extra_env or {})
        p = subprocess.Popen([sys.executable, self.driver, mode, self.binary()], cwd=self.tmp,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=env)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        info = json.loads(p.stdout.readline() or "{}")
        self.assertIn("profile", info, p.stderr.read() if p.poll() is not None else "")
        return p, info

    def expected_users(self):
        return 3   # the stub, its helper in the group, the one that left it

    # ------------------------------------------------ the owner cleans up

    def test_close_stops_the_tree_and_removes_the_profile(self):
        c = self.shots.Chrome(self.binary())
        c.wait_port(60)
        prof = str(c.profile_dir)
        self.assertTrue(prof.startswith(os.path.join(self.root, "pm-chrome-%d-" % os.getpid())), prof)
        rec = self.cp.read_record(prof)
        self.assertEqual((rec["owner_pid"], rec["chrome_pid"]), (os.getpid(), c.proc.pid))
        self.assertTrue(self.wait_users(prof, self.expected_users()))
        c.close()
        self.assertTrue(self.wait_gone(prof), users_of(self.cp, prof))
        c.close()   # twice is fine

    def test_context_manager(self):
        with self.assertRaises(RuntimeError):
            with self.shots.Chrome(self.binary()) as c:
                c.wait_port(60)
                prof = str(c.profile_dir)
                raise RuntimeError("boom")
        self.assertTrue(self.wait_gone(prof))

    def test_driver_exits_without_closing(self):
        p, info = self.start_driver("exit")
        self.assertEqual(p.wait(60), 0)
        self.assertTrue(self.wait_gone(info["profile"]), users_of(self.cp, info["profile"]))

    def test_driver_dies_of_an_exception(self):
        p, info = self.start_driver("raise")
        self.assertEqual(p.wait(60), 1)
        self.assertTrue(self.wait_gone(info["profile"]), users_of(self.cp, info["profile"]))

    def check_signal(self, sig, rc):
        p, info = self.start_driver("wait")
        self.assertEqual(p.stdout.readline().strip(), "ready")
        self.assertTrue(self.wait_users(info["profile"], self.expected_users()))
        p.send_signal(sig)
        self.assertEqual(p.wait(60), rc)
        self.assertTrue(self.wait_gone(info["profile"]), users_of(self.cp, info["profile"]))

    def test_sigterm(self):
        self.check_signal(signal.SIGTERM, -signal.SIGTERM)   # and it still dies of it

    def test_sighup(self):
        self.check_signal(signal.SIGHUP, -signal.SIGHUP)

    def test_sigint(self):
        self.check_signal(signal.SIGINT, -signal.SIGINT)   # KeyboardInterrupt, atexit, then the signal

    def test_sigkill_watchdog_stops_it(self):
        # Nothing in the driver runs; its watchdog stops the tree (the
        # helper that left the group too) and removes the profile.
        pids_file = None
        env = {}
        if self.binary() == self.stub:
            # The stub has a fixed process tree. Scope the watchdog's ps
            # listing to it so an unrelated unreadable Chrome elsewhere on
            # the host cannot make this profile's cleanup inconclusive.
            pids_file = Path(self.tmp, "watchdog-pids")
            ps = Path(self.tmp, "ps")
            ps.write_text(SCOPED_PS % {"python": sys.executable,
                                      "pids": str(pids_file), "ps": shutil.which("ps")})
            ps.chmod(0o755)
            env["PATH"] = self.tmp + os.pathsep + os.environ.get("PATH", os.defpath)
        p, info = self.start_driver("wait", extra_env=env)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        prof = info["profile"]
        pids = self.wait_users(prof, self.expected_users())
        self.assertTrue(pids)
        if pids_file is not None:
            pids_file.write_text(" ".join(map(str, pids)))
        p.kill()
        p.wait(60)
        self.assertTrue(self.wait_gone(prof, timeout=10.0),
                        {"profile_exists": os.path.exists(prof), "live_pids": live_pids(pids)})
        self.assertEqual(live_pids(pids), [])

    # ------------------------------------------------ the sweep

    def test_sweep_after_sigkill(self):
        p, info = self.start_driver("wait", watchdog=False)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        prof = info["profile"]
        self.assertTrue(self.wait_users(prof, self.expected_users()))
        p.kill()
        p.wait(60)
        # Nothing could clean up: everything is still there.
        self.assertTrue(os.path.isdir(prof))
        self.assertGreaterEqual(len(users_of(self.cp, prof)), self.expected_users())
        self.assertEqual([d for d, _ in self.cp.sweep(self.root, dry_run=True)], [prof])
        self.assertTrue(os.path.isdir(prof))      # a dry run changes nothing
        done = self.cp.sweep(self.root)
        self.assertEqual([d for d, _ in done], [prof])
        self.assertTrue(self.wait_gone(prof), users_of(self.cp, prof))

    def test_next_chrome_sweeps_first(self):
        p, info = self.start_driver("wait", watchdog=False)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        p.kill()
        p.wait(60)
        c = self.shots.Chrome(self.binary())
        self.addCleanup(c.close)
        self.assertTrue(self.wait_gone(info["profile"]))
        self.assertTrue(os.path.isdir(c.profile_dir))

    def test_sweep_spares_what_it_cannot_prove_is_a_leftover(self):
        # A live owner's Chrome (this process).
        c = self.shots.Chrome(self.binary())
        self.addCleanup(c.close)
        c.wait_port(60)
        live = str(c.profile_dir)
        # Directories outside the naming scheme, and a decoy process (named
        # like the stub, so like Chrome) on a profile next to a dead one's
        # whose path is the dead one's plus a suffix.
        os.makedirs(self.root, exist_ok=True)
        dead = os.path.join(self.root, "pm-chrome-%d-dead" % self.dead_pid())
        os.makedirs(dead)
        for name in ("not-ours", "pm-chrome-x-1", "pm-chrome-1"):
            os.makedirs(os.path.join(self.root, name))
        decoy_dir = dead + "-other"
        os.makedirs(decoy_dir)
        decoy = subprocess.Popen([self.stub, "--helper", "--user-data-dir=" + decoy_dir],
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: (decoy.kill(), decoy.wait()))
        self.assertTrue(self.wait_users(decoy_dir, 1))
        done = self.cp.sweep(self.root)
        self.assertEqual(done, [(dead, [])])
        self.assertIsNone(decoy.poll())
        self.assertTrue(os.path.isdir(live))
        self.assertEqual(len(users_of(self.cp, live)), self.expected_users())
        self.assertEqual(sorted(os.listdir(self.root)),
                         sorted([os.path.basename(live), os.path.basename(decoy_dir),
                                 "not-ours", "pm-chrome-x-1", "pm-chrome-1"]))

    def test_owner_identity(self):
        os.makedirs(self.root, exist_ok=True)
        me = os.getpid()
        path = os.path.join(self.root, "pm-chrome-%d-abc" % me)
        os.makedirs(path)
        self.assertTrue(self.cp.owner_alive(path, me))          # no record: the pid decides
        self.cp._write_record(path, {"owner_pid": me, "owner_started": self.cp.start_time(me)})
        self.assertTrue(self.cp.owner_alive(path, me))
        # The pid now belongs to a process that started at another time.
        self.cp._write_record(path, {"owner_pid": me, "owner_started": "Thu Jan  1 00:00:00 1970"})
        self.assertFalse(self.cp.owner_alive(path, me))
        self.assertFalse(self.cp.owner_alive(path, self.dead_pid()))

    def test_exact_profile_match(self):
        u = self.cp.uses_profile
        self.assertTrue(u("chrome --user-data-dir=/r/pm-chrome-1-a about:blank", "/r/pm-chrome-1-a"))
        self.assertTrue(u("chrome --user-data-dir=/r/pm-chrome-1-a", "/r/pm-chrome-1-a"))
        self.assertFalse(u("chrome --user-data-dir=/r/pm-chrome-1-ab about:blank", "/r/pm-chrome-1-a"))
        self.assertFalse(u("Google Chrome --type=renderer", "/r/pm-chrome-1-a"))

    def test_flags(self):
        flags = self.shots.Chrome.FLAGS
        self.assertIn("--use-mock-keychain", flags)
        self.assertIn("--password-store=basic", flags)

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class RealChromeCleanup(ChromeCleanupCase):
    """The owner-side checks with a real headless Chrome and a temp HOME
    (which hung on the first navigation before --use-mock-keychain)."""

    def setUp(self):
        super().setUp()
        if not self.shots.find_chrome():
            self.skipTest("Chrome not found")
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = mock.patch.dict(os.environ, {"HOME": home})
        env.start()
        self.addCleanup(env.stop)

    def binary(self):
        return self.shots.find_chrome()

    def expected_users(self):
        return 2   # the browser and at least one helper

    def test_navigates_with_a_temp_home(self):
        with self.shots.Chrome(self.binary()) as c:
            c.wait_port(60)
            ws = self.shots.WebSocket(c.page_ws_url(30), timeout=30)
            try:
                cdp = self.shots.CDP(ws)
                cdp.call("Page.enable")
                cdp.navigate("data:text/html,<title>ok</title><p>hi")
                end = time.monotonic() + 30
                while time.monotonic() < end and cdp.evaluate("document.title") != "ok":
                    time.sleep(0.05)
                self.assertEqual(cdp.evaluate("document.title"), "ok")
            finally:
                ws.close()

    # Stub-only shapes.
    test_sweep_spares_what_it_cannot_prove_is_a_leftover = None
    test_owner_identity = None
    test_exact_profile_match = None
    test_flags = None


if __name__ == "__main__":
    unittest.main()
