"""Goal requests, the planner mode of Ask the PM (``pmtool/request_goal.py``):
the assistant hands a big goal to the PM instead of filing tasks, the PM
plans it as a planned sprint (the /pm skill's steps) and ties it to the
request with ``pm request close N --status planned --sprint NAME``.

No real claude session is started: the fake ``claude`` of
tests/fake_assistant.py runs the ``[goal]``, ``[goalbare]`` and
``[goalboth]`` scenarios; other cases record the assistant's result with
the assistant-only ``pm request result`` as the real one does.
"""
import json
import os
import time
import unittest

from pmtool import (assistant, db, inbox_feed, request_goal,
                    request_waiting, requests_store as rs)
from tests import board_files
from tests import test_board_leftovers_4 as leftovers_4
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_inbox import FeedTestCase, P
from tests.test_request_assistant import CLICase, FakeClaude
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOAL = {"title": "Offline mode", "outcome": "Works with no network.",
        "outline": ["Cache data", "Queue edits"],
        "constraints": ["No new dependencies"]}


class GoalCLI(CLICase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "Sprint 1", "--goal", "Now")
        self.ok(*self.P, "sprint", "start", "Sprint 1")

    def show(self, rid):
        return self.pj("request", "show", str(rid))

    def result(self, rid, data, ok=True):
        argv = (*self.P, "request", "result", str(rid), "--data",
                json.dumps(data))
        return self.j(*argv) if ok else self.fail_(*argv)

    def fail_(self, *argv):
        code, out, err = self.run_pm(*argv)
        self.assertNotEqual(code, 0, out)
        return err

    def plan(self, rid, sprint="Offline mode", tasks=("cache", "queue")):
        """The PM's steps from SKILL.md's *Plan a goal request*."""
        self.ok(*self.P, "request", "ack", str(rid), "Planning this.")
        self.ok(*self.P, "sprint", "add", sprint, "--goal", "Offline mode")
        prev = None
        for slug in tasks:
            argv = [*self.P, "task", "add", slug, "Do " + slug, "--sprint",
                    sprint, "--request", str(rid), "--label", "from-user",
                    "--detail", "Build it. Done when the test passes."]
            if prev:
                argv += ["--dep", prev]
            self.ok(*argv)
            prev = slug
        self.ok(*self.P, "request", "reply", str(rid), "Planned it.")
        return self.pj("request", "close", str(rid), "--status", "planned",
                       "--sprint", sprint)

    # ------------------------------------------------------------ main case

    def test_end_to_end_with_the_fake_assistant(self):
        rid = self.add("Make the board work offline [goal]")
        v = self.settle("demo", rid)
        self.assertEqual((v["phase"], v["request"]["status"], v["label"]),
                         ("done", "new", "Handed to the PM to plan"))
        self.assertEqual(v["tasks"], [])
        self.assertEqual(v["goal"]["title"], "Offline mode for the board")
        self.assertEqual(len(v["goal"]["outline"]), 3)
        self.assertEqual([t["slug"] for t in self.pj("task", "list")["tasks"]
                          if "from-user" in t["labels"]], [])
        self.assertIn("then plans it: a new sprint", v["next"])

        st = self.pj("status")
        w = st["requests_waiting_on_pm"]
        self.assertEqual(w["ids"], [rid])
        self.assertEqual(w["requests"][0]["reason"],
                         "goal to plan as a sprint, not acknowledged")
        self.assertEqual(w["requests"][0]["goal"]["title"],
                         "Offline mode for the board")
        self.assertEqual([g["id"] for g in st["goals_to_plan"]], [rid])
        self.assertFalse(st["goals_to_plan"][0]["acknowledged"])
        text = self.ok(*self.P, "status")
        # Quoted when an agent runs the tests (pmtool/ref_fence.py).
        self.assertRegex(text, "Goals to plan as a sprint: #%d “?Offline mode "
                         "for the board" % rid)
        row = self.pj("request", "list")["requests"][0]
        self.assertEqual(row["goal"]["title"], "Offline mode for the board")
        self.assertIn("goal to plan as a sprint: Offline mode for the board",
                      self.ok(*self.P, "request", "list"))
        self.assertIn("goal to plan as a sprint: Offline mode",
                      self.ok(*self.P, "request", "show", str(rid)))

        # Acknowledged: no longer waiting, still a goal to plan.
        self.ok(*self.P, "request", "ack", str(rid))
        st = self.pj("status")
        self.assertEqual(st["requests_waiting"]["ids"], [])
        self.assertTrue(st["goals_to_plan"][0]["acknowledged"])
        self.assertIn("(acknowledged)", self.ok(*self.P, "status"))

        out = self.plan(rid)
        self.assertEqual(out["plan"]["sprint"], "Offline mode")
        sprints = {s["name"]: s for s in self.pj("sprint", "list")["sprints"]}
        self.assertEqual(sprints["Offline mode"]["status"], "planned")
        self.assertEqual(sprints["Offline mode"]["goal"], "Offline mode")
        self.assertEqual(sum(sprints["Offline mode"]["counts"].values()), 2)
        self.assertEqual(sprints["Sprint 1"]["status"], "active")
        v = self.show(rid)
        self.assertEqual(v["plan"]["sprint"], "Offline mode")
        self.assertEqual(v["plan"]["task_slugs"], ["cache", "queue"])
        self.assertTrue(v["plan"]["new_sprint"])
        self.assertEqual(v["plan"]["sprint_status"], "planned")
        self.assertEqual(v["request"]["task_slugs"], ["cache", "queue"])
        self.assertEqual((v["phase"], v["request"]["status"], v["label"]),
                         ("closed", "planned", "Planned as sprint Offline mode"))
        self.assertIsNone(v["pm_waiting"])
        # The plan record is not a reply; the PM's own words are.
        self.assertEqual([m["body"] for m in v["pm_replies"]],
                         ["The PM has seen this and is on it.",
                          "Planning this.", "Planned it."])
        self.assertEqual(self.pj("status")["goals_to_plan"], [])
        self.assertIn("planned as sprint Offline mode (planned sprint, made "
                      "for this request): cache, queue",
                      self.ok(*self.P, "request", "show", str(rid)))
        self.assertIn("planned as sprint Offline mode",
                      self.ok(*self.P, "request", "list"))

    def test_an_ordinary_request_still_files_one_task(self):
        rid = self.add("rename the Done lane to Shipped")
        v = self.settle("demo", rid)
        self.assertEqual((v["request"]["status"], len(v["tasks"]), v["goal"],
                          v["plan"]), ("planned", 1, None, None))
        self.assertEqual(v["tasks"][0]["sprint"], "Sprint 1")
        self.assertEqual(v["label"], "Filed 1 task")
        self.assertEqual(self.pj("status")["goals_to_plan"], [])

    # ------------------------------------------------------------ validation

    def test_the_result_is_validated(self):
        rid = self.add("x", "--no-assistant")
        err = self.result(rid, {"understood": "u", "goal": {"outcome": "o"}},
                          ok=False)
        self.assertIn("goal title is missing", err)
        err = self.result(rid, {"goal": {"title": "t", "plan": []}}, ok=False)
        self.assertIn("unknown field(s) plan", err)
        err = self.result(rid, {"goal": "Offline"}, ok=False)
        self.assertIn("goal must be an object", err)
        err = self.result(rid, {"goal": dict(GOAL, title="x" * 121)},
                          ok=False)
        self.assertIn("longer than 120", err)
        self.ok(*self.P, "task", "add", "both", "Both", "--label",
                "from-user")
        err = self.result(rid, {"understood": "u", "tasks": ["both"],
                                "goal": GOAL}, ok=False)
        self.assertIn("a goal result files no tasks", err)
        # Only a goal: accepted, understood filled from it.
        out = self.result(rid, {"goal": {"title": "Offline mode"}})
        self.assertEqual((out["status"], out["tasks"]), ("new", []))
        v = self.show(rid)
        self.assertEqual(v["result"]["understood"], "You want: Offline mode.")
        self.assertEqual(v["goal"], {"title": "Offline mode", "outcome": "",
                                     "outline": [], "constraints": []})
        self.assertIn("goal", self.ok(*self.P, "status"))

    def test_both_tasks_and_goal_from_the_fake_is_refused(self):
        rid = self.add("Offline mode please [goalboth]")
        v = self.settle("demo", rid)
        self.assertEqual((v["request"]["status"], v["tasks"]), ("new", []))
        self.assertEqual(v["goal"]["title"], "Offline mode for the board")
        self.assertIsNone(db.get_task(self.conn(), "demo",
                                      "offline-cache-r%d" % rid))

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def test_goal_text_is_masked(self):
        rid = self.add("x", "--no-assistant")
        key = "sk-ant-api03-" + "A1b2C3d4" * 10
        self.result(rid, {"goal": dict(GOAL, outcome="use " + key)})
        v = self.show(rid)
        self.assertNotIn(key, json.dumps(v))
        self.assertIn("[masked]", v["goal"]["outcome"])

    # ------------------------------------------------------------ edge cases

    def test_empty_outline(self):
        rid = self.add("Offline mode [goalbare]")
        v = self.settle("demo", rid)
        self.assertEqual(v["goal"]["outline"], [])
        self.assertEqual(self.pj("status")["goals_to_plan"][0]["outline"], [])
        out = self.plan(rid, tasks=("cache",))
        self.assertEqual(out["plan"]["task_slugs"], ["cache"])

    def test_declined(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.ok(*self.P, "request", "reply", str(rid), "Out of scope.")
        self.ok(*self.P, "request", "close", str(rid), "--status",
                "declined")
        v = self.show(rid)
        self.assertEqual((v["label"], v["plan"], v["can_undo"]),
                         ("Declined", None, False))
        self.assertEqual(self.pj("status")["goals_to_plan"], [])

    def test_planned_into_an_existing_planned_sprint(self):
        self.ok(*self.P, "sprint", "add", "Later", "--goal", "Misc")
        self.ok(*self.P, "task", "add", "older", "Older", "--sprint", "Later")
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.ok(*self.P, "task", "add", "cache", "Cache", "--sprint", "Later",
                "--label", "from-user", "--request", str(rid))
        self.ok(*self.P, "task", "add", "elsewhere", "Not in it")
        v = self.pj("request", "close", str(rid), "--status", "planned",
                    "--sprint", "Later")
        # Only the sprint's tasks tied to the request.
        self.assertEqual(v["plan"]["task_slugs"], ["cache"])
        self.assertFalse(v["plan"]["new_sprint"])
        self.assertIn("existing", self.ok(*self.P, "request", "show",
                                          str(rid)))
        self.assertIsNone(v["pm_waiting"])  # the plan answers it
        # --task names them instead; one in another sprint is refused.
        code, out, err = self.run_pm(*self.P, "request", "close", str(rid),
                                     "--status", "planned", "--sprint",
                                     "Later", "--task", "elsewhere")
        self.assertNotEqual(code, 0)
        self.assertIn("is in Sprint 1, not Later", err)

    def test_sprint_names(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        # A name that exists: pm sprint add says so; the PM picks another.
        code, _, err = self.run_pm(*self.P, "sprint", "add", "Sprint 1")
        self.assertNotEqual(code, 0)
        self.assertIn("already exists", err)
        for name, words in (("Nope", "no sprint 'Nope'"),
                            ("all", "reserved"),
                            ("sk-ant-api03-" + "A1b2C3d4" * 10, "secret")):
            with self.subTest(name=name):
                code, _, err = self.run_pm(*self.P, "request", "close",
                                           str(rid), "--status", "planned",
                                           "--sprint", name)
                self.assertNotEqual(code, 0)
                self.assertIn(words, err.lower() if words == "secret"
                              else err)
        code, _, err = self.run_pm(*self.P, "request", "close", str(rid),
                                   "--status", "answered", "--sprint",
                                   "Sprint 1")
        self.assertIn("--sprint goes with --status planned", err)
        self.ok(*self.P, "sprint", "close", "Sprint 1", "--carry-to", "")
        code, _, err = self.run_pm(*self.P, "request", "close", str(rid),
                                   "--status", "planned", "--sprint",
                                   "Sprint 1")
        self.assertIn("is closed", err)
        self.assertEqual(self.show(rid)["plan"], None)

    def test_undo_before_the_plan_withdraws_it(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        v = self.show(rid)
        self.assertTrue(v["can_undo"])
        c = self.conn()
        out = assistant.undo(c, "demo", rid)
        self.assertEqual(out["withdrawn"], "Offline mode")
        v = self.show(rid)
        self.assertEqual((v["request"]["status"], v["label"], v["pm_waiting"],
                          v["can_undo"]), ("declined", "Withdrawn", None,
                                           False))
        self.assertEqual(self.pj("status")["goals_to_plan"], [])

    def test_undo_before_the_plan_after_an_ack_tells_the_pm(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.ok(*self.P, "request", "ack", str(rid))
        assistant.undo(self.conn(), "demo", rid)
        v = self.show(rid)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("new", "Withdrawn"))
        self.assertEqual(v["pm_waiting"]["reason"],
                         "the user withdrew the goal, not acknowledged")
        self.assertEqual(v["next"], request_goal.WITHDRAWN_NEXT)
        self.assertEqual(self.pj("status")["goals_to_plan"], [])

    def test_undo_after_the_plan(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.plan(rid)
        v = self.show(rid)
        self.assertTrue(v["can_undo"])
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertEqual([t["slug"] for t in out["removed"]],
                         ["cache", "queue"])
        v = self.show(rid)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("new", "You undid the plan"))
        self.assertEqual([t["exists"] for t in v["plan"]["tasks"]],
                         [False, False])
        self.assertEqual(v["pm_waiting"]["reason"],
                         "the user undid filed tasks, not acknowledged")
        # The sprint was made for the plan and is now empty: deleted
        # (leftovers-s14; tests/test_sprint_delete.py has the rest).
        self.assertEqual(out["sprint_deleted"], "Offline mode")
        self.assertIsNone(db.get_sprint(self.conn(), "demo", "Offline mode"))
        self.assertIsNone(v["plan"]["sprint_status"])
        self.ok(*self.P, "request", "close", str(rid), "--status",
                "declined")
        self.assertEqual(self.show(rid)["label"], "Declined")

    def test_a_started_task_is_kept_by_undo(self):
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.plan(rid)
        self.ok(*self.P, "task", "move", "cache", "in_progress")
        out = assistant.undo(self.conn(), "demo", rid)
        self.assertEqual([t["slug"] for t in out["kept"]], ["cache"])
        v = self.show(rid)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("planned", "Planned as sprint Offline mode"))
        self.assertIsNotNone(v["pm_waiting"])

    def test_old_requests_and_a_project_rename_keep_it(self):
        old = self.add("old style", "--no-assistant")
        self.ok(*self.P, "task", "add", "legacy", "Legacy", "--label",
                "from-user")
        # A result written before goals existed: no goal key at all.
        rs.add_message(self.conn(), "demo", old, json.dumps(
            {"kind": "result", "understood": "u", "tasks": ["legacy"],
             "instructions": [], "answer": "", "assumptions": []}),
            author="assistant")
        v = self.show(old)
        self.assertEqual((v["goal"], v["plan"]), (None, None))
        rid = self.add("x", "--no-assistant")
        self.result(rid, {"goal": GOAL})
        self.plan(rid)
        c = self.conn()
        db.rename_project(c, "demo", "demo2")
        v = assistant.view(c, "demo2", rid)
        self.assertEqual(v["goal"]["title"], "Offline mode")
        self.assertEqual(v["plan"]["task_slugs"], ["cache", "queue"])
        self.assertEqual(v["plan"]["sprint_status"], "planned")
        self.assertTrue(all(t["exists"] for t in v["plan"]["tasks"]))
        self.assertEqual(v["label"], "Planned as sprint Offline mode")


class GoalWording(FeedTestCase):
    """The Inbox items of a goal request: handed over, then planned."""

    def test_inbox_items(self):
        db.add_sprint(self.conn, P, "Offline mode")
        r = rs.add_request(self.conn, P, "Make it work offline")
        rid, key = r["id"], "request:%d" % r["id"]
        assistant.record_result(self.conn, P, rid, {"goal": GOAL})
        i = self.items()[key]
        self.assertEqual(i["title"], "Handed to the PM to plan: Make it "
                                     "work offline")
        self.assertTrue(i["summary"].startswith(
            "Request %d handed to the PM to plan as a sprint. The PM hasn't "
            "picked this up yet" % rid), i["summary"])
        for s in ("cache", "queue"):
            db.add_task(self.conn, P, s, s, sprint="Offline mode",
                        labels=["from-user"], source="request:%d" % rid)
        plan = request_goal.record_plan(self.conn, P, rid, "Offline mode")
        rs.update_request(self.conn, P, rid, status="planned", via="close",
                          task_slugs=plan["tasks"],
                          extra={"sprint": plan["sprint"],
                                 "tasks": plan["tasks"]})
        i = self.items()[key]
        self.assertEqual(i["title"], "Planned as a sprint: Make it work "
                                     "offline")
        self.assertEqual(i["summary"], "Request %d planned as sprint Offline "
                                       "mode: 2 tasks. Tasks: cache, queue"
                         % rid)
        self.assertNotIn("pm_heard", i)  # no reply of the PM's own
        self.assertEqual(request_waiting.waiting_ids(self.conn, P), {})

    def test_extra_cannot_overwrite_the_event(self):
        r = rs.add_request(self.conn, P, "x")
        with self.assertRaises(ValueError):
            rs.update_request(self.conn, P, r["id"], status="new",
                              extra={"request": 9})


class GoalAPI(FakeClaude, ServerTestCase):
    def setUp(self):
        super().setUp()
        self.setup_fake(self._tmp.name)

    def test_rows_and_undo(self):
        resp, data = self.request("POST", "/api/requests", body={
            "project": "alpha", "body": "offline mode [goal]"})
        self.assertEqual(resp.status, 201, data)
        rid = json.loads(data)["request"]["id"]
        self.settle("alpha", rid)
        row = self.get("/api/requests?project=alpha")["requests"][0]
        self.assertEqual((row["label"], row["goal"]["title"], row["plan"]),
                         ("Handed to the PM to plan",
                          "Offline mode for the board", None))
        resp, data = self.request("POST", "/api/requests/alpha/%d/undo" % rid,
                                  body={})
        self.assertEqual(resp.status, 200, data)
        out = json.loads(data)
        self.assertEqual(out["undo"]["withdrawn"], "Offline mode for the board")
        self.assertEqual(out["view"]["label"], "Withdrawn")


@unittest.skipUnless(leftovers_4.NODE, "node is not installed")
class FeedRows(unittest.TestCase):
    """One Activity feed row for the hand-over and one for the plan; the
    result message and the plan message next to them get none."""

    def test_rows(self):
        ev = leftovers_4.ev
        rows = leftovers_4.run_feed([
            ev(1, "request_message", {"request": 4, "author": "assistant", "message": 1,
                                      "preview": '{"kind": "result", "understood": "u"}'}),
            ev(2, "request_update", {"request": 4, "via": "result", "status": "new",
                                     "goal": "Offline mode",
                                     "changes": {"status": {"new": "new", "old": "working"}}}),
            ev(3, "request_message", {"request": 4, "author": "pm", "message": 3, "via": "close",
                                      "preview": '{"kind": "plan", "sprint": "Offline mode"}'}),
            ev(4, "request_update", {"request": 4, "via": "close", "status": "planned",
                                     "sprint": "Offline mode", "tasks": ["a", "b"],
                                     "changes": {"status": {"new": "planned", "old": "new"}}})])
        self.assertEqual([(r[0], r[2]) for r in rows if r[1]], [
            (2, "Request 4 handed to the PM to plan as a sprint"),
            (4, "Request 4 planned as sprint Offline mode: 2 tasks")])


class BoardAndSkill(unittest.TestCase):
    def test_board_pieces(self):
        js = board_files.read("request-goal.js")
        for text in ('"Handed to the PM to plan"', '"Planned as "',
                     '"Open " + sprintLabel(name, true)', "SPRINT_PREFIX",
                     'dispatchEvent(new Event("change"'):
            self.assertIn(text, js)
        self.assertIn("goalSections(v, v.request.project, taskItem, onOpen)",
                      board_files.read("ask-view.js"))
        self.assertIn("ui.goalPlanLine", board_files.read("requests.js"))
        self.assertIn("“" + '" + u.withdrawn', board_files.read("ask-view.js"))
        feats = board_files.features()
        self.assertEqual(feats["request-goal"][:2], ("request-goal.js", 630))
        self.assertIn(".goal-row {", board_files.css())

    def test_prompt(self):
        with open(os.path.join(ROOT, "pmtool", "templates",
                               "assistant_prompt.md")) as f:
            prompt = f.read()
        self.assertIn("**A big goal**", prompt)
        self.assertIn("File NO tasks for it", prompt)
        self.assertIn("A result with\n  both `tasks` and a `goal` is refused",
                      prompt)
        self.assertIn('"goal": {"title":', prompt)
        self.assertIn("never call the board's HTTP API", prompt)
        self.assertIn("{{MAX_ROUNDS}} rounds", prompt)
        rendered = assistant.render_prompt("demo", 3)
        self.assertNotIn("{{", rendered)
        # The example in the prompt is a valid goal.
        line = [x for x in rendered.splitlines() if '"goal": {' in x][0]
        data = json.loads(line.split("--data '", 1)[1].rsplit("'", 1)[0])
        self.assertEqual(request_goal.clean_goal(data["goal"])["title"],
                         "Offline mode for the board")

    def test_skill_steps(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = f.read()
        part = skill[skill.index("### Plan a goal request"):
                     skill.index("## 1. What to do")]
        for text in ("pm request show <id> --json", "pm request ack <id>",
                     'pm sprint add "<name>" --goal "<goal.title>"',
                     '--sprint "<name>" --request <id> --label from-user',
                     "never other tasks in the sprint",
                     "--dep <earlier-slug>",
                     "Don't start it ahead of the active sprint",
                     'pm request close <id> --status planned --sprint '
                     '"<name>"', "already exists", "--status declined",
                     "goals_to_plan"):
            self.assertIn(text, part)
        rules = skill[skill.index("## Autonomy rules"):
                      skill.index("## 0. Orient first")]
        self.assertIn("goals_to_plan", rules)
        self.assertIn("*Plan a goal request*", rules)



@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class GoalInChrome(unittest.TestCase):
    """The request card in the Requests panel and the Ask box: the goal
    handed over, then the sprint and its tasks with "Open sprint", which
    selects the sprint in the Sprint picker. Screenshots go to
    $PM_SHOTS_DIR when set."""

    @classmethod
    def setUpClass(cls):
        ids = {}

        def prepare(conn):
            r = rs.add_request(conn, "demo", "Make the whole board work "
                                             "offline, with sync")
            assistant.record_result(conn, "demo", r["id"], {
                "understood": "You want the board to work offline.",
                "goal": dict(GOAL, title="Offline mode for the board")})
            rs.add_message(conn, "demo", r["id"], "Planning it.", author="pm")
            db.add_sprint(conn, "demo", "Offline mode",
                          goal="Offline mode for the board")
            for slug, title in (("offline-cache", "Cache the board's data"),
                                ("offline-queue", "Queue edits made offline")):
                db.add_task(conn, "demo", slug, title, sprint="Offline mode",
                            labels=["from-user"],
                            source="request:%d" % r["id"],
                            detail="Build it. Done when the test passes.")
            plan = request_goal.record_plan(conn, "demo", r["id"],
                                            "Offline mode")
            rs.update_request(conn, "demo", r["id"], status="planned",
                              via="close", task_slugs=plan["tasks"],
                              extra={"sprint": plan["sprint"],
                                     "tasks": plan["tasks"]})
            g = rs.add_request(conn, "demo", "Let me share boards with a team")
            assistant.record_result(conn, "demo", g["id"], {"goal": {
                "title": "Share boards with a team", "outline": []}})
            ids.update(planned=r["id"], goal=g["id"])
        cls.b = Browser(cls, n_tasks=20, prepare=prepare)
        cls.ids = ids

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.6)  # past the open animation
            self.b.shot(name)

    def theme(self, name):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": name}])

    def no_overflow(self):
        self.assertTrue(self.b.js(
            "document.documentElement.scrollWidth <= window.innerWidth"))

    def reset_sprint(self):
        self.b.js("(() => { const s = document.getElementById('sprint');"
                  " s.value = ''; s.dispatchEvent(new Event('change')); })()")

    def test_panel_row_opens_the_sprint(self):
        b = self.b
        b.size(1440, 900)
        self.theme("light")
        b.open("/?project=demo")
        self.reset_sprint()
        b.click(*b.center("#requests-toggle"))
        b.wait("document.querySelectorAll('#requests-panel .goal-row').length === 2")
        text = b.js("[...document.querySelectorAll('#requests-panel .goal-row')]"
                    ".map(n => n.textContent)")
        self.assertIn("Goal: Share boards with a team", text)
        self.assertIn("Sprint Offline mode: 2 tasks: Cache the board's data, "
                      "Queue edits made offline" + "Open sprint Offline mode", text)
        labels = b.js("[...document.querySelectorAll('#requests-panel .req-state')]"
                      ".map(n => n.textContent)")
        self.assertIn("Planned as sprint Offline mode", labels)
        self.assertIn("Handed to the PM to plan", labels)
        self.shot("goal-panel-1440-light")
        b.click(*b.center("#requests-panel .goal-open"))
        b.wait("document.getElementById('sprint').value === 's:Offline mode'")
        self.assertTrue(b.js("document.getElementById('requests-panel').hidden"))
        b.wait("document.querySelectorAll('#board .card').length === 2")
        self.shot("goal-sprint-selected-1440-light")

    def test_ask_box_shows_the_plan(self):
        b = self.b
        b.size(1024, 800)
        self.theme("dark")
        b.open("/?project=demo")
        self.reset_sprint()
        b.js("import('/core.js').then(c => c.ui.openAsk({project: 'demo', id: %d}))"
             % self.ids["planned"])
        b.wait("document.querySelectorAll('#ask .goal-sec').length === 2")
        heads = b.js("[...document.querySelectorAll('#ask .goal-sec h3')]"
                     ".map(n => n.textContent)")
        self.assertEqual(heads, ["The goal", "Planned as sprint Offline mode"])
        self.assertEqual(b.js("document.querySelectorAll('#ask .goal-sec .ask-task').length"), 2)
        self.assertIn("A new sprint, planned, with 2 tasks.",
                      b.js("document.querySelector('#ask .goal-plan-line').textContent"))
        self.no_overflow()
        self.shot("goal-ask-planned-1024-dark")
        b.click(*b.center("#ask .goal-open"))
        b.wait("!document.getElementById('ask').open && "
               "document.getElementById('sprint').value === 's:Offline mode'")
        self.reset_sprint()
        b.js("import('/core.js').then(c => c.ui.openAsk({project: 'demo', id: %d}))"
             % self.ids["goal"])
        b.wait("document.querySelector('#ask .goal-sec h3') && document.querySelector("
               "'#ask .goal-sec h3').textContent === 'Handed to the PM to plan'")
        self.assertIn("the PM breaks it down", b.js("document.querySelector('#ask .goal-sec').textContent"))
        self.assertTrue(b.js("!!document.getElementById('ask-undo')"))
        self.shot("goal-ask-handed-1024-dark")
        b.js("document.getElementById('ask').close()")

    def test_every_size_and_theme(self):
        b = self.b
        for w, h in ((390, 844), (1024, 800), (1440, 900)):
            for theme in ("light", "dark"):
                with self.subTest(width=w, theme=theme):
                    b.size(w, h, touch=w == 390)
                    self.theme(theme)
                    b.open("/?project=demo")
                    if w == 390:
                        # The phone has no Requests button: the Ask box lists them.
                        b.js("import('/core.js').then(c => c.ui.openAsk({}))")
                        b.wait("document.querySelectorAll('#ask .goal-row').length === 2")
                        r = b.js("(() => { const n = document.querySelector('#ask .goal-open');"
                                 " const r = n.getBoundingClientRect(); return [r.height, r.right]; })()")
                        self.assertGreaterEqual(r[0], 44)
                        self.assertLessEqual(r[1], w)
                        self.shot("goal-recent-%d-%s" % (w, theme))
                        row = "#ask .req-row[data-key='demo/%d']" % self.ids["planned"]
                    else:
                        b.click(*b.center("#requests-toggle"))
                        b.wait("document.querySelectorAll('#requests-panel .goal-row').length === 2")
                        self.shot("goal-panel-%d-%s" % (w, theme))
                        row = "#requests-panel .req-row[data-key='demo/%d']" % self.ids["planned"]
                    b.js("document.querySelector(%s).scrollIntoView()" % json.dumps(row))
                    b.click(*b.center(row))
                    b.wait("document.querySelectorAll('#ask .goal-sec').length === 2")
                    self.no_overflow()
                    self.shot("goal-ask-%d-%s" % (w, theme))
                    b.js("document.getElementById('ask').close()")
