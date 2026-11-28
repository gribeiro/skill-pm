"""Board auto-refresh: merges restart a stale board server, and the page
reloads itself when the server's build changes.

* ``pm merge`` (one task, a batch) and ``pm squad integrate`` run the
  ``pm serve --ensure`` check on the board server recorded for this DB
  after a merge into the base (``pmtool/board_refresh.py``);
* ``GET /api/build`` (``pmtool/routes/board_refresh.py``);
* the page side (``static/stale.js``, a classic script) and its styles.

Every server here runs on a temp PM_DB and a free port; the CLI tests'
state dir is their temp dir, so no test can see the user's board.
"""
import json
import os
import re
import subprocess
import sys
from unittest import mock

from pmtool import board_assets, board_refresh, cli, server
from tests.board_files import css, read, served
from tests.test_cli import git
from tests.test_serve_ensure import EnsureTestCase
from tests.test_server import ServerTestCase
from tests.test_squad_merge import SquadMergeTestCase

OLD = "0" * 12  # what code_fingerprint() says once a merge changed the code


def refresh_here():
    """board_refresh.refresh_fresh() in this process, so the mocks below
    reach it (tests/test_serve_self_restart.py runs the real fresh
    process)."""
    try:
        return board_refresh.refresh(), None
    except Exception as e:
        return None, str(e) or type(e).__name__


class MergeTestCase(SquadMergeTestCase, EnsureTestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("PM_HOME", None)
        here = mock.patch.object(board_refresh, "refresh_fresh", refresh_here)
        here.start()
        self.addCleanup(here.stop)

    def merge(self, *argv):
        return self.j(*self.G, *argv)

    def stale(self):
        """The checkout moved on since the server started."""
        return mock.patch.object(server, "code_fingerprint",
                                 return_value=OLD)


class TestIsolation(MergeTestCase):
    def test_state_dir_is_the_temp_db_dir(self):
        self.assertEqual(server.state_dir(), self.tmp)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "serve.json")))

    def test_no_server_recorded_is_a_no_op(self):
        self.task("a", ["a.txt"], squad=None)
        with mock.patch.object(server, "_probe") as probe, \
                mock.patch.object(server, "_spawn") as spawn:
            d = self.merge("merge", "a")
        self.assertIsNone(d["board"])
        probe.assert_not_called()  # nothing was even asked
        spawn.assert_not_called()  # and no server is ever started
        self.assertNotIn("board server", self.ok(*self.G, "log"))

    def test_server_of_another_db_is_left_alone(self):
        self.task("a", ["a.txt"], squad=None)
        # An alive pid that isn't this test process: cleanup's stop_server()
        # signals the recorded pid if it looks like a `pm serve`, and this
        # process must never be the one it signals.
        other = subprocess.Popen([sys.executable, "-c",
                                  "import time; time.sleep(60)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        with open(os.path.join(self.tmp, "serve.json"), "w") as f:
            json.dump({"pid": other.pid, "host": "127.0.0.1", "port": 1,
                       "url": "http://127.0.0.1:1/",
                       "db": "/elsewhere/pm.db"}, f)
        with mock.patch.object(server, "_healthy", return_value=True), \
                mock.patch.object(server, "_reuse_or_restart") as rr:
            d = self.merge("merge", "a")
        rr.assert_not_called()
        self.assertIsNone(d["board"])


class TestMergeRestartsBoard(MergeTestCase):
    def test_single_merge_restarts_a_stale_server(self):
        first = self.ensure()
        self.task("a", ["a.txt"], squad=None)
        with self.stale():
            d = self.merge("merge", "a")
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        b = d["board"]
        self.assertEqual(b["restarted"], True)
        self.assertEqual(b["url"], first["url"])  # same port
        self.assertIn("differs from the code on disk", b["reason"])
        st = self.j("serve", "--status")
        self.assertNotEqual(st["pid"], first["pid"])
        self.assertEqual(st["port"], first["port"])
        self.assertEqual(st["stale"], False)

    def test_text_output_says_so(self):
        self.ensure()
        self.task("a", ["a.txt"], squad=None)
        with self.stale():
            out = self.ok(*self.G, "merge", "a")
        self.assertIn("restarted the board server at http://127.0.0.1:", out)

    def test_current_server_is_left_running(self):
        first = self.ensure()
        self.task("a", ["a.txt"], squad=None)
        d = self.merge("merge", "a")
        self.assertEqual(d["board"], {"restarted": False, "url": first["url"],
                                      "reason": None})
        self.assertEqual(self.j("serve", "--status")["pid"], first["pid"])

    def test_no_serve_skips_it(self):
        first = self.ensure()
        self.task("a", ["a.txt"], squad=None)
        with self.stale():
            d = self.merge("merge", "a", "--no-serve")
            st = self.j("serve", "--status")
        self.assertIsNone(d["board"])
        self.assertEqual((st["pid"], st["stale"]), (first["pid"], True))

    def test_failure_is_a_warning_and_keeps_the_merge(self):
        first = self.ensure()
        self.task("a", ["a.txt"], squad=None)
        boom = cli.PMError("pid 1 can't be confirmed")
        with mock.patch.object(server, "_reuse_or_restart", side_effect=boom):
            rc, out, err = self.run_pm("--json", *self.G, "merge", "a")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "done")
        self.assertEqual(d["board"]["restarted"], False)
        self.assertEqual(d["board"]["url"], first["url"])
        self.assertIn("can't be confirmed", d["board"]["error"])
        self.assertTrue(any("could not be restarted" in w
                            for w in d["warnings"]))

    def test_failed_merge_doesnt_touch_the_board(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "project", "set", "--test-cmd", "false")
        with mock.patch.object(board_refresh, "refresh") as refresh:
            self.pm_fail(*self.G, "merge", "a")
        refresh.assert_not_called()

    def test_merge_into_squad_branch_doesnt_touch_the_board(self):
        self.task("a", ["src/api/a.py"])
        with mock.patch.object(board_refresh, "refresh") as refresh:
            d = self.merge("merge", "a", "--into", "squad/api")
        refresh.assert_not_called()
        self.assertNotIn("board", d)

    def test_batch_restarts_once(self):
        first = self.ensure()
        self.task("a", ["a.txt"], squad=None)
        self.task("b", ["b.txt"], squad=None)
        with self.stale():
            d = self.merge("merge", "a", "b")
        self.assertEqual([m["slug"] for m in d["merged"]], ["a", "b"])
        self.assertEqual(d["board"]["restarted"], True)
        self.assertEqual(d["board"]["url"], first["url"])

    def test_batch_with_nothing_merged_doesnt_touch_the_board(self):
        self.task("a", ["a.txt"], squad=None)
        with mock.patch.object(board_refresh, "refresh") as refresh:
            self.run_pm("--json", *self.G, "merge", "--ready")
        refresh.assert_not_called()

    def test_squad_integrate_restarts(self):
        first = self.ensure()
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        with self.stale():
            d = self.merge("squad", "integrate", "api")
        self.assertEqual(d["board"]["restarted"], True)
        self.assertEqual(d["board"]["url"], first["url"])

    def test_squad_integrate_no_serve(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        with mock.patch.object(board_refresh, "refresh") as refresh:
            d = self.merge("squad", "integrate", "api", "--no-serve")
        refresh.assert_not_called()
        self.assertIsNone(d["board"])


class TestBuildRoute(ServerTestCase):
    def get(self):
        resp, data = self.request("GET", "/api/build")
        self.assertEqual(resp.status, 200)
        return json.loads(data)

    def test_current(self):
        d = self.get()
        self.assertEqual(d, {"build": self.srv.build,
                             "disk": server.code_fingerprint(),
                             "stale": False, "self_restart": False,
                             "restarting": False, "waiting": None,
                             "restart_error": None, "failed_build": None,
                             "attempts": 0})

    def test_stale_when_the_files_moved_on(self):
        from pmtool.routes import board_refresh as r
        r._cache["at"] = None
        with mock.patch.object(server, "code_fingerprint", return_value=OLD):
            d = self.get()
        r._cache["at"] = None
        self.assertEqual((d["disk"], d["stale"]), (OLD, True))
        self.assertEqual(d["build"], self.srv.build)


class TestPage(ServerTestCase):
    def test_stale_js_stays_a_classic_script(self):
        self.assertIn("stale.js", board_assets.classic_scripts())
        self.assertNotIn("stale.js", board_assets.modules())
        js = read("stale.js")
        self.assertNotRegex(js, r"^\s*(import|export)\b")
        self.assertNotIn("import(", js)
        self.assertLessEqual(len(js.splitlines()), 400)
        page = served("index.html")
        self.assertIn('<script src="/stale.js"></script>', page)

    def test_reload_rules(self):
        js = read("stale.js")
        # The build check, and the disk check before the old banner.
        for s in ('"/api/info"', '"/api/build"', "b.stale", "STALE_MS",
                  "pm serve --ensure", "The board server is out of date"):
            self.assertIn(s, js)
        # Only when safe: dialogs, menus, drags, typed text, focus, idle.
        for s in ('"dialog[open]"', '[role="menu"]', ".dragging",
                  "formFocused()", "typed()", "IDLE_MS", ".card.saving"):
            self.assertIn(s, js)
        # At most once per build, remembered across the reload.
        self.assertIn('"pm-board-reloaded-for"', js)
        self.assertRegex(js, r"store\(true, KEY\) === build")
        # Kept across the reload, then announced.
        for s in ('"pm-board-restore"', "scrollTo", ".focus(", '"#board"',
                  '"sprint"', '"Board updated"', '"announcer"'):
            self.assertIn(s, js)
        self.assertIn("A new version of the board is ready.", js)
        self.assertIn('"Reload"', js)

    def test_note_styles(self):
        text = css()
        self.assertIn("/css/240-board-auto-refresh.css",
                      board_assets.stylesheets())
        m = re.search(r"\.refresh-ready \{([^}]*)\}", text)
        self.assertIsNotNone(m)
        self.assertIn("position: fixed", m.group(1))
        self.assertNotRegex(read("css/240-board-auto-refresh.css"),
                            r"#[0-9a-fA-F]{3,6}\b")

    def test_reconnecting_waits_a_grace_period(self):
        js = read("api.js")
        self.assertIn("liveTiming = { graceMs: 4000 }", js)
        self.assertRegex(js, r'if \(s === "reconnecting" && liveTimer\) return;')


if __name__ == "__main__":
    import unittest
    unittest.main()
