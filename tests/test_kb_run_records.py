"""Run and merge records are written by pm, including detached completion."""

import json
import os
import shlex
import sys
from contextlib import closing
from pathlib import Path

from pmtool import db, kb, kb_run_records, kb_run_report, runs, text_mask
from tests.test_cli import git
from tests.test_kb import KBTestCase
from tests.test_merge_names_failing_tests import block
from tests.test_merge_train import TrainTestCase
from tests.test_model_registry import PLANTED
from tests.test_worker_runtime import WorkerCase


def item(header="ENTRY merge-lock", change="Check the lock owner"):
    return ("\n".join((header, "Diagnosis: A dead process leaves the lock",
                      "Change: " + change, "Result: held")) + "\n")


def report(*items):
    return "Summary\n\n```text\n" + kb_run_report.START + "\n" + "".join(
        items) + kb_run_report.END + "\n```\n"


class AutomaticKnowledgeRunTest(KBTestCase):
    def setUp(self):
        super().setUp()
        self.report = Path(self.tmp, "report.txt")
        self.problem()

    def finish(self, body=None, outcome="ok"):
        flags = ()
        if body is not None:
            self.report.write_text(body, encoding="utf-8")
            flags = ("--report", str(self.report))
        return self.pj("run", "finish", "flaky", "--outcome", outcome, *flags)

    def attempt(self):
        entry = kb.get_entry(self.conn, "demo", "merge-lock")
        return entry["attempts"][-1]

    def start(self, **kw):
        return runs.start_run(self.conn, "demo", "flaky", **kw)

    def test_report_and_brief_reads_are_recorded_once(self):
        self.start(model="opus")
        for _ in range(2):
            brief = self.pj("kb", "brief", "--task", "flaky")
            self.assertEqual([e["slug"] for e in brief["entries"]],
                             ["merge-lock"])
        body = report(item(), "bad line\n", item("ENTRY absent"), item(),
                      item("NEW How the stale lock is created",
                           change="OPENAI_API_KEY=" + PLANTED))
        rem = self.finish(body)["kb_reminder"]
        self.assertEqual({k: v for k, v in rem.items() if k != "text"}, {
            "briefed": 1, "attempts": 2, "unreviewed": 1, "outcomes": 0,
            "duplicates": 1, "malformed_lines": 1, "missing_entries": 1})
        reads = [data for kind, data in self.events() if kind == "kb_read"]
        self.assertEqual([(r["entry"], r["task"], r["run"], r["source"])
                          for r in reads], [("merge-lock", "flaky", 1, "brief")])
        a = self.attempt()
        self.assertEqual(a["provenance"]["model"], "opus")
        self.assertIn("Worker reported: held", a["rationale"])
        self.assertIsNone(a["outcome"])
        new, = kb.list_entries(self.conn, "demo", tag="unreviewed")
        self.assertEqual((new["kind"], new["tags"], new["tasks"]),
                         ("problem", ["unreviewed"], ["flaky"]))
        new_attempt, = kb.get_entry(self.conn, "demo", new["slug"])["attempts"]
        self.assertNotIn(PLANTED, new_attempt["change"])
        self.assertIn("[unreviewed]", self.pm("kb", "list"))
        self.assertIn("no open run", self.pm_err(
            "run", "finish", "flaky", "--outcome", "ok", "--report",
            str(self.report)))
        self.pj("run", "finish", "flaky", "--replace-verdict", "--verdict", "edit")
        self.assertEqual(len([e for e in self.events() if e[0] == "kb_read"]), 1)
        self.assertEqual(len(self.rows("kb_attempts")), 2)

    def test_finish_without_report_records_brief_even_when_failed(self):
        self.start()
        self.pj("kb", "brief", "--task", "flaky")
        rem = self.finish(outcome="failed")["kb_reminder"]
        self.assertEqual((rem["briefed"], rem["attempts"]), (1, 0))

    def test_unclosed_report_and_bad_file(self):
        self.start()
        self.assertIn("readable regular file", self.pm_err(
            "run", "finish", "flaky", "--outcome", "ok", "--report",
            str(self.report)))
        rem = self.finish(kb_run_report.START + "\n" + item())["kb_reminder"]
        self.assertEqual((rem["attempts"], rem["malformed_lines"]), (0, 5))

    def test_review_rework_and_a_new_run_record_the_notes(self):
        db.update_task(self.conn, "demo", "flaky", status="in_progress")
        self.start()
        self.finish(report(item()))
        self.pm("task", "move", "flaky", "in_progress", "--note",
                "Handle another lock owner")
        self.assertEqual(self.attempt()["outcome"]["status"], "failed")
        self.assertIn("Handle another lock owner",
                      self.attempt()["outcome"]["observed"])
        self.start(note="Cover the missing case")
        self.assertIn("Cover the missing case",
                      self.attempt()["outcome"]["observed"])
        self.finish(report(item()), outcome="abandoned")
        a = self.attempt()
        self.assertEqual(a["provenance"]["run"], 2)
        self.assertEqual(a["outcome"]["status"], "unknown")
        self.start()
        self.assertEqual(self.attempt()["outcome"]["status"], "unknown")

    def test_rework_while_open_is_applied_when_report_arrives(self):
        self.start()
        db.update_task(self.conn, "demo", "flaky", status="review")
        db.update_task(self.conn, "demo", "flaky", status="in_progress",
                       notes="Fix before review")
        self.finish(report(item()))
        self.assertIn("Fix before review", self.attempt()["outcome"]["observed"])

    def test_forced_start_records_abandoned_run(self):
        self.start()
        self.pj("kb", "brief", "--task", "flaky")
        kb.add_attempt(self.conn, "demo", "merge-lock", "retry",
                       prov={"task": "flaky", "run": 1})
        started = self.start(force=True)
        self.assertEqual(started["abandoned"]["kb"]["briefed"], 1)
        self.assertEqual(self.attempt()["outcome"]["status"], "unknown")

    def test_person_can_correct_and_automatic_events_preserve_it(self):
        self.start()
        self.finish(report(item()))
        args = (self.conn, "demo", "flaky")
        sha = "c" * 40
        self.assertEqual(kb_run_records.merge_pass(*args, sha), {"outcomes": 1})
        self.assertEqual(kb_run_records.merge_pass(*args, sha), {"outcomes": 0})
        self.assertEqual(self.attempt()["basis"], "claimed")
        kb.record_outcome(self.conn, "demo", "merge-lock", 1, "mixed",
                          observed="Fixed on only one machine", correct=True,
                          writer=text_mask.USER)
        self.start(note="Try on another host")
        self.assertEqual(kb_run_records.merge_pass(*args, "d" * 40),
                         {"outcomes": 0})
        a = self.attempt()
        self.assertEqual(len(a["outcomes"]), 2)
        self.assertEqual((a["outcome"]["status"], a["basis"]),
                         ("mixed", "observed"))

    def test_merge_failure_records_test_names_and_later_pass(self):
        repo = self.make_repo()
        args = ("-p", "demo", "--repo", repo)
        failure = block("FAIL", "m.C.test_lock", "AssertionError: still locked")
        cmd = "printf '%s\\n' " + shlex.quote(failure) + "; exit 1"
        self.ok(*args, "project", "set", "--base", "main", "--test-cmd", cmd)
        git(repo, "checkout", "-qb", "pm/flaky")
        Path(repo, "fix.txt").write_text("fix\n")
        git(repo, "add", "fix.txt")
        git(repo, "commit", "-qm", "fix")
        git(repo, "checkout", "-q", "main")
        db.update_task(self.conn, "demo", "flaky", status="in_progress")
        self.start()
        self.finish(report(item()))
        _, err = self.pm_fail(*args, "merge", "flaky", "--no-push")
        self.assertIn("knowledge base: recorded 1 outcome", err)
        code, out, err = self.run_pm("--json", *args, "merge", "flaky", "--no-push")
        self.assertEqual(code, 2, err)
        self.assertEqual(json.loads(out)["kb_reminder"]["outcomes"], 0)
        a = self.attempt()
        self.assertEqual(len(a["outcomes"]), 1)
        self.assertEqual(a["outcome"]["observed"],
                         "pm merge: tests failed — m.C.test_lock")
        self.ok(*args, "project", "set", "--test-cmd", "true")
        d = self.j(*args, "merge", "flaky", "--no-push")
        self.assertEqual(d["kb_reminder"]["outcomes"], 1)
        self.assertEqual(self.attempt()["outcome"]["observed"],
                         "pm merge: the project's tests passed at " + d["merge_sha"])

    def test_launched_json_selects_final_message_and_skips_tool_output(self):
        locations = {
            "codex": [
                {"type": "item.completed", "item": {"type": "agent_message",
                                                    "text": report(item())}},
                {"type": "item.completed", "item": {"type": "command_execution",
                                                    "aggregated_output": "tool"}},
                {"type": "item.completed", "item": {"type": "agent_message",
                                                    "text": "Actual final text"}}],
            "claude": [
                {"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "Interim text"}]}},
                {"type": "result", "result": report(item())}],
        }
        for runner, messages in locations.items():
            with self.subTest(runner=runner):
                path = Path(self.tmp, runner + ".jsonl")
                path.write_text("\n".join(map(json.dumps, messages)))
                read = kb_run_report.from_transcript(
                    self.conn, {"runner": runner, "transcript": str(path)})
                self.assertEqual(read, "Actual final text" if runner == "codex"
                                 else report(item()))


class AutomaticKnowledgeBatchTest(TrainTestCase):
    def test_batch_claim_uses_checked_sha_and_drop_has_its_failed_test(self):
        failure = shlex.quote(block("ERROR", "m.C.test_rejected", "RuntimeError: broke"))
        check = "if test -f rejected.txt; then printf '%s\\n' " + failure + "; exit 1; fi"
        self.ok(*self.G, "project", "set", "--test-cmd", check)
        for slug in ("landed", "second", "rejected"):
            self.task(slug, run="open")
            path = Path(self.tmp, slug + "-report.txt")
            path.write_text(report(item("ENTRY setup")))
            self.ok(*self.G, "run", "finish", slug, "--outcome", "ok",
                    "--report", str(path))
        d = self.merge("landed", "second", "rejected")
        self.assertEqual(len(d["merged"]), 2)
        rejected, = d["dropped"]
        self.assertEqual(rejected["kb_reminder"]["outcomes"], 1)
        with closing(db.connect()) as conn:
            project = d["project"]
            attempts = kb.get_entry(conn, project, "setup")["attempts"]
            outcomes = {a["provenance"]["task"]: a["outcome"] for a in attempts}
            for landed in d["merged"]:
                o = outcomes[landed["slug"]]
                self.assertEqual(o["provenance"]["commit"], d["head_after"])
                self.assertEqual(o["status"], "worked")
            self.assertEqual(outcomes["rejected"]["observed"],
                             "pm merge: tests failed — m.C.test_rejected")


class AutomaticKnowledgeWalkthroughTest(WorkerCase):
    def test_launch_to_merge_without_a_kb_command(self):
        # Project setup creates the `setup` entry. The fake runner uses it,
        # reports a new problem, commits and exits.
        fake = """#!%s
import subprocess
from pathlib import Path
Path("work.txt").write_text("done\\n")
subprocess.run(["git", "add", "work.txt"], check=True)
subprocess.run(["git", "commit", "-qm", "fake fix"], check=True)
print(%r)
""" % (sys.executable, report(item("ENTRY setup"),
                               item("NEW A problem discovered by the worker")))
        Path(self.fake).write_text(fake)
        self.pm("project", "set", "--test-cmd", "test -f work.txt")
        self.launch()
        task, run = self.worker_finished()
        self.assertEqual((task["status"], run["outcome"]), ("review", "ok"))
        end, = self.events("run_finish")
        self.assertEqual((end["data"]["kb"]["briefed"],
                          end["data"]["kb"]["attempts"]), (1, 2))
        landed = self.pj("merge", "t1", "--no-push")
        self.assertEqual(landed["kb_reminder"]["outcomes"], 2)
        with closing(db.connect()) as conn:
            slugs = ["setup"] + [e["slug"] for e in kb.list_entries(
                conn, "demo", tag="unreviewed")]
            self.assertEqual(len(slugs), 2)
            for slug in slugs:
                a, = kb.get_entry(conn, "demo", slug)["attempts"]
                self.assertEqual((a["basis"], a["outcome"]["status"]),
                                 ("claimed", "worked"))
                self.assertEqual(a["outcome"]["provenance"]["commit"],
                                 landed["merge_sha"])

    def test_failed_wrapper_records_report_without_a_pm_command(self):
        Path(self.fake).write_text(
            "#!%s\nprint(%r)\nraise SystemExit(3)\n"
            % (sys.executable, report(item("ENTRY setup"))))
        self.launch()
        task, run = self.worker_finished()
        self.assertEqual((task["status"], run["outcome"]),
                         ("in_progress", "failed"))
        event, = self.events("run_finish")
        self.assertEqual(event["data"]["kb"]["attempts"], 1)

    def test_stopped_worker_records_an_abandoned_attempt(self):
        fake = """#!%s
import signal
import time
from pathlib import Path
signal.signal(signal.SIGINT, lambda *_: exit(130))
print(%r, flush=True)
Path("ready").touch()
deadline = time.monotonic() + 30
while Path("ready").is_file() and time.monotonic() < deadline:
    time.sleep(.05)
""" % (sys.executable, report(item("ENTRY setup")))
        Path(self.fake).write_text(fake)
        self.launch()
        self.wait_for(Path(self.wt(), "ready").exists)
        self.pj("worker", "stop", "t1")
        _, run = self.worker_finished()
        self.assertEqual(run["outcome"], "abandoned")
        with closing(db.connect()) as conn:
            attempt, = kb.get_entry(conn, "demo", "setup")["attempts"]
            self.assertEqual(attempt["outcome"]["status"], "unknown")
