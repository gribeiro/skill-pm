"""Sprint 13 leftovers (leftovers-s13): small fixes, one test class each."""

import json
import unittest

from pmtool import db, inbox_feed
from tests.test_board_leftovers_4 import NODE, ev, run_feed
from tests.test_qa import P, QATestCase
from tests.test_request_assistant import CLICase


class QADeliveredUsesDuplicateRule(QATestCase):
    """qa.py's delivered list leaves out only a done duplicate
    (db.done_duplicate), so a reopened duplicate is listed."""

    def close_then_mark_duplicate(self):
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "task", "relate", "logout", "duplicate", "login")

    def test_done_duplicate_left_out(self):
        self.close_then_mark_duplicate()
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(q["delivered"], ["login"])

    def test_reopened_duplicate_listed(self):
        self.close_then_mark_duplicate()
        self.ok(*P, "task", "move", "logout", "backlog")
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(sorted(q["delivered"]), ["login", "logout"])


# pm request result's request_update (via: "result") on a request nobody
# was working on, and on one the assistant was working on.
RESULT_SAMPLES = [
    ev(1, "request_update", {"request": 4, "via": "result", "status": "planned",
                             "changes": {"status": {"new": "planned", "old": "new"},
                                         "task_slugs": {"new": ["a", "b"], "old": []}}}),
    ev(2, "request_update", {"request": 4, "via": "result", "status": "answered",
                             "changes": {"status": {"new": "answered", "old": "new"}}}),
    ev(3, "request_update", {"request": 4, "via": "result", "status": "answered",
                             "changes": {}}),
    ev(4, "request_update", {"request": 4, "via": "result", "status": "planned",
                             "changes": {"status": {"new": "planned", "old": "working"},
                                         "task_slugs": {"new": ["a"], "old": []}}}),
]
for _e in RESULT_SAMPLES:
    _e["title"] = None


class ResultWithoutAssistantIsNotAClose(CLICase):
    """pm request result on a request no assistant is working on (the
    --no-assistant path) reads "Result filed for request N", not "closed"."""

    def test_feed_sentence(self):
        rid = self.add("Make the export faster", "--no-assistant")
        self.ok(*self.P, "task", "add", "faster-export", "Faster export",
                "--label", "from-user")
        self.pj("request", "result", str(rid), "--data", json.dumps(
            {"understood": "You want a faster export.",
             "tasks": ["faster-export"]}))
        conn = db.connect()
        try:
            e = [e for e in db.list_events(conn, "demo")
                 if e["kind"] == "request_update"][-1]
        finally:
            conn.close()
        self.assertEqual(inbox_feed.sentence(e, None),
                         "Result filed for request %d: 1 task" % rid)

    def test_python_words(self):
        said = [inbox_feed.request_update_text(e["data"])
                for e in RESULT_SAMPLES]
        self.assertEqual(said, [
            "Result filed for request 4: 2 tasks",
            "Result filed for request 4",
            "Result filed for request 4",
            "The PM assistant filed 1 task for request 4"])


@unittest.skipUnless(NODE, "node is not installed")
class ResultWordsAgreeWithTheFeed(unittest.TestCase):
    """The Inbox (inbox_feed.py) and the feed (feed-rows.js) agree."""

    def test_same_sentences(self):
        feed = {r[0]: r[2] for r in run_feed(RESULT_SAMPLES)}
        for e in RESULT_SAMPLES:
            with self.subTest(id=e["id"]):
                self.assertEqual(inbox_feed.sentence(e, None), feed[e["id"]])
