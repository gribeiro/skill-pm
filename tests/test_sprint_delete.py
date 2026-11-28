"""Delete an empty planned sprint (leftovers-s14, leftovers-planner-mode
item 1): ``pm sprint delete``, ``DELETE /api/sprints/<project>/<sprint>``,
the sprint strip's "Delete sprint", and Undo of a planned goal deleting the
empty sprint made for it."""
import json
import os
import time
import unittest

from pmtool import assistant, db, request_goal, requests_store as rs, server
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_request_assistant import CLICase
from tests.test_server import ServerTestCase

GOAL = {"title": "Offline mode", "outline": ["Cache data"]}


def old_plan(conn, project, rid, sprint):
    """A plan whose tasks are all gone, written as the PM's plan message
    is stored (``pm request close`` refuses a plan with no task now, but
    plans in the data with none still load)."""
    rs.add_message(conn, project, rid, json.dumps(
        {"kind": "plan", "sprint": sprint, "tasks": [], "new_sprint": True,
         "status": "planned"}), author="pm", via="close")


class SprintDeleteCLI(CLICase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "Sprint 1")
        self.ok(*self.P, "sprint", "start", "Sprint 1")

    def fail_(self, *argv):
        code, out, err = self.run_pm(*argv)
        self.assertNotEqual(code, 0, out)
        return err

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def goal_planned(self, sprint="Offline mode", tasks=("cache",)):
        rid = self.add("offline", "--no-assistant")
        self.pj("request", "result", str(rid), "--data",
                json.dumps({"goal": GOAL}))
        if self.conn().execute("SELECT 1 FROM sprints WHERE name = ?",
                               (sprint,)).fetchone() is None:
            self.ok(*self.P, "sprint", "add", sprint)
        for slug in tasks:
            self.ok(*self.P, "task", "add", slug, "Do " + slug, "--sprint",
                    sprint, "--label", "from-user", "--request", str(rid))
        self.pj("request", "close", str(rid), "--status", "planned",
                "--sprint", sprint)
        return rid

    def test_refusals_and_delete(self):
        err = self.fail_(*self.P, "sprint", "delete", "Sprint 1")
        self.assertIn("can't delete sprint 'Sprint 1': it is active; only a "
                      "planned sprint can be deleted", err)
        self.ok(*self.P, "sprint", "add", "Later")
        self.ok(*self.P, "task", "add", "x", "X", "--sprint", "Later")
        err = self.fail_(*self.P, "sprint", "delete", "Later")
        self.assertIn("it has 1 task (archived ones count)", err)
        self.ok(*self.P, "task", "update", "x", "--sprint", "")
        self.ok(*self.P, "sprint", "update", "Later", "--health", "on-track",
                "--text", "fine")
        self.assertIn("it has 1 sprint update",
                      self.fail_(*self.P, "sprint", "delete", "Later"))
        self.assertIn("no sprint 'Nope'",
                      self.fail_(*self.P, "sprint", "delete", "Nope"))
        self.ok(*self.P, "sprint", "add", "Empty")
        self.assertEqual(self.ok(*self.P, "sprint", "delete", "Empty").strip(),
                         "deleted sprint Empty")
        self.assertIsNone(db.get_sprint(self.conn(), "demo", "Empty"))
        ev = db.list_events(self.conn(), "demo", limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]["sprint"]),
                         ("sprint_delete", "Empty"))

    def test_a_plan_naming_it_needs_force(self):
        rid = self.goal_planned()
        # Its task dropped since: the sprint is empty, the plan names it.
        self.ok(*self.P, "task", "drop", "cache", "--yes")
        err = self.fail_(*self.P, "sprint", "delete", "Offline mode")
        self.assertIn("request #%d was planned into it; use --force" % rid, err)
        out = self.ok(*self.P, "sprint", "delete", "Offline mode", "--force")
        self.assertIn("(the plan of request #%d now shows it as deleted)" % rid,
                      out)
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["plan"]["sprint"], v["plan"]["sprint_status"]),
                         ("Offline mode", None))
        self.assertIn("planned as sprint Offline mode (sprint deleted, made "
                      "for this request", self.ok(*self.P, "request", "show",
                                                  str(rid)))

    def test_undo_deletes_the_sprint_made_for_the_plan(self):
        rid = self.goal_planned()
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertEqual(out["sprint_deleted"], "Offline mode")
        self.assertIsNone(db.get_sprint(self.conn(), "demo", "Offline mode"))
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["undo"]["sprint_deleted"], "Offline mode")
        self.assertEqual(v["next"], request_goal.UNDONE_DELETED
                         % "sprint Offline mode")

    def test_undo_keeps_an_existing_sprint(self):
        self.ok(*self.P, "sprint", "add", "Later")
        rid = self.goal_planned(sprint="Later")
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertNotIn("sprint_deleted", out)
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo", "Later"))

    def test_undo_keeps_a_sprint_another_plan_names(self):
        rid = self.goal_planned()
        self.goal_planned(tasks=("queue",))
        # The second plan made no sprint (it existed), but names it.
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertNotIn("sprint_deleted", out)
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo",
                                           "Offline mode"))

    def test_undo_keeps_a_sprint_with_other_tasks(self):
        rid = self.goal_planned()
        self.ok(*self.P, "task", "add", "extra", "Extra", "--sprint",
                "Offline mode")
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertEqual([t["slug"] for t in out["removed"]], ["cache"])
        self.assertNotIn("sprint_deleted", out)


class SprintDeleteAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "Empty")
        db.add_sprint(conn, "alpha", "Busy")
        db.update_task(conn, "alpha", "api", sprint="Busy")
        db.add_sprint(conn, "alpha", "Planned into")
        r = rs.add_request(conn, "alpha", "offline")
        old_plan(conn, "alpha", r["id"], "Planned into")
        conn.close()

    def test_routes(self):
        resp, data = self.request("DELETE", "/api/sprints/alpha/Empty",
                                  headers={server.TOKEN_HEADER: None})
        self.assertEqual(resp.status, 403, data)
        resp, data = self.request("DELETE", "/api/sprints/alpha/Empty")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data),
                         {"sprint": "Empty", "goal": "", "plans": [], "views": [],
                          "snoozes": {"moved": [], "until": None, "woke": []},
                          "roadmap": []})
        resp, data = self.request("DELETE", "/api/sprints/alpha/Empty")
        self.assertEqual(resp.status, 404, data)
        resp, data = self.request("DELETE", "/api/sprints/alpha/Busy")
        self.assertEqual(resp.status, 400, data)
        self.assertIn("it has 1 task", json.loads(data)["error"])
        resp, data = self.request("DELETE", "/api/sprints/alpha/Planned%20into")
        self.assertEqual(resp.status, 409, data)
        resp, data = self.request("DELETE",
                                  "/api/sprints/alpha/Planned%20into?force=1")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data)["plans"], [1])


class BoardSource(unittest.TestCase):
    def test_module(self):
        src = board_files.read("sprint-delete.js")
        self.assertIn('eventKind("sprint_delete"', src)
        self.assertIn('"/api/sprints/" + enc(project)', src)
        self.assertIn("Delete sprint", src)
        self.assertIn("Deleted the empty sprint", board_files.read("ask-view.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SprintDeleteInChrome(unittest.TestCase):
    """The strip's line for an empty planned sprint: ask, cancel, delete;
    a sprint a goal was planned into asks again (Delete anyway)."""

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            db.add_sprint(conn, "demo", "Spare")
            db.add_sprint(conn, "demo", "Offline mode")
            r = rs.add_request(conn, "demo", "offline")
            old_plan(conn, "demo", r["id"], "Offline mode")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def pick(self, name):
        self.b.js("(() => { const s = document.getElementById('sprint');"
                  " s.value = 's:%s'; s.dispatchEvent(new Event('change')); })()"
                  % name)
        self.b.wait("!document.getElementById('sprint-delete').hidden")

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.3)
            self.b.shot(name)

    def test_delete_by_keyboard_and_touch_size(self):
        b = self.b
        b.size(1024, 800)
        b.open("/?project=demo")
        self.pick("Spare")
        self.assertEqual(b.js("document.getElementById('sprint-delete').textContent"),
                         "No tasks in this planned sprint.Delete sprint")
        b.js("document.querySelector('#sprint-delete [data-act=ask]').focus()")
        b.key("Enter")
        b.wait("document.activeElement.dataset.act === 'yes'")
        self.assertEqual(b.js("[...document.querySelectorAll('#sprint-delete button')]"
                              ".map(x => x.textContent)"), ["Cancel", "Delete sprint"])
        self.shot("sprint-delete-ask-1024")
        b.key("Escape")
        b.wait("document.activeElement.dataset.act === 'ask'")
        b.key("Enter")
        b.wait("document.activeElement.dataset.act === 'yes'")
        b.key("Enter")
        b.wait("!(window.__s = [...document.getElementById('sprint').options]"
               ".map(o => o.value)).includes('s:Spare')")
        self.assertNotEqual(b.js("document.getElementById('sprint').value"), "s:Spare")
        # The goal's sprint: refused first, then Delete anyway.
        self.pick("Offline mode")
        b.js("document.querySelector('#sprint-delete [data-act=ask]').click()")
        b.wait("!!document.querySelector('#sprint-delete [data-act=yes]')")
        b.js("document.querySelector('#sprint-delete [data-act=yes]').click()")
        b.wait("document.activeElement.dataset.act === 'force'")
        self.assertIn("A goal request was planned into sprint Offline mode",
                      b.js("document.getElementById('sprint-delete').textContent"))
        b.size(390, 844, touch=True)
        b.wait("!!document.querySelector('#sprint-toggle') && "
               "document.getElementById('sprint-strip').classList.contains('compact')")
        if b.js("document.getElementById('sprint-strip').classList.contains('compact')"):
            b.js("document.querySelector('#sprint-toggle').click()")
        b.wait("document.querySelector('#sprint-delete [data-act=force]').offsetParent !== null")
        b.wait("document.querySelector('#sprint-delete [data-act=force]')"
               ".getBoundingClientRect().height >= 44")
        self.assertTrue(b.js("document.documentElement.scrollWidth <= window.innerWidth"))
        self.shot("sprint-delete-anyway-390")
        b.js("document.querySelector('#sprint-delete [data-act=force]').click()")
        b.wait("![...document.getElementById('sprint').options]"
               ".map(o => o.value).includes('s:Offline mode')")
        b.size(1024, 800)


if __name__ == "__main__":
    unittest.main()
