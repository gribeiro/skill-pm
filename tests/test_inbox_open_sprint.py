"""The Inbox row of a planned goal request has its own Open sprint button
(leftovers-s14, leftovers-planner-mode item 2): ``sprint`` on the item,
an ``.inbox-act`` in the row's roving Tab stop, 44 px on touch."""
import os
import time
import unittest

from pmtool import assistant, db, inbox_feed, request_goal, requests_store as rs
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_inbox import FeedTestCase, P

GOAL = {"title": "Offline mode", "outline": []}


def plan(conn, project, body="Make it work offline", sprint="Offline mode"):
    if db.get_sprint(conn, project, sprint) is None:
        db.add_sprint(conn, project, sprint)
    r = rs.add_request(conn, project, body)
    assistant.record_result(conn, project, r["id"], {"goal": GOAL})
    db.add_task(conn, project, "cache-" + str(r["id"]), "Cache data",
                sprint=sprint, labels=["from-user"],
                source="request:%d" % r["id"])
    p = request_goal.record_plan(conn, project, r["id"], sprint)
    rs.update_request(conn, project, r["id"], status="planned", via="close",
                      task_slugs=p["tasks"],
                      extra={"sprint": p["sprint"], "tasks": p["tasks"]})
    return r["id"]


class InboxItem(FeedTestCase):
    def test_sprint_on_the_planned_item_only(self):
        r = rs.add_request(self.conn, P, "Handed over only")
        assistant.record_result(self.conn, P, r["id"], {"goal": GOAL})
        self.assertNotIn("sprint", self.items()["request:%d" % r["id"]])
        rid = plan(self.conn, P)
        self.assertEqual(self.items()["request:%d" % rid]["sprint"],
                         "Offline mode")

    def test_no_link_once_the_sprint_is_gone(self):
        rid = plan(self.conn, P)
        db.delete_task(self.conn, P, "cache-%d" % rid)
        from pmtool import sprint_delete
        sprint_delete.delete_sprint(self.conn, P, "Offline mode", force=True)
        self.assertNotIn("sprint", self.items()["request:%d" % rid])


class Source(unittest.TestCase):
    def test_row_action(self):
        src = board_files.read("inbox-rows.js")
        self.assertIn('action("Open sprint"', src)
        self.assertIn("openSprint(i.project, name)", src)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InboxOpenSprintInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=8, prepare=lambda conn: plan(conn, "demo"))

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.4)
            self.b.shot(name)

    def test_keyboard_and_touch(self):
        b = self.b
        b.size(1024, 800)
        b.open("/inbox?project=demo")
        sel = "#inbox-view .inbox-sprint"
        b.wait("!!document.querySelector(%r)" % sel)
        self.assertEqual(b.js("document.querySelector(%r).getAttribute('aria-label')" % sel),
                         "Open sprint Offline mode: Planned as a sprint: Make it work offline")
        # The row takes the roving focus; Tab reaches its Open sprint.
        # The row takes the roving focus (j, as the arrow keys); Tab then reaches its
        # Open sprint.
        b.js("[...document.querySelectorAll('#inbox-view .inbox-row')].find(x => x.tabIndex === 0).focus()")
        mine = "document.querySelector(%r).closest('.inbox-line').querySelector('.inbox-row')" % sel
        for _ in range(12):
            if b.js("document.activeElement === " + mine):
                break
            b.key("j")
        b.wait("document.querySelector(%r).tabIndex === 0" % sel)
        # Only one roving row: every other row is out of the Tab order.
        self.assertEqual(b.js("[...document.querySelectorAll('#inbox-view .inbox-row')]"
                              ".filter(x => x.tabIndex === 0).length"), 1)
        b.key("Tab")
        self.assertEqual(b.js("document.activeElement.className"), "inbox-act inbox-sprint")
        self.shot("inbox-open-sprint-1024")
        b.key("Enter")
        b.wait("location.pathname === '/' && document.getElementById('sprint').value === 's:Offline mode'",
               timeout=8)
        b.size(390, 844, touch=True)
        b.open("/inbox?project=demo")
        b.wait("!!document.querySelector(%r)" % sel)
        self.assertGreaterEqual(b.js("document.querySelector(%r).getBoundingClientRect().height" % sel), 44)
        self.assertTrue(b.js("document.documentElement.scrollWidth <= window.innerWidth"))
        self.shot("inbox-open-sprint-390")
        b.size(1024, 800)


if __name__ == "__main__":
    unittest.main()
