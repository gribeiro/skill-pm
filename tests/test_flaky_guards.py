"""Guards against the flakes seen under parallel load (flaky-tests-2).

* ``pm serve --stop`` only signals a pid whose command line really is a
  ``pm serve``: a test runner whose argv names ``test_serve_ensure`` (or
  whose checkout is ``.../board-prefs-server/``) recorded as the server
  used to SIGTERM itself (TestIsolation's rc -15).
* A spawned server is ours only if ``/api/info`` names its pid: another
  process can take the port between the free-port check and the bind.
* ``scripts/run_tests.py --retry-failed N``: a class that fails, then
  passes on its own, passes the run but is reported FLAKY (banner, summary,
  flaky log with a ``pm triage add`` line); one that keeps failing fails.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from pmtool import server
from tests.test_serve_ensure import EnsureTestCase

ROOT = Path(__file__).resolve().parent.parent
RUN_TESTS = ROOT / "scripts" / "run_tests.py"


class TestServeCommandLine(unittest.TestCase):
    def test_pm_serve_command_lines(self):
        for cmd in ("/usr/bin/python3 /x/bin/pm serve --json --port 8765",
                    "python3 /x/bin/pm --repo /r serve --port 1 --host 127.0.0.1",
                    "/usr/local/bin/python3 /Users/me/.local/bin/pm -p demo serve",
                    "python3 -m pmtool serve"):
            self.assertTrue(server._is_serve_cmd(cmd), cmd)

    def test_other_command_lines(self):
        for cmd in (
                # The test runner's child, naming test classes about serve.
                "python3 /r/scripts/run_tests.py --child /t/result.json "
                "--verbosity 1 test_serve_ensure.TestStopStatus",
                # A checkout whose path says "server".
                "python3 /w/board-prefs-server/scripts/run_tests.py --child x",
                "python3 -c import time; time.sleep(30)",
                "python3 /x/bin/pm status",  # pm, but not serve
                "/bin/zsh -c observe",
                ""):
            self.assertFalse(server._is_serve_cmd(cmd), cmd)


STOP_SELF = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
from pmtool import server
with open(os.path.join(os.environ["PM_HOME"], "serve.json"), "w") as f:
    json.dump({"pid": os.getpid(), "host": "127.0.0.1", "port": 1,
               "url": "http://127.0.0.1:1/", "db": os.environ["PM_DB"]}, f)
print(json.dumps(server.stop_server()))
"""


class TestStopNeverSignalsItsCaller(unittest.TestCase):
    def test_a_runner_recorded_as_the_server_is_not_signalled(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        env = dict(os.environ, PM_HOME=tmp, PM_DB=os.path.join(tmp, "pm.db"))
        # Its argv says "serve" (like the runner's names a test_serve_* class).
        proc = subprocess.run(
            [sys.executable, "-c", STOP_SELF, str(ROOT),
             "test_serve_ensure.TestStopStatus"],
            env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)  # not -15
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(res["stopped"], False)
        self.assertIn("not a pm serve process", res["note"])


class TestSpawnChecksItIsItsOwnServer(EnsureTestCase):
    def test_a_server_already_on_the_port_is_not_taken_for_ours(self):
        other = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        other.quiet = True
        t = threading.Thread(target=other.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        self.assertTrue(server._healthy("127.0.0.1", other.port))
        # As if the port had been taken right after ensure_server checked it.
        state, why = server._spawn("127.0.0.1", other.port, self.dbfile)
        self.assertIsNone(state)
        self.assertEqual(why, "in-use")


# A test that fails the first time it runs and passes after (FLIP_FILE
# marks the first run), or always fails (FLIP_MODE=always). Skipped unless
# the runner test below sets FLIP_FILE.
@unittest.skipUnless(os.environ.get("FLIP_FILE"), "run by TestRetryFailed")
class FlipFlop(unittest.TestCase):
    def test_flip(self):
        path = os.environ["FLIP_FILE"]
        first = not os.path.exists(path)
        open(path, "a").close()
        if first or os.environ.get("FLIP_MODE") == "always":
            self.fail("lost a race")


# The same, failing as a test of a pm command does: an assertion whose
# message is the command's stderr, which starts with an unrelated notice.
NOTICE = ("pm: plugins are off for this run (PM_NO_PLUGINS is set): no "
          "plugin commands, hooks or vetoes")
CAUSE = "pm: error: [Errno 2] No such file or directory: 'pm.db-wal'"


@unittest.skipUnless(os.environ.get("FLIP_FILE"), "run by TestRetryFailed")
class FlipFlopNotice(unittest.TestCase):
    def test_flip(self):
        path = os.environ["FLIP_FILE"]
        first = not os.path.exists(path)
        open(path, "a").close()
        self.assertEqual(2 if first else 0, 0, NOTICE + "\n" + CAUSE + "\n")


class TestRetryFailed(unittest.TestCase):
    def run_tests(self, *args, mode="", which="test_flaky_guards.FlipFlop"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        env = dict(os.environ, TMPDIR=tmp, FLIP_FILE=os.path.join(tmp, "flip"),
                   FLIP_MODE=mode)
        proc = subprocess.run(
            [sys.executable, str(RUN_TESTS), which, "--slowest", "0", *args],
            env=env, capture_output=True, text=True, timeout=300)
        log = Path(tmp) / "claude-pm-flaky.log"
        return proc, (log.read_text() if log.exists() else None)

    def test_no_retry_by_default(self):
        proc, log = self.run_tests()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: test_flaky_guards.FlipFlop.test_flip", proc.stdout)
        self.assertIsNone(log)

    def test_passed_on_retry_is_flaky_and_logged(self):
        proc, log = self.run_tests("--retry-failed", "1")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        out = proc.stdout
        self.assertIn("retry 1/1 test_flaky_guards.FlipFlop (on its own)", out)
        self.assertIn("1 test(s) failed in the parallel run and passed "
                      "when rerun on their own.", out)
        self.assertIn("FLAKY: test_flaky_guards.FlipFlop.test_flip :: "
                      "AssertionError: lost a race\nMachine sleep (flaky): ", out)
        self.assertIn("AssertionError: lost a race", out)
        self.assertIn("pm triage add 'Flaky test: test_flaky_guards.FlipFlop."
                      "test_flip' --detail ", out)
        self.assertIn("--source pm --label flaky --label test", out)
        last = out.strip().splitlines()[-1]
        self.assertRegex(last, r"^Ran 1 tests in .*: OK \(FLAKY=1, passed on "
                               r"retry, see above\)$")
        self.assertIn("FLAKY test_flaky_guards.FlipFlop.test_flip", log)
        self.assertIn("pm triage add", log)
        self.assertIn("| AssertionError: lost a race", log)

    def test_flaky_summary_keeps_the_assertion_message(self):
        """The FLAKY line (what pm merge prints and files in triage) carries
        the exception's last line, not only its first, which here is the
        notice the failing command's stderr starts with."""
        from pmtool import db, flaky, triage
        proc, log = self.run_tests("--retry-failed", "1",
                                   which="test_flaky_guards.FlipFlopNotice")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        found = flaky.parse(proc.stdout)
        self.assertEqual([f["test"] for f in found],
                         ["test_flaky_guards.FlipFlopNotice.test_flip"])
        err = found[0]["error"]
        self.assertTrue(err.startswith("AssertionError: 2 != 0 : " + NOTICE),
                        err)
        self.assertTrue(err.endswith(CAUSE), err)
        self.assertNotIn("\n", err)
        self.assertLessEqual(len(err), flaky.MAX_ERROR)
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        conn = db.connect(os.path.join(tmp, "pm.db"))
        try:
            db.upsert_project(conn, "demo", goal="g")
            new = flaky.file_one(conn, "demo", found[0], "pm merge x")
            detail = triage.get_item(conn, "demo", new["item"])["detail"]
        finally:
            conn.close()
        self.assertIn("Error: " + err, detail)

    def test_failing_every_retry_fails(self):
        proc, log = self.run_tests("--retry-failed", "2", mode="always")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("retry 2/2", proc.stdout)
        self.assertIn("FAIL: test_flaky_guards.FlipFlop.test_flip", proc.stdout)
        self.assertNotIn("FLAKY", proc.stdout)
        self.assertIsNone(log)

    def test_flaky_command(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        env = dict(os.environ, TMPDIR=tmp)

        def run(*a):
            return subprocess.run([sys.executable, str(RUN_TESTS), *a], env=env,
                                  capture_output=True, text=True, timeout=60)
        self.assertIn("no flaky tests logged", run("--flaky").stdout)
        Path(tmp, "claude-pm-flaky.log").write_text("x FLAKY t\n")
        out = run("--flaky").stdout
        self.assertIn("x FLAKY t", out)
        self.assertIn("--flaky-clear", out)
        self.assertEqual(run("--flaky-clear").returncode, 0)
        self.assertFalse(Path(tmp, "claude-pm-flaky.log").exists())

    def test_check_script_retries(self):
        text = (ROOT / "scripts" / "check.sh").read_text()
        self.assertIn('args+=(--retry-failed "${CHECK_RETRY:-1}")', text)
        self.assertIn("grep -q '^FLAKY: '", text)


if __name__ == "__main__":
    unittest.main()
