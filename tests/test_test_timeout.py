"""The project's test time limit (``pm project set --test-timeout``,
pmtool/test_timeout.py): the CLI setting, every path that runs the tests
using it (pm merge single, ``--into``, batch and ``--prepare``, pm review,
pm test, pm squad integrate), the timeout line saying how to raise it, the
board's route and its Settings field.

Static and CLI checks always run; the Chrome check needs PM_BROWSER_TESTS=1
(and Chrome); PM_SHOTS_DIR=<dir> keeps its screenshots."""

import json
import os
import time
import unittest
from unittest import mock

from pmtool import db, gitops, prefs, test_timeout
from tests import board_files
from tests.test_cli import CLITestCase, commit, git
from tests.test_server import ServerTestCase
from tests.test_squad_merge import SquadMergeTestCase

HINT = "To allow longer, run: pm project set --test-timeout SECONDS"


class TestTestTimeoutSetting(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--test-cmd", "true")

    def show(self):
        return self.j(*self.G, "project", "show")["test_timeout"]

    def test_unset_is_900_and_says_how_to_change_it(self):
        self.assertEqual(self.show(), {"seconds": 900, "set": False,
                                       "default": 900})
        out = self.ok(*self.G, "project", "show")
        self.assertIn("test time limit: 900 seconds (15 minutes), the "
                      "default (pm project set --test-timeout SECONDS)", out)

    def test_set_show_and_clear(self):
        d = self.j(*self.G, "project", "set", "--test-timeout", "1800")
        self.assertEqual(d["test_timeout"], {"seconds": 1800, "set": True,
                                             "default": 900})
        self.assertIn("test time limit: 1800 seconds (30 minutes)",
                      self.ok(*self.G, "project", "show"))
        self.assertEqual(self.show()["seconds"], 1800)
        self.ok(*self.G, "project", "set", "--test-timeout", "-")
        self.assertEqual(self.show(), {"seconds": 900, "set": False,
                                       "default": 900})

    def test_not_a_positive_whole_number_is_refused_in_plain_words(self):
        self.ok(*self.G, "project", "set", "--test-timeout", "600")
        for bad in ("0", "-5", "1.5", "abc", "", "86401", "１２"):
            with self.subTest(bad=bad):
                _, err = self.pm_fail(*self.G, "project", "set",
                                      "--test-timeout=" + bad)
                self.assertIn("--test-timeout must be a whole number of "
                              "seconds from 1 to 86400 (for example 1800 for "
                              "30 minutes), or - to go back to the default "
                              "of 900", err)
        self.assertEqual(self.show()["seconds"], 600)

    def test_a_bad_stored_value_falls_back_to_the_default(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        project = self.j(*self.G, "project", "show")["name"]
        for v in ("soon", 0, -1, 2.5, True):
            prefs.set_pref(conn, "project", test_timeout.KEY, v, project)
            self.assertEqual(test_timeout.seconds(conn, project), 900, v)
        self.assertEqual(test_timeout.seconds(conn, project, explicit=7), 7)

    def test_check(self):
        self.assertEqual(test_timeout.check("  42 "), 42)
        self.assertEqual(test_timeout.check(60.0), 60)
        self.assertIsNone(test_timeout.check("-"))
        self.assertIsNone(test_timeout.check(None))
        for bad in (True, 0, 86401, 1.25, "1e3", [1]):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                test_timeout.check(bad, flag=None)
            self.assertIn("Enter a whole number of seconds", str(cm.exception))


class _Spy:
    """Wraps a gitops runner and records the timeout of each call."""

    def __init__(self, case, name, pos):
        self.seen, self.pos = [], pos
        real = getattr(gitops, name)

        def spy(*a, **kw):
            self.seen.append(kw["timeout"] if "timeout" in kw else
                             a[self.pos] if len(a) > self.pos else "default")
            return real(*a, **kw)
        p = mock.patch.object(gitops, name, spy)
        p.start()
        case.addCleanup(p.stop)


class TestTestTimeoutReachesCallers(SquadMergeTestCase):
    """Every path that runs the tests gets the project's limit."""

    def setUp(self):
        super().setUp()
        self.ok(*self.G, "project", "set", "--test-timeout", "1234")
        self.cmd = _Spy(self, "_run_cmd", 2)
        self.wt = _Spy(self, "run_tests_in_worktree", 3)

    def plain_task(self, slug):
        self.task(slug, ["%s.txt" % slug], squad=None)
        self.ok(*self.G, "run", "start", slug)
        self.ok(*self.G, "run", "finish", slug, "--outcome", "ok")

    def assert_limit(self, spy, n=1, want=1234):
        self.assertGreaterEqual(len(spy.seen), n, spy.seen)
        self.assertEqual(set(spy.seen), {want}, spy.seen)
        spy.seen.clear()

    def test_pm_test_and_its_explicit_timeout(self):
        self.ok(*self.G, "test", self.repo)
        self.assert_limit(self.cmd)
        self.ok(*self.G, "test", self.repo, "--timeout", "5")
        self.assert_limit(self.cmd, want=5)

    def test_pm_review_merged_and_branch_alone(self):
        self.plain_task("r")
        self.ok(*self.G, "review", "r")
        self.assert_limit(self.cmd)
        self.ok(*self.G, "review", "r", "--test-branch-only")
        self.assert_limit(self.wt)

    def test_pm_merge_single(self):
        self.plain_task("one")
        self.ok(*self.G, "merge", "one")
        self.assert_limit(self.cmd)

    def test_pm_merge_batch(self):
        self.plain_task("b1")
        self.plain_task("b2")
        self.ok(*self.G, "merge", "b1", "b2")
        self.assert_limit(self.cmd)

    def test_pm_merge_prepare(self):
        self.plain_task("p1")
        self.plain_task("p2")
        commit(self.repo, "moved.txt", "main moved\n", "main moves")
        self.ok(*self.G, "merge", "--prepare", "p1", "p2")
        self.assert_limit(self.cmd, n=2)

    def test_pm_merge_into_and_squad_integrate(self):
        self.task("s", ["src/api/s.py"])
        self.ok(*self.G, "merge", "s", "--into", "squad/api")
        self.assert_limit(self.cmd)
        self.ok(*self.G, "squad", "integrate", "api")
        self.assert_limit(self.cmd)

    def test_unset_is_900(self):
        self.ok(*self.G, "project", "set", "--test-timeout", "-")
        self.ok(*self.G, "test", self.repo)
        self.assert_limit(self.cmd, want=900)


class TestTimeoutLineSaysHowToRaiseIt(CLITestCase):
    def test_note_and_hint(self):
        r = gitops._run_cmd(self.tmp, "sleep 30", timeout=1)
        self.assertEqual(r["returncode"], -1)
        self.assertIn("[pm] test command timed out after 1 second and was "
                      "killed. " + HINT, r["output"])
        r = gitops._run_cmd(self.tmp, "sleep 30", timeout=0.5, hint=None)
        self.assertTrue(r["output"].endswith(
            "timed out after 0.5 seconds and was killed\n"), r["output"])

    def test_pm_merge_that_times_out_says_the_command(self):
        repo = self.make_repo("proj")
        G = ("--repo", repo)
        self.ok(*G, "project", "set", "--base", "main",
                "--test-cmd", "sleep 30", "--test-timeout", "1")
        self.ok(*G, "task", "add", "slow", "Slow")
        self.ok(*G, "task", "move", "slow", "in_progress",
                "--branch", "pm/slow", "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-slow")
        git(repo, "worktree", "add", "-q", wt, "-b", "pm/slow", "main")
        commit(wt, "slow.txt", "x\n")
        start = time.monotonic()
        rc, out, err = self.run_pm(*G, "merge", "slow", "--no-triage")
        self.assertLess(time.monotonic() - start, 25)
        self.assertNotEqual(rc, 0)
        self.assertIn("timed out after 1 second and was killed. " + HINT,
                      out + err)

    def test_pm_test_names_both_ways(self):
        repo = self.make_repo("proj")
        self.ok("--repo", repo, "project", "set", "--test-cmd", "sleep 30")
        rc, out, _ = self.run_pm("--repo", repo, "test", repo,
                                 "--timeout", "1")
        self.assertEqual(rc, 1)
        self.assertIn("To allow longer, pass --timeout SECONDS, or run: "
                      "pm project set --test-timeout SECONDS", out)


class TestTestTimeoutRoute(ServerTestCase):
    def put(self, body, project="alpha", status=200, **kw):
        resp, data = self.request("PUT", "/api/projects/%s/test-timeout"
                                  % project, body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_get_put_and_back_to_default(self):
        self.assertEqual(self.get("/api/projects/alpha/test-timeout"),
                         {"seconds": 900, "set": False, "default": 900})
        self.get("/api/projects/nope/test-timeout", status=404)
        self.assertEqual(self.put({"seconds": 1800}),
                         {"seconds": 1800, "set": True, "default": 900})
        rc, text, _ = self.pm("project", "show", "-p", "alpha", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(text)["test_timeout"]["seconds"], 1800)
        self.assertEqual(self.put({"seconds": None})["seconds"], 900)
        self.assertEqual(self.put({"seconds": 600})["seconds"], 600)
        self.assertEqual(self.put({"seconds": ""})["set"], False)

    def test_bad_bodies_change_nothing(self):
        self.put({"seconds": 600})
        for body in ({}, {"seconds": 0}, {"seconds": -3}, {"seconds": 1.5},
                     {"seconds": "abc"}, {"seconds": "60"}, {"seconds": True},
                     {"seconds": 86401}, {"seconds": 60, "x": 1}):
            with self.subTest(body=body):
                out = self.put(body, status=400)
                self.assertIn("error", out)
        out = self.put({"seconds": 0}, status=400)
        self.assertEqual(out.get("field"), "seconds")
        self.assertIn("Enter a whole number of seconds from 1 to 86400",
                      out["error"])
        self.put({"seconds": 60}, project="nope", status=404)
        self.assertEqual(self.get("/api/projects/alpha/test-timeout")
                         ["seconds"], 600)
        self.put({"seconds": 60}, status=403,
                 headers={"Origin": "http://evil.example"})


class TestTestTimeoutWiring(unittest.TestCase):
    def test_module(self):
        feats = board_files.features()
        self.assertIn("settings-test-timeout", feats)
        js = board_files.read("settings-test-timeout.js")
        self.assertIn('projectRow({ after: "test_cmd"', js)
        self.assertIn('"/test-timeout", { seconds: v }', js)
        self.assertNotIn("/api/prefs", js)
        self.assertIn("Test time limit", js)


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestTestTimeoutFieldInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=10)

    def conn(self):
        c = db.connect(str(self.b.db_path))
        self.addCleanup(c.close)
        return c

    def visit(self, w, scheme="light"):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])
        if w == 390:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                       height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open("/settings/project?project=demo")
        b.wait("(() => { const n = document.getElementById('set-test-timeout');"
               " return n && !n.disabled; })()", 15)

    def field(self):
        return self.b.js("""(() => { const n = document.getElementById('set-test-timeout');
            const w = n.closest('.settings-field');
            return {value: n.value, state: w.querySelector('.settings-state').textContent,
                    error: w.querySelector('.field-error').hidden ? '' : w.querySelector('.field-error').textContent,
                    invalid: n.getAttribute('aria-invalid'),
                    label: n.labels[0].textContent,
                    after: w.previousElementSibling && w.previousElementSibling.className}; })()""")

    def type_in(self, text):
        b = self.b
        b.js("(() => { const n = document.getElementById('set-test-timeout'); n.focus(); n.select(); })()")
        b.cdp.call("Input.insertText", text=text)

    def test_edit_save_refuse_and_escape(self):
        b = self.b
        self.visit(1440)
        f = self.field()
        self.assertEqual((f["value"], f["label"]), ("900", "Test time limit"))
        self.type_in("1800")
        b.key("Enter")
        b.wait("document.querySelector('.settings-test-timeout .settings-state').textContent === 'Saved'", 10)
        self.assertEqual(test_timeout.seconds(self.conn(), "demo"), 1800)
        # A value that isn't a positive whole number: the server's words.
        self.type_in("0")
        b.key("Enter")
        b.wait("!document.querySelector('.settings-test-timeout .field-error').hidden", 10)
        f = self.field()
        self.assertIn("Enter a whole number of seconds", f["error"])
        self.assertEqual(f["invalid"], "true")
        self.assertEqual(test_timeout.seconds(self.conn(), "demo"), 1800)
        # Esc puts the saved value back.
        b.key("Escape")
        f = self.field()
        self.assertEqual((f["value"], f["error"], f["invalid"]), ("1800", "", None))
        # The CLI changes it: a poll brings it in (the field not focused).
        b.js("document.activeElement.blur()")
        test_timeout.set_seconds(self.conn(), "demo", 2400)
        b.wait("document.getElementById('set-test-timeout').value === '2400'", 20)
        # Empty: back to the default.
        self.type_in("")
        b.js("document.getElementById('set-test-timeout').value = ''")
        b.key("Enter")
        b.wait("document.querySelector('.settings-test-timeout .settings-state').textContent"
               " === 'Saved. Back to the default.'", 10)
        self.assertFalse(test_timeout.payload(self.conn(), "demo")["set"])
        self.assertEqual(self.field()["value"], "900")

    def test_layout_at_widths_and_schemes(self):
        b = self.b
        for w in (1440, 390):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.visit(w, scheme)
                    b.js("document.getElementById('set-test-timeout').scrollIntoView({block: 'center'})")
                    time.sleep(0.3)
                    over = b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    self.assertLessEqual(over, 0)
                    box = b.js("""(() => { const r = document.getElementById('set-test-timeout').getBoundingClientRect();
                        return [r.left, r.right, r.height, innerWidth]; })()""")
                    self.assertGreaterEqual(box[0], 0)
                    self.assertLessEqual(box[1], box[3])
                    self.assertGreaterEqual(box[2], 24)
                    b.shot("test-timeout-%d-%s" % (w, scheme))


if __name__ == "__main__":
    unittest.main()
