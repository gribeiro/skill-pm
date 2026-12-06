"""Failure summaries survive trimming and follow the branch rejected by pm."""

import contextlib
import io
import shlex
import types
import unittest
from unittest import mock

from pmtool import merge_test_failures
from scripts import run_tests
from tests.test_merge_train import TrainTestCase


def block(kind, test, error, label="m.C"):
    return "\n".join(["=" * 70, f"{kind}: {test}  [{label}]", "-" * 70,
                      error])


def bad_check(filename, output):
    return ("if [ -f %s ]; then printf '%%s\\n' %s; "
            "printf '%%23000s\\n' 'slow tests'; rc=1; fi"
            % (filename, shlex.quote(output)))


class MergeFailureParserTest(unittest.TestCase):
    def test_runner_report(self):
        base = {"run": 3, "skipped": 0, "failures": [], "errors": [],
                "unexpected": [], "times": {}}
        fail = dict(base, failures=[
            ("m.C.test_fail (case=1)", "Traceback (most recent call last):\n"
             '  File "test_m.py", line 1, in test_fail\n'
             "    self.fail()\nAssertionError: first line\nsecond line")],
            errors=[("setUpClass (m.D)", "RuntimeError: setup failed")])
        retried = dict(base, errors=[("m.E.test_retry", "RuntimeError: retry")])
        out = io.StringIO()
        with mock.patch.object(run_tests, "write_flaky_log"), \
                contextlib.redirect_stdout(out):
            rc = run_tests.report([("m.C", fail, "")], 1.0, 1,
                                  types.SimpleNamespace(slowest=0), ["m"],
                                  [("m.E", retried, 1)])
        self.assertEqual(rc, 1)
        self.assertEqual(merge_test_failures.parse(out.getvalue()), {
            "failed_tests": [
                {"test": "m.C.test_fail (case=1)", "kind": "FAIL",
                 "error": "AssertionError: first line"},
                {"test": "setUpClass (m.D)", "kind": "ERROR",
                 "error": "RuntimeError: setup failed"}],
            "flaky": [{"test": "m.E.test_retry", "error": "RuntimeError: retry"}],
        })

    def test_caps_and_deduplication(self):
        retry = block("FAIL", "m.C.test_retry", "transient")
        long = block("ERROR", "long." + "a" * 400, "ValueError: " + "x" * 400)
        more = [block("FAIL", f"m.C.test_{i}", "") for i in range(60)]
        output = "\n".join([retry, long, long] + more
                           + ["FLAKY: m.C.test_retry :: transient"])
        summary = merge_test_failures.parse(output)
        failed = summary["failed_tests"]
        self.assertEqual(len(failed), 50)
        self.assertEqual(len(failed[0]["test"]), 300)
        self.assertEqual(len(failed[0]["error"]), 300)
        self.assertEqual(failed[1], {"test": "m.C.test_0", "kind": "FAIL",
                                     "error": ""})
        self.assertNotIn("m.C.test_retry", {row["test"] for row in failed})

    def test_unknown_output(self):
        self.assertEqual(merge_test_failures.parse("ERROR: missing tool\n"),
                         {"failed_tests": []})


class MergeFailureReportingTest(TrainTestCase):
    def set_check(self, cmd):
        self.ok(*self.G, "project", "set", "--test-cmd", cmd)

    def failure_event(self, kind):
        events = self.j(*self.G, "log", "--limit", "100")["events"]
        return next(event["data"] for event in events if event["kind"] == kind)

    def test_exhausted_batch_reports_the_unattributed_failed_run(self):
        self.set_check("rc=0; " + bad_check("b.txt", block(
            "FAIL", "m.C.test_b", "AssertionError: b")) + '; exit "$rc"')
        for name in "abc":
            self.task(name)
        args = ("a", "b", "c", "--max-test-runs", "1")
        data = self.merge(*args, rc=1)
        self.assertTrue(data["tests"]["exhausted"])
        self.assertEqual(data["merged"], [])
        self.assertEqual([row["reason"] for row in data["dropped"]],
                         ["untested"] * 3)
        self.assertTrue(all("failed_tests" not in row for row in data["dropped"]))
        [failed] = data["tests"]["failed_runs"]
        self.assertEqual(failed["run"], 1)
        self.assertEqual(failed["returncode"], 1)
        self.assertEqual(failed["failed_tests"], [
            {"test": "m.C.test_b", "kind": "FAIL", "error": "AssertionError: b"}])
        self.assertTrue(failed["output_tail"].endswith("slow tests"))
        self.assertNotIn("m.C.test_b", failed["output_tail"])
        [event_run] = self.failure_event("merge_batch")["tests"]["failed_runs"]
        self.assertEqual(event_run, dict(
            failed, output_tail=failed["output_tail"][-1000:]))
        code, out, err = self.run_pm(*self.G, "merge", *args)
        self.assertEqual(code, 1, err)
        self.assertIn("Test run 1 failed (rc 1):", out)
        self.assertIn("FAIL m.C.test_b: AssertionError: b", out)

    def test_each_drop_has_the_failure_from_its_own_run(self):
        self.set_check("rc=0; " + bad_check("a.txt", block(
            "FAIL", "m.C.test_a", "AssertionError: a")) + "; " + bad_check(
            "b.txt", block("ERROR", "m.C.test_b", "RuntimeError: b")
            + "\nFLAKY: m.C.test_retry :: transient") + '; exit "$rc"')
        for name in "abc":
            self.task(name)
        data = self.merge("a", "b", "c")
        self.assertEqual([row["slug"] for row in data["merged"]], ["c"])
        self.assertEqual(data["tests"]["runs"], 5)
        a, b = data["dropped"]
        self.assertEqual(a["failed_tests"], [
            {"test": "m.C.test_a", "kind": "FAIL", "error": "AssertionError: a"}])
        self.assertEqual(b["failed_tests"], [
            {"test": "m.C.test_b", "kind": "ERROR", "error": "RuntimeError: b"}])
        self.assertNotIn("m.C.test_b", b["output_tail"])
        self.assertNotIn("flaky", data)
        self.assertEqual(b["flaky"], [
            {"test": "m.C.test_retry", "error": "transient"}])
        failed_runs = data["tests"]["failed_runs"]
        self.assertEqual([row["run"] for row in failed_runs], [1, 2, 3, 4])
        self.assertEqual([row["test"] for row in failed_runs[0]["failed_tests"]],
                         ["m.C.test_a", "m.C.test_b"])
        for drop, index in ((a, 1), (b, 3)):
            failure = failed_runs[index]
            self.assertEqual({key: drop[key] for key in failure}, failure)
        event = self.failure_event("merge_batch")
        self.assertEqual(event["tests"]["failed_runs"], [
            dict(row, output_tail=row["output_tail"][-1000:]) for row in failed_runs])
        self.assertEqual(event["dropped"], [
            {"slug": "a", "reason": "tests_failed", "run": 2,
             "failed_tests": a["failed_tests"]},
            {"slug": "b", "reason": "tests_failed", "run": 4,
             "failed_tests": b["failed_tests"], "flaky": b["flaky"]}])
        code, out, err = self.run_pm(*self.G, "merge", "a", "b")
        self.assertEqual(code, 1, err)
        self.assertIn("Failed tests:\n        FAIL m.C.test_a: AssertionError: a",
                      out)
        self.assertIn("ERROR m.C.test_b: RuntimeError: b", out)
        self.assertIn("warning: flaky test m.C.test_retry", out)

    def test_single_failure_has_text_json_and_an_event(self):
        self.task("bad", run="open")
        self.set_check("rc=0; " + bad_check(
            "bad.txt", block("FAIL", "m.C.test_bad", "AssertionError: bad")
            + "\nFLAKY: m.C.test_retry :: transient") + '; exit "$rc"')
        before = self.main()
        status = self.show("bad")["status"]
        data = self.merge("bad", rc=2)
        self.assertIn("tests failed after merging pm/bad", data["error"])
        self.assertEqual(data["failed_tests"], [
            {"test": "m.C.test_bad", "kind": "FAIL",
             "error": "AssertionError: bad"}])
        self.assertEqual(data["flaky"], [
            {"test": "m.C.test_retry", "error": "transient"}])
        event = self.failure_event("merge_failed")
        self.assertEqual(event["failed_tests"], data["failed_tests"])
        self.assertEqual(event["flaky"], data["flaky"])
        self.assertEqual(event["slug"], "bad")
        _, err = self.pm_fail(*self.G, "merge", "bad")
        self.assertIn("Failed tests:\n  FAIL m.C.test_bad: AssertionError: bad",
                      err)
        self.assertIn("warning: flaky test m.C.test_retry", err)
        self.assertEqual(self.main(), before)
        self.assertEqual(self.show("bad")["status"], status)
        runs = self.j(*self.G, "run", "list", "bad")["runs"]
        self.assertIsNone(runs[0]["outcome"])

    def test_unknown_command_keeps_the_tail(self):
        self.task("bad", {"broken.txt": "broken"})
        data = self.merge("bad", rc=2)
        self.assertEqual(data["failed_tests"], [])
        self.assertIn("Test output tail: BROKEN: broken.txt is here",
                      data["error"])
