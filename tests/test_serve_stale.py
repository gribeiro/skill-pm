"""A board server that runs older code than the checkout.

``code_fingerprint()`` / ``/api/info``'s ``build``, ``pm serve --ensure``
restarting a stale server, ``--status`` reporting ``stale``, and the page's
``/stale.js``. Temp PM_DB / state dirs and free ports only.
"""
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

from pmtool import server
from tests.test_serve_ensure import EnsureTestCase, free_port
from tests.test_server import ServerTestCase

REPO = os.path.dirname(os.path.dirname(os.path.abspath(server.__file__)))

# A pm board server from before builds existed: /api/info has no "build".
OLD_SERVER = """
from pmtool import routes, server
info = routes.find("GET", "info")
orig = info.handler
def old_info(req):
    data = dict(orig(req))
    del data["build"]
    return data
info.handler = old_info
srv = server.BoardServer("127.0.0.1", %d)
srv.quiet = True
import os, threading, time
def orphaned(parent=os.getppid()):  # ends with its test process
    while os.getppid() == parent:
        time.sleep(1)
    os._exit(0)
threading.Thread(target=orphaned, daemon=True).start()
srv.serve_forever()
"""


class TestFingerprint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pkg = os.path.join(tmp.name, "pmtool")
        shutil.copytree(server.PKG_DIR, self.pkg,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def fp(self):
        return server.code_fingerprint(self.pkg)

    def touch(self, rel, text):
        path = os.path.join(self.pkg, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write(text)

    def test_stable_and_short(self):
        first = self.fp()
        self.assertRegex(first, r"^[0-9a-f]{12}$")
        self.assertEqual(self.fp(), first)
        # Same code at another path: same build.
        self.assertEqual(server.code_fingerprint(server.PKG_DIR), first)

    def test_ignores_pycache_and_other_files(self):
        first = self.fp()
        self.touch("__pycache__/x.cpython-312.pyc", "junk")
        self.touch("static/__pycache__/y.pyc", "junk")
        self.touch("notes.txt", "not code")
        self.touch("static/.DS_Store", "junk")
        self.assertEqual(self.fp(), first)

    def test_changes_with_the_code(self):
        seen = {self.fp()}
        for rel, text in (("server.py", "\n# changed\n"),
                          ("static/app.css", "\n/* changed */\n"),
                          ("static/new.js", "// new file\n"),
                          ("newmod.py", "X = 1\n")):
            with self.subTest(changed=rel):
                self.touch(rel, text)
                now = self.fp()
                self.assertNotIn(now, seen)
                seen.add(now)

    def test_rename_changes_it(self):
        first = self.fp()
        os.rename(os.path.join(self.pkg, "static", "app.css"),
                  os.path.join(self.pkg, "static", "app2.css"))
        self.assertNotEqual(self.fp(), first)


class TestInfoAndStaticScript(ServerTestCase):
    def test_info_has_build(self):
        resp, data = self.request("GET", "/api/info")
        self.assertEqual(resp.status, 200)
        info = json.loads(data)
        self.assertEqual(info["build"], server.code_fingerprint())
        self.assertEqual(info["pid"], os.getpid())

    def test_stale_js_is_served_and_loaded(self):
        resp, js = self.request("GET", "/stale.js")
        self.assertEqual(resp.status, 200)
        self.assertRegex(resp.getheader("Content-Type"),
                         r"^(text|application)/javascript; charset=utf-8$")
        self.assertIn(b"/api/info", js)
        self.assertIn(b"pm serve --ensure", js)
        _, html = self.request("GET", "/")
        self.assertIn(b'<script src="/stale.js"></script>', html)
        # After the page's own script, so app code exists when it runs.
        self.assertGreater(html.index(b"/stale.js"), html.index(b"/app.js"))


class TestEnsureRestartsStale(EnsureTestCase):
    def old_server(self, port):
        env = dict(os.environ, PYTHONPATH=REPO)
        # Run as `.../pm serve`, the command line of a real old server (pm
        # only adopts or stops a process whose command line is pm serve).
        script = os.path.join(self.tmp, "old", "pm")
        os.makedirs(os.path.dirname(script), exist_ok=True)
        with open(script, "w") as f:
            f.write(OLD_SERVER % port)
        proc = subprocess.Popen([sys.executable, script, "serve", "--port",
                                 str(port)], env=env, stdin=subprocess.DEVNULL)
        # Reap it as soon as it exits, so a zombie never looks alive.
        threading.Thread(target=proc.wait, daemon=True).start()
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        deadline = time.monotonic() + 10
        while not server._healthy("127.0.0.1", port):
            self.assertIsNone(proc.poll(), "old server exited")
            self.assertLess(time.monotonic(), deadline, "old server slow")
            time.sleep(0.05)
        return proc

    def gone(self, pid):
        deadline = time.monotonic() + 5
        while server._pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        return not server._pid_alive(pid)

    def test_current_server_is_reused(self):
        first = self.ensure()
        self.assertEqual(first["restarted"], False)
        self.assertNotIn("reason", first)
        again = self.ensure()
        self.assertEqual(again["reused"], True)
        self.assertEqual(again["restarted"], False)
        self.assertEqual(again["pid"], first["pid"])

    def test_restarts_a_server_with_another_build(self):
        first = self.ensure()
        self.assertEqual(self.api(first["url"], "/api/info")["build"],
                         server.code_fingerprint())
        # The checkout moved on since that server started.
        with mock.patch.object(server, "code_fingerprint",
                               return_value="0" * 12):
            out = self.ensure()
        self.assertEqual(out["restarted"], True)
        self.assertEqual(out["reused"], False)
        self.assertIn("differs from the code on disk", out["reason"])
        self.assertEqual(out["port"], first["port"])
        self.assertNotEqual(out["pid"], first["pid"])
        self.assertTrue(self.gone(first["pid"]), "old server left running")
        self.assertEqual(self.state()["pid"], out["pid"])
        self.assertEqual(self.api(out["url"], "/api/info")["pid"], out["pid"])
        # The new server is current: reused from now on.
        again = self.ensure()
        self.assertEqual((again["reused"], again["restarted"]), (True, False))
        self.assertEqual(again["pid"], out["pid"])

    def test_text_output_says_restarted(self):
        first = self.ensure()
        with mock.patch.object(server, "code_fingerprint",
                               return_value="0" * 12):
            # The recorded server's port: were it ever forgotten, the
            # default 8765 would mean the user's own board.
            rc, out, err = self.run_pm("serve", "--ensure", "--port",
                                       str(first["port"]))
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), first["url"])  # stdout: just the URL
        self.assertIn("restarted the board server", err)

    def test_server_without_build_is_stale(self):
        port = free_port()
        old = self.old_server(port)
        info = server._info("127.0.0.1", port)
        self.assertEqual(info["pid"], old.pid)
        self.assertNotIn("build", info)
        out = self.ensure(port=port)  # adopted, then found stale
        self.assertEqual(out["restarted"], True)
        self.assertIn("no build", out["reason"])
        self.assertEqual(out["port"], port)
        self.assertNotEqual(out["pid"], old.pid)
        self.assertTrue(self.gone(old.pid), "old server left running")
        self.assertEqual(self.api(out["url"], "/api/info")["build"],
                         server.code_fingerprint())

    def test_never_stops_an_unidentified_process(self):
        # The recorded pid is alive but isn't a pm serve; the port is served
        # by a board in this test process. Stale, yet nothing gets killed.
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        sleeper = subprocess.Popen([sys.executable, "-c",
                                    "import time; time.sleep(30)"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        with open(self.state_file, "w") as f:
            json.dump(server._state_for(sleeper.pid, "127.0.0.1", srv.port,
                                        self.dbfile), f)
        with mock.patch.object(server, "code_fingerprint",
                               return_value="0" * 12):
            out, err = self.pm_fail("serve", "--ensure")
        self.assertIn("left alone", err)
        self.assertIsNone(sleeper.poll())
        self.assertTrue(server._healthy("127.0.0.1", srv.port))


class TestStatusStale(EnsureTestCase):
    def test_status_reports_stale(self):
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["stale"], st["build"]),
                         (False, False, None))
        out = self.ensure()
        st = self.j("serve", "--status")
        self.assertEqual(st["stale"], False)
        self.assertEqual(st["build"], server.code_fingerprint())
        self.assertNotIn("older code", self.ok("serve", "--status"))
        with mock.patch.object(server, "code_fingerprint",
                               return_value="0" * 12):
            st = self.j("serve", "--status")
            text = self.ok("serve", "--status")
        self.assertEqual(st["stale"], True)
        self.assertEqual(st["pid"], out["pid"])
        self.assertIn("differs", st["reason"])
        self.assertIn("older code", text)
        # --status only reports; the server is untouched.
        self.assertTrue(server._pid_alive(out["pid"]))


if __name__ == "__main__":
    unittest.main()
