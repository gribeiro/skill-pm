"""``pm serve --ensure / --stop / --status``: a detached board server.

Every test uses a temp PM_DB (so the state dir is a temp dir too) and free
ports, and stops whatever it started in cleanup.
"""
import json
import os
import random
import socket
import subprocess
import sys
import time
import unittest
from unittest import mock

from pmtool import db, server
from tests import serve_procs
from tests.test_cli import CLITestCase


# Ports the tests pick from: below the kernel's ephemeral range (macOS
# 49152-65535, Linux 32768-60999). A port from bind(("127.0.0.1", 0)) is
# the kernel's next ephemeral port (macOS hands them out in order), so the
# ports right after it are the next ones every other process on the machine
# gets for its own connections and servers: under a parallel suite another
# test or `pm serve` took them between the pick and the bind (or all of
# them, for "the next port").
PORT_LO, PORT_HI = 20000, 32000


def _bindable(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def free_port(run=1):
    """A port that is free now, with the ``run - 1`` ports after it free
    too, picked at random outside the ephemeral range (see PORT_LO)."""
    rng = random.SystemRandom()
    for _ in range(500):
        base = rng.randrange(PORT_LO, PORT_HI - run)
        if all(_bindable(p) for p in range(base, base + run)):
            return base
    raise unittest.SkipTest("no run of %d free ports" % run)


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class EnsureTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("PM_HOME", None)
        self.state_file = os.path.join(self.tmp, "serve.json")
        self.addCleanup(self._stop_all)

    def _stop_all(self):
        try:
            server.stop_server()
        except Exception:
            pass
        for pid in list(server._CHILDREN):
            server._terminate(pid)
        # And any other pm serve naming this test's folder (a successor, a
        # server whose start was cut short): by its command line.
        serve_procs.stop_under(self.tmp)

    def ensure(self, *extra, port=None):
        port = free_port() if port is None else port
        return self.j("serve", "--ensure", "--port", str(port), *extra)

    def state(self):
        with open(self.state_file) as f:
            return json.load(f)

    def api(self, url, path):
        port = int(url.rstrip("/").rsplit(":", 1)[1])
        # A test's own request: a loaded machine can take over the 1 s
        # health-check timeout to answer it.
        status, data = server._probe("127.0.0.1", port, path, timeout=30)
        self.assertEqual(status, 200, data)
        return data


class TestEnsure(EnsureTestCase):
    def test_fresh_start(self):
        port = free_port()
        out = self.ensure(port=port)
        self.assertEqual(out["reused"], False)
        self.assertEqual(out["port"], port)
        self.assertEqual(out["url"], "http://127.0.0.1:%d/" % port)
        st = self.state()
        self.assertEqual(st["pid"], out["pid"])
        self.assertEqual(st["url"], out["url"])
        self.assertEqual(st["host"], "127.0.0.1")
        self.assertEqual(st["port"], port)
        self.assertEqual(st["db"], self.dbfile)
        self.assertIn("started", st)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "serve.log")))
        self.assertTrue(server._is_serve_process(out["pid"]))
        self.assertEqual(self.api(out["url"], "/api/info")["pid"],
                         out["pid"])

    def test_plain_output_is_url(self):
        port = free_port()
        out = self.ok("serve", "--ensure", "--port", str(port))
        self.assertEqual(out.strip(), "http://127.0.0.1:%d/" % port)

    def test_reuse(self):
        first = self.ensure()
        second = self.ensure()  # a different requested port: still reused
        self.assertEqual(second["reused"], True)
        self.assertEqual(second["pid"], first["pid"])
        self.assertEqual(second["url"], first["url"])

    def test_stale_state_restarts(self):
        port = free_port()
        stale = server._state_for(dead_pid(), "127.0.0.1", port, self.dbfile)
        with open(self.state_file, "w") as f:
            json.dump(stale, f)
        out = self.ensure(port=port)
        self.assertEqual(out["reused"], False)
        self.assertNotEqual(out["pid"], stale["pid"])
        self.assertEqual(self.state()["pid"], out["pid"])

    def test_garbage_state_file_restarts(self):
        with open(self.state_file, "w") as f:
            f.write("not json")
        out = self.ensure()
        self.assertEqual(out["reused"], False)
        self.assertEqual(self.state()["pid"], out["pid"])

    def test_foreign_listener_next_port(self):
        port = free_port(server.PORT_TRIES)
        foreign = socket.socket()
        self.addCleanup(foreign.close)
        foreign.bind(("127.0.0.1", port))
        foreign.listen(5)
        out = self.ensure(port=port)
        self.assertEqual(out["reused"], False)
        self.assertGreater(out["port"], port)
        self.assertLessEqual(out["port"], port + 20)
        self.api(out["url"], "/api/projects")

    def test_all_ports_taken(self):
        socks = []
        base = None
        for _ in range(50):  # find 21 consecutive bindable ports
            socks = []
            base = free_port(server.PORT_TRIES)
            try:
                for p in range(base, base + server.PORT_TRIES):
                    s = socket.socket()
                    s.bind(("127.0.0.1", p))
                    s.listen(1)
                    socks.append(s)
                break
            except OSError:
                for s in socks:
                    s.close()
                socks = []
        if not socks:
            self.skipTest("no run of free ports")
        for s in socks:
            self.addCleanup(s.close)
        # The listeners accept but never answer; don't wait 1 s on each.
        with mock.patch.object(server, "PROBE_TIMEOUT", 0.05):
            out, err = self.pm_fail("serve", "--ensure", "--port", str(base))
        self.assertIn("already in use", err)
        self.assertFalse(os.path.exists(self.state_file))

    def test_port_range_stops_at_65535(self):
        self.assertTrue(server._port_in_use("127.0.0.1", 65536))
        self.assertTrue(server._port_in_use("127.0.0.1", 70000))
        probed = []

        def taken(addr, port):
            probed.append(port)
            return True
        with mock.patch.object(server, "_port_in_use", taken), \
                mock.patch.object(server, "_adopt", return_value=None):
            out, err = self.pm_fail("serve", "--ensure", "--port", "65530")
        self.assertEqual(probed, list(range(65530, 65536)))
        self.assertIn("65530, 65531, 65532, 65533, 65534, 65535 already in "
                      "use", err)
        self.assertNotIn("Overflow", err)

    def test_adopts_untracked_server_on_same_db(self):
        first = self.ensure()
        os.unlink(self.state_file)
        again = self.ensure(port=first["port"])
        self.assertEqual(again["reused"], True)
        self.assertEqual(again["pid"], first["pid"])
        self.assertEqual(self.state()["pid"], first["pid"])

    def test_pm_db_pass_through(self):
        conn = db.connect()
        db.upsert_project(conn, "alpha", goal="ship it")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()
        out = self.ensure()
        names = [p["name"] for p in
                 self.api(out["url"], "/api/projects")["projects"]]
        self.assertEqual(names, ["alpha"])
        self.assertEqual(self.api(out["url"], "/api/info")["db"],
                         self.dbfile)
        # A write through the CLI shows up on the running server.
        self.ok("-p", "alpha", "task", "add", "ui", "Build the UI")
        tasks = self.api(out["url"], "/api/tasks?project=alpha")["tasks"]
        self.assertEqual(sorted(t["slug"] for t in tasks), ["api", "ui"])

    def test_pm_home_state_dir(self):
        home = os.path.join(self.tmp, "home")
        os.environ["PM_HOME"] = home
        try:
            out = self.ensure()
            self.assertTrue(os.path.exists(os.path.join(home, "serve.json")))
            self.assertTrue(os.path.exists(os.path.join(home, "serve.log")))
            self.assertFalse(os.path.exists(self.state_file))
            self.assertEqual(self.j("serve", "--status")["pid"], out["pid"])
            self.assertEqual(self.j("serve", "--stop")["stopped"], True)
        finally:
            os.environ.pop("PM_HOME", None)

    def test_bad_host_and_conflicting_flags(self):
        out, err = self.pm_fail("serve", "--ensure", "--host", "0.0.0.0")
        self.assertIn("refusing to serve", err)
        self.pm_fail("serve", "--ensure", "--stop")
        self.assertFalse(os.path.exists(self.state_file))


class TestStopStatus(EnsureTestCase):
    def test_status_and_stop(self):
        st = self.j("serve", "--status")
        self.assertEqual(st["running"], False)
        self.assertIsNone(st["url"])
        self.assertIn("not running", self.ok("serve", "--status"))

        out = self.ensure()
        st = self.j("serve", "--status")
        self.assertEqual(st["running"], True)
        self.assertEqual(st["url"], out["url"])
        self.assertEqual(st["pid"], out["pid"])
        self.assertIn(out["url"], self.ok("serve", "--status"))

        res = self.j("serve", "--stop")
        self.assertEqual(res, {"stopped": True, "pid": out["pid"]})
        self.assertFalse(server._pid_alive(out["pid"]))
        self.assertFalse(os.path.exists(self.state_file))
        self.assertEqual(self.j("serve", "--status")["running"], False)

    def test_stop_without_state(self):
        self.assertEqual(self.j("serve", "--stop"),
                         {"stopped": False, "pid": None})
        self.assertIn("no board server", self.ok("serve", "--stop"))

    def test_stop_dead_pid_removes_state(self):
        with open(self.state_file, "w") as f:
            json.dump(server._state_for(dead_pid(), "127.0.0.1",
                                        free_port(), self.dbfile), f)
        res = self.j("serve", "--stop")
        self.assertEqual(res["stopped"], False)
        self.assertFalse(os.path.exists(self.state_file))

    def test_stop_refuses_foreign_pid(self):
        sleeper = subprocess.Popen([sys.executable, "-c",
                                    "import time; time.sleep(30)"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        with open(self.state_file, "w") as f:
            json.dump(server._state_for(sleeper.pid, "127.0.0.1",
                                        free_port(), self.dbfile), f)
        res = self.j("serve", "--stop")
        self.assertEqual(res["stopped"], False)
        time.sleep(0.1)
        self.assertIsNone(sleeper.poll())  # not killed
        self.assertFalse(os.path.exists(self.state_file))

    def test_status_with_unresponsive_pid(self):
        # Alive pid that doesn't answer HTTP: not running, state cleared.
        sleeper = subprocess.Popen([sys.executable, "-c",
                                    "import time; time.sleep(30)"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        with open(self.state_file, "w") as f:
            json.dump(server._state_for(sleeper.pid, "127.0.0.1",
                                        free_port(), self.dbfile), f)
        self.assertEqual(self.j("serve", "--status")["running"], False)
        self.assertFalse(os.path.exists(self.state_file))


if __name__ == "__main__":
    unittest.main()
