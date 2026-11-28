"""Requests waiting on the PM (``pmtool/request_waiting.py``): ``pm request
list --open|--waiting``, ``ack``, ``reply`` and ``close`` clearing it,
``requests_waiting`` in ``pm status`` / ``pm orient``, the Inbox's request
text, the board's wording, the PM skill, and ``pm task lint`` for sub-tasks
and template details with their own done definition.

No real claude session is started: the assistant's outcomes are recorded
with the assistant-only ``pm request result`` (as the real one does) or
``assistant._fail``; one case runs the fake ``claude`` of
tests/fake_assistant.py end to end.
"""
import json
import os
import unittest

from pmtool import (assistant, db, inbox_feed, request_waiting,
                    requests_store as rs, task_templates)
from tests import board_files
from tests.test_inbox import FeedTestCase, P
from tests.test_request_assistant import CLICase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class WaitingCLI(CLICase):
    def file_task(self, rid, slug):
        self.ok(*self.P, "task", "add", slug, "Filed for #%d" % rid,
                "--label", "from-user", "--detail", "Done when: it works.")

    def waiting(self, flag="--open"):
        return {r["id"]: r for r in
                self.pj("request", "list", flag)["requests"]}

    def status(self):
        return self.pj("status")

    def test_filed_tasks_wait_until_the_pm_replies(self):
        rid = self.add("Make the export faster", "--no-assistant")
        self.file_task(rid, "faster-export")
        out = self.pj("request", "result", str(rid), "--data", json.dumps(
            {"understood": "You want a faster export.",
             "tasks": ["faster-export"]}))
        self.assertEqual(out["status"], "planned")
        rows = self.waiting()
        self.assertEqual(list(rows), [rid])
        r = rows[rid]
        self.assertEqual((r["status"], r["waiting_on_pm"], r["pm_heard"],
                          r["waiting_reason"]),
                         ("planned", True, "waiting",
                          "1 task filed, not acknowledged"))
        self.assertEqual(self.waiting("--waiting"), rows)
        st = self.status()
        self.assertEqual((st["requests_waiting"]["count"],
                          st["requests_waiting"]["ids"]), (1, [rid]))
        self.assertEqual(st["requests_waiting_on_pm"], st["requests_waiting"])
        self.assertEqual([t["slug"] for t in st["from_user_unstarted"]],
                         ["faster-export"])
        text = self.ok(*self.P, "status")
        self.assertIn("Requests waiting on the PM: #%d 1 task filed, not "
                      "acknowledged" % rid, text)
        self.assertIn("Filed for the user, not started yet: faster-export "
                      "(no sprint)", text)
        orient = self.pj("orient")["project"]
        self.assertEqual(orient["requests_waiting"]["ids"], [rid])
        self.assertIn("Requests waiting on the PM", self.ok(*self.P, "orient"))
        self.assertIn("waiting on the PM since",
                      self.ok(*self.P, "request", "show", str(rid)))

        self.ok(*self.P, "request", "reply", str(rid), "On it: next sprint.")
        self.assertEqual(self.waiting(), {})
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["pm_waiting"], v["pm_heard"]), (None, "replied"))
        st = self.status()
        self.assertEqual(st["requests_waiting"],
                         {"count": 0, "ids": [], "requests": []})
        self.assertNotIn("Requests waiting", self.ok(*self.P, "status"))
        # A run started on the task: no longer "not started".
        self.ok(*self.P, "run", "start", "faster-export")
        self.assertEqual(self.status()["from_user_unstarted"], [])

    def test_question_answered_waits_until_acknowledged(self):
        rid = self.add("Why is the export slow?", "--no-assistant")
        out = self.pj("request", "result", str(rid), "--data", json.dumps(
            {"understood": "You ask why.", "answer": "It reads every row."}))
        self.assertEqual(out["status"], "answered")
        self.assertEqual(self.waiting()[rid]["waiting_reason"],
                         "answered by the assistant, not acknowledged")
        v = self.pj("request", "ack", str(rid))
        self.assertEqual(v["pm_replies"][-1]["body"],
                         "The PM has seen this and is on it.")
        self.assertEqual(self.waiting(), {})
        # Something new after the acknowledgement waits again.
        self.ok(*self.P, "request", "result", str(rid), "--data", json.dumps(
            {"understood": "u", "instructions": ["Pause the export."]}))
        self.assertEqual(self.waiting()[rid]["waiting_reason"],
                         "instruction for the PM, not acknowledged")
        self.pj("request", "ack", str(rid), "Paused it.")
        self.assertEqual(self.waiting(), {})

    def test_failed_and_no_assistant_wait_until_closed(self):
        failed = self.add("Do X", "--no-assistant")
        plain = self.add("Do Y", "--no-assistant")
        conn = db.connect()
        assistant._fail(conn, "demo", failed, "crash", "", "exit status 1")
        conn.close()
        rows = self.waiting()
        self.assertEqual(list(rows), [failed, plain])  # oldest first
        self.assertEqual(rows[failed]["waiting_reason"],
                         "assistant failed (the assistant crashed)")
        self.assertEqual(rows[plain]["waiting_reason"],
                         "sent straight to the PM (no assistant)")
        self.ok(*self.P, "request", "close", str(failed), "--status",
                "declined")
        v = self.pj("request", "show", str(failed))
        # The close's note is in the thread (kind "close"), not a reply.
        self.assertEqual(v["pm_replies"], [])
        self.assertEqual([(m["kind"], m["body"]) for m in v["messages"]
                          if m["author"] == "pm"],
                         [("close", "Closed as declined.")])
        self.assertIsNone(v["pm_heard"])
        self.ok(*self.P, "request", "reply", str(plain), "Doing Y.")
        self.ok(*self.P, "request", "close", str(plain), "--status",
                "planned", "--task", "old")
        v = self.pj("request", "show", str(plain))
        # Already acknowledged: closing adds no second message.
        self.assertEqual([m["body"] for m in v["pm_replies"]], ["Doing Y."])
        self.assertEqual(self.waiting(), {})
        self.assertEqual(self.ok(*self.P, "request", "list", "--waiting"),
                         "no requests waiting on the PM\n")

    def test_assistant_owned_and_withdrawn_do_not_wait(self):
        rid = self.add("x", "--no-assistant")
        conn = db.connect()
        rs.update_request(conn, "demo", rid, status="working")
        self.assertEqual(request_waiting.waiting_ids(conn, "demo"), {})
        rs.update_request(conn, "demo", rid, status="declined")
        self.assertEqual(request_waiting.waiting_ids(conn, "demo"), {})
        rs.update_request(conn, "demo", rid, status="new")
        self.assertEqual(list(request_waiting.waiting_ids(conn, "demo")),
                         [rid])
        conn.close()

    def test_end_to_end_with_the_fake_assistant(self):
        rid = self.add("rename the Done lane to Shipped")
        v = self.settle("demo", rid)
        self.assertEqual(v["request"]["status"], "planned")
        self.assertEqual(v["pm_heard"], "waiting")
        self.assertEqual(list(self.waiting()), [rid])
        self.assertEqual(self.status()["requests_waiting"]["ids"], [rid])
        self.ok(*self.P, "request", "reply", str(rid), "Planned it.")
        self.assertEqual(self.waiting(), {})


class InboxText(FeedTestCase):
    def test_request_item_says_whether_the_pm_picked_it_up(self):
        r = rs.add_request(self.conn, P, "Add dark screenshots")
        rid, key = r["id"], "request:%d" % r["id"]
        assistant.record_result(self.conn, P, rid, {
            "understood": "u", "answer": "They exist already."})
        i = self.items()[key]
        self.assertEqual((i["section"], i["pm_heard"]), ("results", "waiting"))
        self.assertTrue(i["summary"].endswith(
            ". The PM hasn't picked this up yet"), i["summary"])
        # 20 minutes later, the PM at work meanwhile: say how long.
        since = request_waiting.waiting_ids(self.conn, P)[rid]
        db.log_event(self.conn, P, "merge", self.tid("login"), {})
        later = db._parse_now_ts(since).timestamp() + 20 * 60
        from datetime import datetime, timezone
        now = datetime.fromtimestamp(later, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        i = self.items(now=now)[key]
        self.assertIn("The PM hasn't picked this up yet: waiting 20 min "
                      "while the PM worked on other things", i["summary"])
        rs.add_message(self.conn, P, rid, "Thanks, closing.", author="pm")
        i = self.items()[key]
        self.assertEqual(i["pm_heard"], "replied")
        self.assertTrue(i["summary"].endswith(". The PM replied"))

    def test_waiting_on_you_items_are_left_alone(self):
        r = rs.add_request(self.conn, P, "Add dark screenshots")
        assistant.record_questions(self.conn, P, r["id"], {"questions": [{
            "header": "Where", "question": "Which section?",
            "options": [{"label": "A", "description": "a"},
                        {"label": "B", "description": "b"}]}]})
        i = self.items()["request:%d" % r["id"]]
        self.assertEqual(i["section"], "waiting")
        self.assertNotIn("pm_heard", i)


class BoardAndSkill(unittest.TestCase):
    def test_board_wording(self):
        # While it waits: its wait lines (request-wait.js, pinned in
        # tests/test_request_wait_board.py); once replied: "The PM replied after
        # N min" in the status and the rows.
        view = board_files.read("ask-view.js")
        self.assertIn('replied: "The PM replied"', view)
        self.assertIn("heardText(v)", view)          # the Ask box status
        self.assertIn("heardText(r)", view)          # Your requests
        req = board_files.read("requests.js")
        self.assertIn("heardText(r)", req)
        self.assertIn("ui.requestReplyText(r)", req)

    def test_skill_reads_requests_waiting(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = f.read()
        orient = skill[skill.index("## 0. Orient first"):
                       skill.index("## 1. What to do")]
        rules = skill[skill.index("## Autonomy rules"):
                      skill.index("## 0. Orient first")]
        for part in (orient, rules):
            self.assertIn("requests_waiting", part)
            self.assertIn("from_user_unstarted", part)
            self.assertIn("pm request reply", part)
        self.assertNotIn("request list --open", skill)
        self.assertIn("ahead of other work of the same priority", rules)


class LintCLI(CLICase):
    def test_sub_task_uses_its_parents_done_definition(self):
        self.ok(*self.P, "task", "add", "parent", "Parent", "--detail",
                "Small fixes.\n\nDone when: every sub-task is fixed.")
        self.ok(*self.P, "task", "add", "child", "Child", "--parent",
                "parent", "--detail", "The header overlaps on phones.")
        self.ok(*self.P, "task", "add", "loner", "Loner", "--detail",
                "No definition here.")
        self.ok(*self.P, "task", "add", "bare", "Bare parent", "--detail",
                "Nothing.")
        self.ok(*self.P, "task", "add", "orphan", "Orphan", "--parent",
                "bare", "--detail", "Also nothing.")
        d = self.pj("task", "lint", "child")
        self.assertEqual((d["ok"], d["tasks"][0]["problems"]), (True, []))
        for slug in ("loner", "orphan"):
            rc, out, _ = self.run_pm(*self.P, "task", "lint", slug)
            self.assertEqual(rc, 1, out)
            self.assertIn("no done definition", out)
        out = self.ok(*self.P, "task", "lint", "child", "parent")
        self.assertIn("2 tasks OK", out)
        # A sub-task's own blanks still fail.
        self.ok(*self.P, "task", "update", "child", "--detail",
                "Fix [[the thing]].")
        rc, out, _ = self.run_pm(*self.P, "task", "lint", "child")
        self.assertEqual(rc, 1, out)
        self.assertIn("1 unfilled template blank", out)

    def test_template_detail_with_its_own_done_definition(self):
        detail = ("Parent for small board findings; one commit per item.\n\n"
                  "Done when: every item is fixed and covered by a test.")
        self.ok(*self.P, "task", "add", "leftovers", "Board leftovers",
                "--template", "chore", "--detail", detail)
        t = self.pj("task", "show", "leftovers")
        self.assertEqual(t["detail"], detail)
        self.assertEqual(t["labels"], ["chore"])
        d = self.pj("task", "lint", "leftovers")
        self.assertEqual((d["ok"], d["tasks"][0]["problems"]), (True, []))
        # Text without a done definition still goes into the skeleton.
        self.ok(*self.P, "task", "add", "plain", "Plain", "--template",
                "chore", "--detail", "Move the commands out of cli.py.")
        t = self.pj("task", "show", "plain")
        self.assertIn("## Why", t["detail"])
        self.assertIn("Move the commands out of cli.py.", t["detail"])


class LintUnit(unittest.TestCase):
    def test_lint_with_parent_detail(self):
        self.assertEqual(task_templates.lint("x", "Done when: y works."), [])
        self.assertEqual(len(task_templates.lint("x", "Done when:")), 1)
        self.assertEqual(len(task_templates.lint("x", None)), 1)
        self.assertEqual(task_templates.lint("Done when: mine.", "nothing"),
                         [])


if __name__ == "__main__":
    unittest.main()
