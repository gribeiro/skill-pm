"""Fixes of QA's Sprint 12 pass (cli-fixes-s12): ``pm request list`` lists
every request (``--limit N`` says how many it left out), ``pm request
close``'s rows in the Activity feed and the Inbox, the README's API table
against the route registry, and one rule for reopened duplicates in every
counter.
"""
import json
import unittest

from pmtool import db, inbox_feed
from tests.test_request_assistant import CLICase


class RequestListShowsThemAll(CLICase):
    def add_many(self, n):
        for i in range(n):
            self.add("Request %d" % i, "--no-assistant")

    def test_every_request_by_default(self):
        self.add_many(52)
        out = self.pj("request", "list")
        self.assertEqual(len(out["requests"]), 52)
        self.assertEqual(out["more"], 0)
        ids = [r["id"] for r in out["requests"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        text = self.ok(*self.P, "request", "list")
        self.assertEqual(text.count("Request "), 52)
        self.assertNotIn("not listed", text)

    def test_limit_says_how_many_more(self):
        self.add_many(5)
        out = self.pj("request", "list", "--limit", "2")
        self.assertEqual([r["id"] for r in out["requests"]], [5, 4])
        self.assertEqual(out["more"], 3)
        text = self.ok(*self.P, "request", "list", "--limit", "2")
        self.assertIn("3 older requests not listed: raise --limit (now 2) "
                      "or drop it to list them all.", text)
        one = self.ok(*self.P, "request", "list", "--limit", "4")
        self.assertIn("1 older request not listed", one)
        self.assertEqual(self.pj("request", "list", "--limit", "5")["more"],
                         0)
        # --status counts only that status.
        out = self.pj("request", "list", "--status", "new", "--limit", "1")
        self.assertEqual(out["more"], 4)

    def test_bad_limit(self):
        for argv in (("--limit", "0"), ("--open", "--limit", "3")):
            rc, _, err = self.run_pm(*self.P, "request", "list", *argv)
            self.assertNotEqual(rc, 0, argv)
            self.assertIn("--limit", err)


class RequestCloseRows(CLICase):
    """pm request close always has its own Activity row and Inbox item
    ("Request N closed ..."), and its note is not a reply from the PM."""

    def planned(self):
        """A request the fake assistant (tests/fake_assistant.py) planned:
        it filed a task; still waiting on the PM."""
        rid = self.add("Rename the Done lane")
        v = self.settle("demo", rid)
        self.assertEqual((v["request"]["status"], v["pm_heard"]),
                         ("planned", "waiting"))
        return rid

    def request_events(self, rid):
        conn = db.connect()
        self.addCleanup(conn.close)
        rows = conn.execute("SELECT id, kind, data, task_id FROM events "
                            "WHERE kind LIKE 'request%' ORDER BY id")
        out = []
        for i, kind, data, task in rows:
            d = json.loads(data or "{}")
            if d.get("request") == rid:
                out.append({"id": i, "kind": kind, "data": d, "task_id": task,
                            "project": "demo", "ts": "", "title": None})
        return out

    def inbox_item(self, rid):
        conn = db.connect()
        self.addCleanup(conn.close)
        items = inbox_feed.inbox(conn, "demo", limit=500)["items"]
        return [i for i in items if i["key"] == "request:%d" % rid][0]

    def shown(self, evs):
        from tests.test_board_leftovers_4 import NODE, run_feed
        if not NODE:
            self.skipTest("node is not installed")
        return [r[2] for r in run_feed(evs) if r[1]]

    def test_close_as_the_status_it_has(self):
        rid = self.planned()
        self.ok(*self.P, "request", "close", str(rid), "--status", "planned")
        evs = self.request_events(rid)
        close = [e for e in evs if e["kind"] == "request_update"
                 and e["data"].get("via") == "close"]
        self.assertEqual(len(close), 1)
        self.assertEqual((close[0]["data"]["changes"],
                          close[0]["data"]["status"]), ({}, "planned"))
        self.assertEqual(inbox_feed.sentence(close[0], None),
                         "Request %d closed as planned" % rid)
        shown = self.shown(evs)
        self.assertEqual([s for s in shown if "closed" in s],
                         ["Request %d closed as planned" % rid])
        self.assertFalse([s for s in shown if "replied" in s], shown)
        item = self.inbox_item(rid)
        self.assertTrue(item["title"].startswith("Closed by the PM: "),
                        item["title"])
        self.assertNotIn("The PM replied", item["summary"])
        for e in item["events"]:
            self.assertNotIn("The PM replied", e["summary"])

    def test_closed_without_a_reply_says_no_reply(self):
        for status in ("declined", "answered"):
            rid = self.planned()
            self.ok(*self.P, "request", "close", str(rid), "--status",
                    status)
            item = self.inbox_item(rid)
            self.assertNotIn("The PM replied", item["summary"])
            self.assertNotIn("pm_heard", item)
            v = self.pj("request", "show", str(rid))
            self.assertEqual((v["phase"], v["pm_heard"], v["pm_replies"]),
                             ("closed", None, []))
            row = [r for r in self.pj("request", "list")["requests"]
                   if r["id"] == rid][0]
            self.assertEqual((row["pm_heard"], row["pm_replied"]),
                             (None, False))
            # The note stays in the thread (pm request show).
            self.assertIn("pm (", self.ok(*self.P, "request", "show",
                                          str(rid)))
            self.assertEqual(len([s for s in self.shown(
                self.request_events(rid)) if "closed" in s]), 1)

    def test_a_real_reply_still_reads_replied(self):
        rid = self.planned()
        self.ok(*self.P, "request", "reply", str(rid), "Next sprint.")
        self.ok(*self.P, "request", "close", str(rid), "--status", "planned")
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["pm_heard"], "replied")
        self.assertEqual([m["body"] for m in v["pm_replies"]],
                         ["Next sprint."])
        self.assertIn("The PM replied", self.inbox_item(rid)["summary"])

    def test_closing_twice_has_two_rows(self):
        rid = self.add("Quiet", "--no-assistant")
        self.ok(*self.P, "request", "close", str(rid), "--status",
                "declined")
        self.ok(*self.P, "request", "close", str(rid), "--status",
                "declined")
        shown = self.shown(self.request_events(rid))
        self.assertEqual([s for s in shown if "closed" in s],
                         ["Request %d closed" % rid] * 2)


if __name__ == "__main__":
    unittest.main()
