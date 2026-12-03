"""Flaky tests a passing test run reports (``FLAKY: <id> :: <error>``
lines) show in ``pm merge`` / batch / ``--into`` / ``pm squad integrate``
and ``pm test`` output and land in triage once. See ``pmtool/flaky.py``."""

import contextlib
import importlib.util
import io
import json
import os
import types
from unittest import mock

from pmtool import comments, db, flaky
from tests.test_cli import ROOT, CLITestCase, commit, git

TEST_ID = "tests.test_x.T.test_a"
ERROR = "AssertionError: 1 != 2"
FLAKY_CMD = ('echo "FLAKY: 1 test(s) failed in the parallel run"; '
             'echo "FLAKY: %s :: %s"; echo "  FLAKY %s"; echo ok'
             % (TEST_ID, ERROR, TEST_ID))
MACHINE_CMD = ("printf '%s\\n' "
               "'Machine sleep (flaky): 20.0s' "
               "'  Outside CPU: 25.5%, elapsed 04:05, Video Encoder' "
               "'[run_tests] timed out after 900s (m.C)' "
               "'Machine sleep (timeout): 18.0s' "
               "'  Outside CPU: none reported'; "
               "printf '%22000s\\n' 'chatter'; "
               "printf '%s\\n' 'Machine sleep (check-end): 25.0s' "
               "'  Outside CPU: unavailable'")
MACHINE = [
    {"at": "flaky", "test": TEST_ID, "sleep_seconds": 20.0,
     "outside_processes": [{"command": "Video Encoder", "cpu_percent": 25.5,
                            "elapsed": "04:05"}]},
    {"at": "timeout", "sleep_seconds": 18.0, "outside_processes": []},
    {"at": "check-end", "sleep_seconds": 25.0, "outside_processes": None},
]
FAILING_CMD = 'echo "FLAKY: %s :: %s"; echo broken; exit 1' % (TEST_ID, ERROR)
TITLE = "Flaky test: " + TEST_ID


class ParseTest(CLITestCase):
    def test_convention(self):
        out = "\n".join([
            "FLAKY: 2 test(s) failed in the parallel run and passed",
            "FLAKY: a.B.test_c :: AssertionError: x",
            "  FLAKY: indented.not.Counted :: no",
            "FLAKY: a.B.test_c :: a second report of the same test",
            "FLAKY:   d.E.test_f   :: ",
            "flaky: lower.Case :: no",
        ])
        self.assertEqual(flaky.parse(out), [
            {"test": "a.B.test_c", "error": "AssertionError: x"},
            {"test": "d.E.test_f", "error": ""}])
        self.assertEqual(flaky.parse(""), [])
        self.assertEqual(flaky.parse(None), [])

    def test_run_tests_prints_the_lines_inside_its_banner(self):
        spec = importlib.util.spec_from_file_location(
            "run_tests_flaky", os.path.join(ROOT, "scripts", "run_tests.py"))
        rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt)
        data = {"run": 1, "skipped": 0, "failures": [], "errors": [],
                "unexpected": [], "times": {}}
        first = dict(data, failures=[
            ("m.C.test_t", "Traceback\nAssertionError: 1 != 2\n")])
        args = types.SimpleNamespace(serial=False, slowest=0)
        out = io.StringIO()
        with mock.patch.object(rt, "FLAKY_LOG",
                               rt.Path(self.tmp, "flaky.log")), \
                contextlib.redirect_stdout(out):
            rc = rt.report([("m.C", data, "")], 1.0, 2, args, ["m"],
                           [("m.C", first, 1)])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertEqual(flaky.parse(text), [
            {"test": "m.C.test_t", "error": "AssertionError: 1 != 2"}])
        # scripts/check.sh prints the !!! banner block of a passing run.
        bars = [i for i, l in enumerate(text.splitlines())
                if l.startswith("!!!!!!!!")]
        line = text.splitlines().index(
            "FLAKY: m.C.test_t :: AssertionError: 1 != 2")
        self.assertTrue(bars[0] < line < bars[1])


class FlakyMergeTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = mock.patch.dict(os.environ, {"HOME": home})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main",
                "--test-cmd", FLAKY_CMD)

    def task(self, slug, squad=None):
        extra = ("--squad", squad) if squad else ()
        self.ok(*self.G, "task", "add", slug, "Task " + slug, *extra)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--branch", "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
            "main")
        name = ("src/api/%s.py" % slug) if squad else slug + ".txt"
        os.makedirs(os.path.dirname(os.path.join(wt, name)) or wt,
                    exist_ok=True)
        commit(wt, name, slug + "\n")
        return wt

    def pm(self, *argv, rc=0):
        code, out, err = self.run_pm(*self.G, *argv)
        self.assertEqual(code, rc, out + err)
        return out

    def items(self):
        return self.j(*self.G, "triage", "list", "--status", "all")["items"]

    def kinds(self):
        return [e["kind"] for e in self.j(*self.G, "log", "--limit", "200")
                ["events"]]

    def set_machine_check(self):
        self.ok(*self.G, "project", "set", "--test-cmd",
                'echo "FLAKY: %s :: %s"; ' % (TEST_ID, ERROR) + MACHINE_CMD)

    def assert_machine_event(self, kind, task=None):
        args = ("--task", task) if task else ()
        events = self.j(*self.G, "log", *args)["events"]
        event = next(e for e in events if e["kind"] == kind)
        self.assertEqual(event["data"]["tests"]["machine"], MACHINE)

    def assert_one_item(self, seen, merge_text):
        items = self.items()
        self.assertEqual(len(items), 1, items)
        it = items[0]
        self.assertEqual(it["title"], TITLE)
        self.assertEqual(it["source"], "pm")
        self.assertEqual(sorted(it["labels"]), ["flaky", "test"])
        self.assertEqual(it["status"], "new")
        self.assertIn("Error: " + ERROR, it["detail"])
        self.assertIn("Seen %d time%s, last at " % (seen, "" if seen == 1
                                                    else "s"), it["detail"])
        self.assertIn(merge_text, it["detail"])
        self.assertEqual(it["detail"].count("\nSeen "), 1)
        return it


class SingleMergeTest(FlakyMergeTestCase):
    def test_reported_filed_once_then_bumped(self):
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        self.assertEqual(d["flaky"], [{"test": TEST_ID, "error": ERROR}])
        self.assertEqual(d["flaky_triage"][0]["action"], "created")
        it = self.assert_one_item(1, "pm merge a (pm/a into main, ")
        self.assertEqual(it["from_task"], "a")
        self.assertIn("Failed, then passed when retried", it["detail"])

        self.task("b")
        out = self.pm("merge", "b")
        self.assertIn("warning: flaky test %s (failed, then passed on a "
                      "retry): %s" % (TEST_ID, ERROR), out)
        self.assertIn("already in triage as #%d (seen 2 times)" % it["id"],
                      out)
        self.assert_one_item(2, "pm merge b (pm/b into main, ")
        self.assertIn("triage_seen", self.kinds())
        self.assertEqual(self.kinds().count("triage_add"), 1)

    def test_merge_keeps_diagnostics_even_before_the_output_tail(self):
        self.set_machine_check()
        self.task("a")
        self.j(*self.G, "merge", "a")
        self.assert_machine_event("merge", "a")

    def test_no_triage_shows_but_files_nothing(self):
        self.task("a")
        d = self.j(*self.G, "merge", "a", "--no-triage")
        self.assertEqual(d["flaky"][0]["test"], TEST_ID)
        self.assertIsNone(d["flaky_triage"])
        self.assertEqual(self.items(), [])

    def test_no_flaky_lines_empty_list(self):
        self.ok(*self.G, "project", "set", "--test-cmd", "echo ok")
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        self.assertNotIn("flaky", d)  # output as before
        self.assertEqual(self.items(), [])

    def test_failing_run_still_fails(self):
        self.ok(*self.G, "project", "set", "--test-cmd", FAILING_CMD)
        self.task("a")
        before = git(self.repo, "rev-parse", "main")
        code, out, err = self.run_pm(*self.G, "merge", "a")
        self.assertNotEqual(code, 0)
        self.assertIn("tests failed", err)
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "in_progress")
        self.assertEqual(self.items(), [])

    def test_open_task_gets_a_comment_instead(self):
        self.ok(*self.G, "task", "add", "fix-flaky", TITLE)
        self.task("a")
        self.task("b")
        self.ok(*self.G, "merge", "a")
        d = self.j(*self.G, "merge", "b")
        self.assertEqual(d["flaky_triage"][0]["action"], "commented")
        self.assertEqual(self.items(), [])
        conn = db.connect(self.dbfile)
        try:
            rows = comments.list_comments(conn, "proj", "fix-flaky")
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["author"], "pm")
        self.assertIn("Seen 3 times, last at ", rows[0]["body"])

    def test_triage_error_never_fails_the_merge(self):
        self.task("a")
        with mock.patch.object(flaky, "file_one",
                               side_effect=RuntimeError("boom")):
            code, out, err = self.run_pm(*self.G, "merge", "a")
        self.assertEqual(code, 0, err)
        self.assertIn("could not file flaky test %s in triage: boom"
                      % TEST_ID, out)
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "done")


class BatchMergeTest(FlakyMergeTestCase):
    def test_batch_reports_and_files_once(self):
        self.task("a")
        self.task("b")
        d = self.j(*self.G, "merge", "a", "b")
        self.assertEqual(len(d["merged"]), 2)
        self.assertEqual(d["flaky"], [{"test": TEST_ID, "error": ERROR}])
        self.assert_one_item(1, "pm merge a b (batch ")
        self.task("c")
        self.task("d")
        out = self.pm("merge", "c", "d")
        self.assertIn("warning: flaky test " + TEST_ID, out)
        self.assert_one_item(2, "pm merge c d (batch ")


    def test_batch_keeps_diagnostics_in_task_and_batch_events(self):
        self.set_machine_check()
        self.task("a")
        self.task("b")
        self.j(*self.G, "merge", "a", "b")
        self.assert_machine_event("merge", "a")
        self.assert_machine_event("merge", "b")
        self.assert_machine_event("merge_batch")


class SquadFlakyTest(FlakyMergeTestCase):
    def setUp(self):
        super().setUp()
        self.ok(*self.G, "squad", "add", "api", "--scope", "src/api/**")

    def test_into_and_integrate(self):
        self.task("a", squad="api")
        d = self.j(*self.G, "merge", "a", "--into", "squad/api")
        self.assertEqual(d["flaky"], [{"test": TEST_ID, "error": ERROR}])
        self.assert_one_item(1, "pm merge a --into squad/api (pm/a, ")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(d["flaky"], [{"test": TEST_ID, "error": ERROR}])
        self.assertEqual(d["flaky_triage"][0]["action"], "bumped")
        self.assert_one_item(
            2, "pm squad integrate api (squad/api into main, ")

    def test_merge_into_keeps_diagnostics_in_the_event(self):
        self.set_machine_check()
        self.task("a", squad="api")
        self.j(*self.G, "merge", "a", "--into", "squad/api")
        self.assert_machine_event("merge", "a")
        self.j(*self.G, "squad", "integrate", "api")
        self.assert_machine_event("squad_integrate")

    def test_integrate_no_triage(self):
        self.task("a", squad="api")
        self.ok(*self.G, "merge", "a", "--into", "squad/api", "--no-triage")
        out = self.pm("squad", "integrate", "api", "--no-triage")
        self.assertIn("warning: flaky test " + TEST_ID, out)
        self.assertEqual(self.items(), [])


class PmTestCommandTest(FlakyMergeTestCase):
    def test_pm_test_shows_flaky(self):
        d = json.loads(self.pm("--json", "test", self.repo))
        self.assertEqual(d["flaky"], [{"test": TEST_ID, "error": ERROR}])
        out = self.pm("test", self.repo)
        self.assertIn("warning: flaky test %s" % TEST_ID, out)
        self.assertEqual(self.items(), [])  # read-only
