"""The detached board server restarts itself when its code on disk changes
(``pmtool/serve_handover.py``), ``pm merge`` restarts it from a fresh
process (``pmtool/board_refresh.py``), and a checkout is "busy" while
``pm merge`` works in it (``pmtool/checkout_lock.py``).

The end-to-end tests copy ``pmtool/`` and ``bin/`` into a temp git
checkout and run servers from there, so a test can change "the code on
disk" without touching this checkout. Every server runs on a temp PM_DB
(the state dir is the test's temp dir) and a free port; cleanup stops only
the pids these tests started. No fixed sleeps: every wait is for a
condition, with a generous timeout for a loaded machine.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from pmtool import checkout_lock, gitops, serve_presence, server
from tests import serve_procs
from tests.test_cli import CLITestCase
from tests.test_serve_ensure import free_port

REPO = os.path.dirname(os.path.dirname(os.path.abspath(server.__file__)))
WAIT_S = 90  # a hand-over is a Python start-up; a loaded machine is slow
GIT_ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com",
          "-c", "commit.gpgsign=false"]


def wait_for(fn, what, timeout=WAIT_S):
    """``fn()``'s first truthy value, polling; AssertionError on timeout."""
    deadline = time.monotonic() + timeout
    while True:
        v = fn()
        if v:
            return v
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for " + what)
        time.sleep(0.05)


def git(path, *args):
    return subprocess.run(["git", "-C", path] + GIT_ID + list(args),
                          check=True, capture_output=True,
                          text=True).stdout.strip()


# ---------------------------------------------------------------- the lock

class TestCheckoutLock(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("co")
        self.gd = checkout_lock.git_dir(self.repo)

    def other_process_sees(self):
        """unsettled() as another process sees it (flock is per process
        here, so ask a child)."""
        code = ("import sys; sys.path.insert(0, %r); from pmtool import "
                "checkout_lock; print(checkout_lock.unsettled(%r))"
                % (REPO, self.gd))
        out = subprocess.run([sys.executable, "-I", "-c", code],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_settled(self):
        self.assertIsNone(checkout_lock.unsettled(self.gd))
        self.assertIsNone(checkout_lock.unsettled(None))  # not git
        self.assertIsNone(checkout_lock.git_dir(self.plain))

    def test_busy_while_held_reentrant_and_released(self):
        with checkout_lock.busy(self.repo, "pm merge x"):
            with checkout_lock.busy(self.repo):
                self.assertEqual(self.other_process_sees(),
                                 "pm merge is working in the checkout")
            self.assertEqual(self.other_process_sees(),
                             "pm merge is working in the checkout")
        self.assertEqual(self.other_process_sees(), "None")

    def test_git_operations_half_done(self):
        for name, why in (("MERGE_HEAD", "a git merge is in progress"),
                          ("index.lock", "git is writing the index"),
                          ("rebase-merge", "a git rebase is in progress")):
            with self.subTest(name=name):
                path = os.path.join(self.gd, name)
                open(path, "w").close()
                try:
                    self.assertEqual(checkout_lock.unsettled(self.gd), why)
                finally:
                    os.unlink(path)

    def test_merge_in_checkout_holds_it_through_tests_and_rollback(self):
        """With merge.test_in_checkout the tests run on the merge in the
        checkout, and a failure resets it: busy all along."""
        seen = os.path.join(self.tmp, "seen.txt")
        probe = os.path.join(self.tmp, "probe.py")
        with open(probe, "w") as f:
            f.write("import sys; sys.path.insert(0, %r)\n"
                    "from pmtool import checkout_lock\n"
                    "open(%r, 'a').write(str(checkout_lock.unsettled(%r))"
                    " + '\\n')\nsys.exit(int(sys.argv[1]))\n"
                    % (REPO, seen, self.gd))
        for rc in (0, 1):
            with self.subTest(tests_pass=not rc):
                git(self.repo, "checkout", "-q", "-b", "b%d" % rc, "main")
                with open(os.path.join(self.repo, "f%d" % rc), "w") as f:
                    f.write("x\n")
                git(self.repo, "add", "-A")
                git(self.repo, "commit", "-qm", "b%d" % rc)
                git(self.repo, "checkout", "-q", "main")
                cmd = "%s -I %s %d" % (sys.executable, probe, rc)
                try:
                    gitops.merge_branch(self.repo, "main", "b%d" % rc,
                                        test_cmd=cmd, test_in_checkout=True,
                                        keep_branch=True)
                except gitops.MergeError:
                    self.assertTrue(rc)
                self.assertIsNone(checkout_lock.unsettled(self.gd))
        with open(seen) as f:
            self.assertEqual(f.read().split("\n")[:2],
                             ["pm merge is working in the checkout"] * 2)


# ---------------------------------------------------------------- servers

class CopyCase(CLITestCase):
    """A copy of the package in a temp git checkout, with servers run from
    it; the knobs make the watcher quick."""

    RECHECK = "0.2"
    SETTLE = "0.4"

    def setUp(self):
        super().setUp()
        os.environ.pop("PM_HOME", None)
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = mock.patch.dict(os.environ, {
            "HOME": home, "PM_SERVE_RECHECK_S": self.RECHECK,
            "PM_SERVE_SETTLE_S": self.SETTLE})
        env.start()
        self.addCleanup(env.stop)
        self.co = os.path.join(self.tmp, "co")
        os.makedirs(self.co)
        skip = shutil.ignore_patterns("__pycache__", ".*")
        shutil.copytree(os.path.join(REPO, "pmtool"),
                        os.path.join(self.co, "pmtool"), ignore=skip)
        shutil.copytree(os.path.join(REPO, "bin"),
                        os.path.join(self.co, "bin"), ignore=skip)
        with open(os.path.join(self.co, ".gitignore"), "w") as f:
            f.write("__pycache__/\n")
        git(self.co, "init", "-q", "-b", "main")
        git(self.co, "config", "pm.project", "co")
        git(self.co, "add", "-A")
        git(self.co, "commit", "-qm", "init")
        self.pids = set()
        self.addCleanup(self._stop_mine)

    def _stop_mine(self):
        st = server.read_state() or {}
        if st.get("pid"):
            self.pids.add(st["pid"])
        for p in serve_presence.running(self.tmp):
            if p.get("pid"):
                self.pids.add(p["pid"])
        for pid in self.pids:
            if server._pid_alive(pid) and server._is_serve_process(pid):
                server._terminate(pid)
        serve_procs.stop_under(self.tmp)  # any other naming this folder

    def pm(self, *argv, check=True):
        p = subprocess.run([sys.executable, os.path.join(self.co, "bin",
                                                         "pm")] + list(argv),
                           cwd=self.co, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        if check:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def ensure(self):
        out = json.loads(self.pm("--json", "serve", "--ensure", "--port",
                                 str(free_port())).stdout)
        self.port = out["port"]
        self.pids.add(out["pid"])
        return out

    def get(self, path, timeout=30):
        res = server._probe("127.0.0.1", self.port, path, timeout=timeout)
        return res[1] if res and res[0] == 200 else None

    def info(self):
        i = self.get("/api/info")
        if i and i.get("pid"):
            self.pids.add(i["pid"])
        return i

    def token(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request("GET", "/")
            body = conn.getresponse().read().decode()
        finally:
            conn.close()
        return re.search(r'name="pm-write-token" content="([^"]+)"',
                         body).group(1)

    def disk(self):
        return server.code_fingerprint(os.path.join(self.co, "pmtool"))

    def change(self, rel="static/stale.js", text="\n// changed\n"):
        with open(os.path.join(self.co, "pmtool", rel), "a") as f:
            f.write(text)
        return self.disk()

    def moved_to(self, build):
        def f():
            i = self.info()
            return i if i and i.get("build") == build else None
        return f


class TestSelfRestart(CopyCase):
    def test_code_change_hands_over_on_the_same_port_and_token(self):
        first = self.ensure()
        token = self.token()
        self.assertTrue(self.info()["self_restart"])
        # Sample the port and the presence records all through the
        # hand-over: the port always answers, a board is always running.
        stop, gaps, empty = threading.Event(), [], []

        def sample():
            while not stop.is_set():
                if self.get("/api/projects", timeout=20) is None:
                    gaps.append(time.monotonic())
                if not serve_presence.running(self.tmp):
                    empty.append(time.monotonic())
        t = threading.Thread(target=sample, daemon=True)
        t.start()
        try:
            new_build = self.change()
            new = wait_for(self.moved_to(new_build), "the new build")
            wait_for(lambda: not server._pid_alive(first["pid"]),
                     "the old server to exit")
        finally:
            stop.set()
            t.join(30)
        self.assertNotEqual(new["pid"], first["pid"])
        self.assertEqual(new["url"], first["url"])
        self.assertEqual(self.token(), token)  # open pages keep writing
        self.assertEqual(gaps, [])
        self.assertEqual(empty, [])
        st = server.read_state()
        self.assertEqual((st["pid"], st["port"]), (new["pid"], self.port))
        self.assertEqual([p["pid"] for p in serve_presence.running(self.tmp)],
                         [new["pid"]])
        # A write with the token the page already had.
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request("PUT", "/api/prefs", json.dumps(
                {"scope": "global", "key": "board.x", "value": 1}),
                {"Content-Type": "application/json", "X-PM-Token": token,
                 "Host": "127.0.0.1:%d" % self.port})
            resp = conn.getresponse()
            body = resp.read()
        finally:
            conn.close()
        self.assertEqual(resp.status, 200, body)
        b = self.get("/api/build")
        self.assertEqual((b["stale"], b["restart_error"]), (False, None))

    def test_mid_merge_checkout_waits_until_settled(self):
        first = self.ensure()
        with checkout_lock.busy(self.co, "a test's merge"):
            new_build = self.change()
            b = wait_for(lambda: (self.get("/api/build") or {}).get("waiting")
                         and self.get("/api/build"), "waiting")
            self.assertEqual(b["waiting"],
                             "pm merge is working in the checkout")
            self.assertEqual((b["stale"], b["attempts"]), (True, 0))
            # pm merge's own request (SIGUSR1) is refused too, with why.
            rc = self.pm("--json", "serve", "--refresh", check=False)
            self.assertNotEqual(rc.returncode, 0)
            self.assertIn("once the checkout is settled", rc.stderr)
            self.assertEqual(self.info()["pid"], first["pid"])
        wait_for(self.moved_to(new_build), "the hand-over after the merge")

    def test_git_merge_head_waits_too(self):
        first = self.ensure()
        gd = checkout_lock.git_dir(self.co)
        with open(os.path.join(gd, "MERGE_HEAD"), "w") as f:
            f.write(git(self.co, "rev-parse", "HEAD") + "\n")
        new_build = self.change()
        wait_for(lambda: (self.get("/api/build") or {}).get("waiting")
                 == "a git merge is in progress", "waiting")
        self.assertEqual(self.info()["pid"], first["pid"])
        os.unlink(os.path.join(gd, "MERGE_HEAD"))
        wait_for(self.moved_to(new_build), "the hand-over")

    def test_broken_new_build_keeps_the_old_server(self):
        first = self.ensure()
        good = os.path.join(self.co, "pmtool", "routes", "core.py")
        with open(good) as f:
            text = f.read()
        self.change("routes/core.py", "\ndef (\n")
        b = wait_for(lambda: (self.get("/api/build") or {}).get(
            "restart_error") and self.get("/api/build"), "restart_error")
        self.assertIn("SyntaxError", b["restart_error"])
        self.assertIn("pmtool/routes/core.py, line", b["restart_error"])
        self.assertEqual(b["stale"], True)
        self.assertEqual(self.info()["pid"], first["pid"])  # still serving
        self.assertEqual([p["pid"] for p in serve_presence.running(self.tmp)],
                         [first["pid"]])  # the failed successor is gone
        # Fixed: back to the old code, nothing to restart.
        with open(good, "w") as f:
            f.write(text)
        wait_for(lambda: (self.get("/api/build") or {}).get("stale") is False
                 and self.get("/api/build"), "current again")
        b = self.get("/api/build")
        self.assertIsNone(b["restart_error"])
        self.assertEqual(self.info()["pid"], first["pid"])

    def test_foreground_server_never_restarts_itself(self):
        self.port = free_port()
        proc = subprocess.Popen(
            [sys.executable, os.path.join(self.co, "bin", "pm"), "serve",
             "--port", str(self.port)], cwd=self.co,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        first = wait_for(self.info, "the server")
        self.assertFalse(first["self_restart"])
        self.change()
        b = wait_for(lambda: (self.get("/api/build") or {}).get("stale")
                     and self.get("/api/build"), "stale")
        self.assertEqual((b["self_restart"], b["restarting"]), (False, False))
        self.assertEqual(self.info()["pid"], proc.pid)
        self.assertIsNone(proc.poll())


class TestBuildAnswerIsConsistent(CopyCase):
    """The flake in test_broken_new_build_keeps_the_old_server: /api/build
    read the disk itself but took restart_error from the watcher's last
    tick, so once the file was fixed it said "not stale" next to the old
    error until the next tick (a loaded machine delays it). A slow watcher
    makes that gap wide: the first answer after the fix must be clean."""

    RECHECK = "30"  # the watcher ticks only when /api/build wakes it

    def test_fixed_build_clears_the_error_in_the_same_answer(self):
        first = self.ensure()
        good = os.path.join(self.co, "pmtool", "routes", "core.py")
        with open(good) as f:
            text = f.read()
        self.change("routes/core.py", "\ndef (\n")
        wait_for(lambda: (self.get("/api/build") or {}).get("restart_error"),
                 "restart_error")
        self.assertEqual(self.info()["pid"], first["pid"])
        # Not a wait for a condition: it lets the watcher finish the tick
        # the last poll woke and go back to its 30 s wait, so the old code
        # would fail here. The fixed code passes whatever the timing.
        time.sleep(0.5)
        with open(good, "w") as f:
            f.write(text)
        b = self.get("/api/build")
        self.assertEqual((b["stale"], b["restart_error"], b["failed_build"]),
                         (False, None, None))


class TestMergeRestartsFromAFreshProcess(CopyCase):
    """Today's failure: a merge adds a module that imports a new name from
    a module the merging ``pm`` already loaded."""

    RECHECK = "3600"  # only pm merge's own request moves the server

    def branch(self, files):
        git(self.co, "checkout", "-q", "-b", "pm/feat", "main")
        for rel, text in files.items():
            path = os.path.join(self.co, rel)
            with open(path, "a") as f:
                f.write(text)
        git(self.co, "add", "-A")
        git(self.co, "commit", "-qm", "feat")
        git(self.co, "checkout", "-q", "main")
        self.pm("project", "set", "--base", "main")
        self.pm("task", "add", "feat", "Feature")
        self.pm("task", "move", "feat", "review", "--branch", "pm/feat")

    def merge(self):
        p = self.pm("--json", "merge", "feat", "--no-tests", check=False)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_new_module_importing_a_new_name(self):
        first = self.ensure()
        self.branch({
            "pmtool/hosts.py": '\nNEW_NAME = "PM_NEW"\n',
            "pmtool/newfeat.py": "from pmtool import hosts\n"
                                 "ENV = hosts.NEW_NAME\n",
            "pmtool/routes/newfeat.py":
                "from pmtool import newfeat\n"
                "from pmtool.routes import route\n\n\n"
                '@route("GET", "newfeat", doc="test")\n'
                "def newfeat_route(req):\n"
                '    return {"env": newfeat.ENV}\n'})
        d = self.merge()
        b = d["board"]
        self.assertEqual(b["restarted"], True, b)
        self.assertEqual(b["url"], first["url"])
        self.assertIn("differs from the code on disk", b["reason"])
        new = self.info()
        self.assertNotEqual(new["pid"], first["pid"])
        self.assertEqual(new["build"], self.disk())
        self.assertEqual(self.get("/api/newfeat"), {"env": "PM_NEW"})

    def test_new_code_that_cannot_start_is_a_warning(self):
        first = self.ensure()
        self.branch({"pmtool/routes/broken.py": "def (\n"})
        d = self.merge()
        b = d["board"]
        self.assertEqual(b["restarted"], False)
        self.assertIn("could not be restarted after the merge", b["error"])
        self.assertIn("SyntaxError", b["error"])
        self.assertTrue(any("could not be restarted" in w
                            for w in d["warnings"]))
        self.assertEqual(self.info()["pid"], first["pid"])  # still serving

    def test_text_output(self):
        self.ensure()
        self.branch({"pmtool/static/feat.txt": "x\n"})
        p = self.pm("merge", "feat", "--no-tests")
        self.assertIn("restarted the board server at http://127.0.0.1:%d/"
                      % self.port, p.stdout)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
TIMING = ("window.pmRefreshTiming = {pollMs: 300, retryMs: 200, "
          "staleMs: 1500, idleMs: 300, safeMs: 200};"
          # Remember any banner the page ever showed, across reloads.
          "new MutationObserver(function () {"
          " var b = document.querySelector('.stale-banner');"
          " if (b) sessionStorage.setItem('saw-banner', b.textContent);"
          " var u = document.querySelector('.refresh-ready.updating');"
          " if (u) sessionStorage.setItem('saw-updating', u.textContent);"
          "}).observe(document, {childList: true,"
          " subtree: true});")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPageInChrome(CopyCase):
    """The page follows a hand-over by itself: no banner, typed text kept;
    the banner only when the new code fails to start."""

    SETTLE = "1.5"  # long enough for the page to see "Updating the board…"

    def setUp(self):
        super().setUp()
        from tests.test_board_leftovers_3 import load_shots
        self.shots = shots = load_shots()
        if not shots.find_chrome():
            self.skipTest("Chrome not found")
        from pmtool import db
        conn = db.connect(self.dbfile)
        try:
            shots.seed(conn, 12)
        finally:
            conn.close()
        self.first = self.ensure()
        chrome = shots.Chrome(shots.find_chrome())
        self.addCleanup(chrome.close)
        chrome.wait_port()
        ws = shots.WebSocket(chrome.page_ws_url())
        self.addCleanup(ws.close)
        self.cdp = shots.CDP(ws)
        self.cdp.call("Page.enable")
        self.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=TIMING)
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=1280,
                      height=800, deviceScaleFactor=1, mobile=False)
        self.cdp.call("Page.navigate", url=self.first["url"])
        shots.wait_rendered(self.cdp)
        self.js("window.__samePage = 1")

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def page_wait(self, expr, what):
        def f():
            try:
                return self.js(expr)
            except self.shots.ShotError:
                return None  # the page is reloading
        return wait_for(f, what)

    def shot(self, name):
        out = os.environ.get("PM_SHOTS_DIR")
        if out:
            import base64
            data = self.cdp.call("Page.captureScreenshot",
                                 format="png")["data"]
            with open(os.path.join(out, name + ".png"), "wb") as f:
                f.write(base64.b64decode(data))

    def test_page_reloads_onto_the_new_build_without_the_banner(self):
        build = self.change()
        wait_for(self.moved_to(build), "the hand-over")
        self.page_wait("sessionStorage.getItem('pm-board-reloaded-for') === "
                       "%r && !window.__samePage && document.getElementById("
                       "'live').dataset.state === 'live'" % build,
                       "the page on the new build")
        self.shot("self-restart-reloaded")
        self.assertIsNone(self.js("sessionStorage.getItem('saw-banner')"))
        self.assertEqual(self.js("sessionStorage.getItem('saw-updating')"),
                         "Updating the board\u2026")
        self.assertFalse(self.js("!!document.querySelector('.stale-banner')"))

    def test_typed_text_in_an_open_dialog_is_kept(self):
        self.js("import('/create.js').then(function (m) { m.openCreate(); })")
        self.page_wait("document.getElementById('create').open",
                       "the new-task dialog")
        self.cdp.call("Input.insertText", text="Half-typed task")
        build = self.change()
        wait_for(self.moved_to(build), "the hand-over")
        note = self.page_wait(
            "(function () { var n = document.querySelector("
            "'.refresh-ready:not(.updating)'); return n && n.textContent; })()",
            "the new-version note")
        self.assertIn("A new version of the board is ready.", note)
        self.shot("self-restart-note-in-dialog")
        self.assertEqual(self.js("window.__samePage"), 1)  # not reloaded
        self.assertEqual(self.js("document.getElementById('create-title')"
                                 ".value"), "Half-typed task")
        self.assertIsNone(self.js("sessionStorage.getItem('saw-banner')"))
        # The page still writes with the token it had.
        status = self.js("fetch('/api/prefs', {method: 'PUT', headers: "
                         "{'Content-Type': 'application/json', 'X-PM-Token':"
                         " document.querySelector('meta[name=pm-write-token]')"
                         ".content}, body: JSON.stringify({scope: 'global', "
                         "key: 'board.x', value: 1})}).then(function (r) "
                         "{ return r.status; })")
        self.assertEqual(status, 200)

    def test_banner_says_why_when_the_new_code_cannot_start(self):
        self.change("routes/core.py", "\ndef (\n")
        text = self.page_wait(
            "(function () { var b = document.querySelector('.stale-banner');"
            " return b && b.textContent; })()", "the banner")
        self.shot("self-restart-failed-banner")
        self.assertIn("The board server could not move to the new code and "
                      "still runs the old code: the new code exited with "
                      "status 1: SyntaxError", text)
        self.assertIn("SyntaxError", text)
        self.assertIn("pm serve --ensure", text)
        self.assertEqual(self.js("window.__samePage"), 1)


class TestHandoverPieces(unittest.TestCase):
    def test_read_handover_rejects_bad_data(self):
        import io
        from pmtool import serve_handover as sh
        good = {"fd": 3, "ready_fd": 4, "token": "t", "build": "b"}
        self.assertEqual(sh.read_handover(io.StringIO(json.dumps(good))),
                         good)
        for bad in ({}, {"fd": "3", "ready_fd": 4, "token": "t"}, []):
            with self.assertRaises(ValueError):
                sh.read_handover(io.StringIO(json.dumps(bad)))

    def test_log_reason_is_one_line(self):
        import tempfile
        from pmtool import serve_handover as sh
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("old line\nTraceback (most recent call last):\n"
                    '  File "%s/pmtool/x.py", line 3, in <module>\n'
                    "    def (\nSyntaxError: invalid syntax\n"
                    % os.path.dirname(server.PKG_DIR))
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(sh._log_since(f.name, len("old line\n")),
                         "SyntaxError: invalid syntax (pmtool/x.py, line 3)")

    def test_signal_only_for_servers_that_handle_it(self):
        # SIGUSR1's default action ends a process: only a server whose
        # /api/info says self_restart gets it.
        with mock.patch.object(server, "_info", return_value={
                "build": "x", "pid": 1}), \
                mock.patch.object(server, "_restart",
                                  return_value={"url": "u"}) as restart, \
                mock.patch("os.kill") as kill:
            server._reuse_or_restart({"host": "127.0.0.1", "port": 1,
                                      "pid": 1}, "/db")
        restart.assert_called_once()
        self.assertFalse([c for c in kill.call_args_list
                          if c.args[1:] == (signal.SIGUSR1,)])


if __name__ == "__main__":
    unittest.main()
