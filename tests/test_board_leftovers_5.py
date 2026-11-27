"""Small board, plugin and test fixes (board-leftovers-5), one class per
item; see changes/board-leftovers-5.md. Static checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first (headless Chrome's default ~756 px is inside the tablet
fold, where the header pickers move into Filters)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

read = board_files.read


# ------------------------------------------------- 1. /squads loaded directly

class TestReadyRendersAgain(unittest.TestCase):
    """The first poll renders before state.ready is set; features that show
    only once the board is ready (Inbox, Triage, Requests) waited for the
    next render, which /squads (no per-poll renders) never gave them."""

    def test_source(self):
        self.assertRegex(read("poll.js"), r"state\.ready = true; ui\.render\(\);")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSquadsDirectLoadInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def test_header_buttons_show(self):
        b = self.b
        for w in (1440, 1024):
            b.size(w, 900)
            b.open("/squads?project=demo")
            b.wait("!document.getElementById('squads-view').hidden")
            b.wait("['inbox-open', 'triage-open', 'requests-toggle'].every(id =>"
                   " !document.getElementById(id).hidden)", timeout=4)
            b.shot("squads-direct-%d" % w)


# ------------------------------------------- 3. carried-over reopened duplicates

def run_node(files, main):
    """Write `files` ({name: text}) to a temp dir and run `main` in node;
    its stdout parsed as JSON."""
    tmp = tempfile.mkdtemp()
    try:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, main)], capture_output=True, text=True,
                             timeout=60, cwd=tmp)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, True)


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is not installed")
class TestCarriedOverCountsReopenedDuplicates(unittest.TestCase):
    """carriedOver() (sprint.js) left every duplicate out, while countTasks()
    and the burn-up leave out only duplicates that are done."""

    def test_reopened_duplicate_counts(self):
        from tests.test_sprint_carried import CORE, RUNS
        src = (read("sprint.js").replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/runs.js"', 'from "./runs.mjs"'))
        run = (
            'globalThis.__state = { project: "p", tasks: [] };\n'
            'const { carriedOver, countTasks } = await import("./sprint.mjs");\n'
            'globalThis.__state.tasks = [\n'
            '  { project: "p", slug: "open-dup", sprint: "S2", duplicate_of: "x", status: "in_progress" },\n'
            '  { project: "p", slug: "done-dup", sprint: "S2", duplicate_of: "x", status: "done" }];\n'
            'const s = { name: "S1", status: "closed", retro: { carried: ["open-dup", "done-dup"] } };\n'
            'console.log(JSON.stringify([carriedOver(s), countTasks(globalThis.__state.tasks).total]));\n')
        out = run_node({"sprint.mjs": src, "core.mjs": CORE, "runs.mjs": RUNS, "run.mjs": run}, "run.mjs")
        self.assertEqual(out, [1, 1])


# --------------------------------------------------- 7. Requests count past 50

class TestRequestsCountPastTheList(unittest.TestCase):
    """GET /api/requests lists the newest 50; the button counted only those,
    while the Inbox counts every failed request. The response now says how
    many older requests it left out and how many of them need you, and
    requests.js adds them to the count."""

    def test_route_counts_older_requests(self):
        from types import SimpleNamespace
        from unittest import mock
        from pmtool import assistant, db, requests_store
        from pmtool.routes import requests as route
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        env = mock.patch.dict(os.environ, {"PM_HOME": tmp, "PM_DB": os.path.join(tmp, "pm.db")})
        env.start()
        self.addCleanup(env.stop)
        conn = db.connect(os.path.join(tmp, "pm.db"))
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        for i in range(55):
            r = requests_store.add_request(conn, "demo", "Please look at the export number %d" % i)
            if i < 4:  # the oldest four failed: past the newest 50
                assistant._fail(conn, "demo", r["id"], "exit", "it stopped")
        req = SimpleNamespace(conn=conn, query={"project": "demo"}, params={},
                              server=SimpleNamespace(repo_hint=None, db_path=os.path.join(tmp, "pm.db")))
        out = route.list_requests(req)
        self.assertEqual(len(out["requests"]), 50)
        self.assertEqual(out["older"], {"count": 5, "need_you": 4})

    def test_button_adds_them(self):
        js = read("requests.js")
        self.assertIn("var n = rows.filter(attention).length + older.need_you,", js)
        self.assertIn('" not listed"', js)


# ------------------------------------- 4. flaky test_serve_stale (both tests)

from tests.test_serve_ensure import EnsureTestCase  # noqa: E402


class TestBusyServerIsNotForgotten(EnsureTestCase):
    """test_serve_stale's restart and --status tests failed once each under
    load: the recorded server missed the 1 s health check, running_server()
    took it for dead and removed its state, so `pm serve --ensure` started
    a second server on the default port (8766: 8765 was taken) and --status
    said not running. A recorded pid that is still a `pm serve` now gets a
    second, longer check."""

    def test_one_missed_check_keeps_the_server(self):
        from unittest import mock
        from pmtool import server
        first = self.ensure()
        orig, calls = server._healthy, []

        def busy(host, port, timeout=None):
            calls.append(timeout)
            return False if len(calls) == 1 else orig(host, port, timeout)
        with mock.patch.object(server, "_healthy", busy):
            st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["pid"]), (True, first["pid"]))
        self.assertEqual(calls[:2], [None, server.BUSY_PROBE_TIMEOUT])
        self.assertTrue(os.path.exists(self.state_file))
        calls.clear()
        with mock.patch.object(server, "_healthy", busy), \
                mock.patch.object(server, "code_fingerprint", return_value="0" * 12):
            out = self.ensure(port=first["port"])
        self.assertEqual((out["restarted"], out["url"]), (True, first["url"]))


# ------------------------------------------- 2b. peek: a finished run's 0s

@unittest.skipUnless(NODE, "node is not installed")
class TestPeekZeroSeconds(unittest.TestCase):
    def test_zero_says_nothing(self):
        run = ('import { latestRun } from "./c.mjs";\n'
               'const f = (s) => latestRun([{ run: 1, started: "2026-11-27T01:00:00Z",'
               ' finished: "2026-11-27T01:00:00Z", outcome: "done", seconds: s }], Date.now()).elapsed;\n'
               'console.log(JSON.stringify([f(0), f(null), f(45)]));\n')
        out = run_node({"c.mjs": read("peek-content.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out, ["", "", "45s"])


if __name__ == "__main__":
    unittest.main()
