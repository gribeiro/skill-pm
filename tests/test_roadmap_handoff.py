"""Approved roadmap goals reach the PM (roadmap-handoff;
pmtool/roadmap_handoff.py, docs/roadmap.md section 11).

- ``roadmap_to_plan`` in ``pm status --json`` and ``pm orient --json``
  (and their text): approved items only, in order; proposed, removed and
  planned ones never.
- The guards: ``pm task add --roadmap`` and ``pm roadmap planned`` refuse
  an item that isn't approved; unapproving a planned item is refused in
  plain words; only the PM or the user files a goal's tasks.
- The links: ``pm task show`` names a task's goal; ``pm roadmap show``
  and ``GET /api/roadmap/<project>`` give each item's ``tasks`` and
  ``task_count``.
- ``pm sprint delete`` (CLI and API) of a sprint a goal was planned into
  puts the goal back to approved.
- End to end from the vision to a planned sprint (seeded owner items: the
  owner run is roadmap-owner-run's).
"""

import json
import subprocess

from pmtool import db, request_waiting, roadmap as rm, roadmap_handoff
from tests.test_roadmap import Base
from tests.test_server import ServerTestCase

TO_PLAN_KEYS = {"id", "position", "title", "goal", "rationale",
                "approved_at", "tasks", "pm_ack", "pm_waiting"}  # roadmap-docs-e2e


class Seeded(Base):
    """Four items: #1 approved, #2 proposed, #3 approved, #4 removed."""

    def setUp(self):
        super().setUp()
        rm.add_item(self.conn, "demo", "Offline board", goal="Read offline",
                    rationale="trains")
        rm.add_item(self.conn, "demo", "Phone first", by=rm.OWNER)
        rm.add_item(self.conn, "demo", "Teams", goal="Shared boards",
                    by=rm.OWNER)
        rm.add_item(self.conn, "demo", "Dropped")
        rm.approve(self.conn, "demo", [1, 3])
        rm.remove_item(self.conn, "demo", 4)

    def git_init(self):
        subprocess.run(["git", "init", "-q", "-b", "main", self.plain],
                       check=True)

    def status(self, who="pm"):
        return self.j(who, "status")


class StatusFields(Seeded):
    def test_status_lists_approved_goals_in_order(self):
        d = self.status()
        self.assertEqual([i["id"] for i in d["roadmap_to_plan"]], [1, 3])
        first = d["roadmap_to_plan"][0]
        self.assertEqual(set(first), TO_PLAN_KEYS)
        self.assertEqual((first["title"], first["goal"], first["rationale"],
                          first["position"], first["tasks"]),
                         ("Offline board", "Read offline", "trains", 1, []))
        self.assertTrue(first["approved_at"])
        # The user's order, not the approval order.
        rm.move_item(self.conn, "demo", 3, to=1)
        self.assertEqual([i["id"] for i in self.status()["roadmap_to_plan"]],
                         [3, 1])

    def test_text_and_orient(self):
        # The user reads the titles as written; an agent, quoted
        # (tests/test_status_line_fence.py).
        self.assertIn("Roadmap goals to plan (approved by the user): "
                      "#1 Offline board; #3 Teams (pm roadmap show",
                      self.ok("user", "status"))
        out = self.ok("pm", "status")
        self.assertIn("Roadmap goals to plan (approved by the user): "
                      "#1 “Offline board”; #3 “Teams” (pm roadmap show; plan "
                      "each as a sprint with pm sprint add NAME --goal ..., "
                      "pm task add SLUG TITLE --sprint NAME --roadmap ID, "
                      "then pm roadmap planned ID --sprint NAME)", out)
        self.assertNotIn("Phone first", out)
        self.assertNotIn("Dropped", out)
        self.git_init()
        d = self.j("pm", "orient")
        self.assertEqual([i["id"] for i in d["project"]["roadmap_to_plan"]],
                         [1, 3])
        self.assertIn("Roadmap goals to plan (approved by the user): #1",
                      self.ok("pm", "orient"))
        # The hook for "what waits on the PM" gives the same list.
        self.assertEqual(request_waiting.roadmap_to_plan(self.conn, "demo"),
                         d["project"]["roadmap_to_plan"])

    def test_none_to_plan_no_line(self):
        rm.unapprove(self.conn, "demo", [1, 3])
        d = self.status()
        self.assertEqual(d["roadmap_to_plan"], [])
        self.assertNotIn("Roadmap goals", self.ok("pm", "status"))
        self.git_init()
        self.assertNotIn("Roadmap goals", self.ok("pm", "orient"))

    def test_a_project_not_in_the_db(self):
        d = json.loads(self.ok("pm", "--json", "-p", "nope", "status"))
        self.assertEqual(d["roadmap_to_plan"], [])

    def test_planned_goals_leave_the_list_and_tasks_show(self):
        self.ok("pm", "task", "add", "sw", "Service worker", "--sprint",
                "S20", "--roadmap", "1")
        d = self.status()
        self.assertEqual(d["roadmap_to_plan"][0]["tasks"], ["sw"])
        self.assertIn("#1 “Offline board” (1 task filed)",
                      self.ok("pm", "status"))
        self.ok("pm", "roadmap", "planned", "1", "--sprint", "S20")
        self.assertEqual([i["id"] for i in self.status()["roadmap_to_plan"]],
                         [3])


class Guards(Seeded):
    def test_task_add_refuses_an_item_that_is_not_approved(self):
        for iid, want in (("2", "roadmap item #2 is proposed, not approved: "
                                "tasks are filed only for goals the user "
                                "approved"),
                          ("#4", "roadmap item #4 was removed by the user"),
                          ("9", "no roadmap item #9 in project 'demo'"),
                          ("x", "invalid roadmap item id")):
            with self.subTest(item=iid):
                err = self.refuse("pm", "task", "add", "t-" + iid.strip("#"),
                                  "T", "--sprint", "S20", "--roadmap", iid)
                self.assertIn(want, err)
        self.assertEqual(db.list_tasks(self.conn, "demo"), [])

    def test_task_add_needs_a_sprint_and_its_sprint(self):
        self.assertIn("a roadmap goal's tasks go into its sprint", self.refuse(
            "pm", "task", "add", "t1", "T", "--sprint", "", "--roadmap", "1"))
        self.assertIn("give --request or --roadmap, not both", self.refuse(
            "pm", "task", "add", "t1", "T", "--sprint", "S20", "--roadmap",
            "1", "--request", "1"))
        db.add_sprint(self.conn, "demo", "S21", goal="second")
        self.ok("pm", "task", "add", "t1", "T", "--sprint", "S20",
                "--roadmap", "1")
        self.ok("pm", "roadmap", "planned", "1", "--sprint", "S20")
        # Planned: more tasks for it go into the same sprint only.
        self.ok("pm", "task", "add", "t2", "T2", "--sprint", "S20",
                "--roadmap", "1")
        self.assertIn("roadmap item #1 is planned as sprint S20: file its "
                      "tasks with --sprint S20", self.refuse(
                          "pm", "task", "add", "t3", "T", "--sprint", "S21",
                          "--roadmap", "1"))
        self.assertEqual(rm.get_item(self.conn, "demo", 1)["tasks"],
                         ["t1", "t2"])

    def test_only_the_pm_or_you_file_a_goals_tasks(self):
        for who in ("worker", "assistant", "lead", "owner"):
            with self.subTest(who=who):
                err = self.refuse(who, "task", "add", "t-" + who, "T",
                                  "--sprint", "S20", "--roadmap", "1")
                self.assertTrue("`pm task add --roadmap` is for the PM or "
                                "you" in err or "only proposes" in err, err)
        self.ok("user", "task", "add", "t-user", "T", "--sprint", "S20",
                "--roadmap", "1")
        self.assertEqual(self.run_as("pm", "pm", "claim",
                                     hosts_on=True)[0], 0)
        self.assertIn("is for the PM or you, and this is a Claude Code "
                      "session that isn't the PM", self.refuse(
                          "other", "task", "add", "t-o", "T", "--sprint",
                          "S20", "--roadmap", "1", hosts_on=True))
        self.ok("pm", "task", "add", "t-pm", "T", "--sprint", "S20",
                "--roadmap", "1", hosts_on=True)

    def test_planned_refuses_an_item_that_is_not_approved(self):
        self.assertIn("roadmap item #2 is proposed, not approved: only goals "
                      "the user approved are planned", self.refuse(
                          "pm", "roadmap", "planned", "2", "--sprint", "S20"))
        self.assertIn("was removed", self.refuse(
            "pm", "roadmap", "planned", "4", "--sprint", "S20"))
        self.assertEqual(rm.get_item(self.conn, "demo", 2)["state"],
                         "proposed")

    def test_unapproving_a_planned_goal_is_refused_in_plain_words(self):
        db.add_sprint(self.conn, "demo", "Sprint 20", goal="Offline")
        self.ok("pm", "roadmap", "planned", "1", "--sprint", "Sprint 20")
        err = self.refuse("user", "roadmap", "unapprove", "1")
        self.assertIn("roadmap item #1 is already planned as "
                      "Sprint 20, so it can't be unapproved: the PM has "
                      "filed its sprint and tasks. To take it back, the PM "
                      "drops or moves the sprint's tasks and deletes the "
                      "sprint (pm sprint delete \"Sprint 20\"), which puts "
                      "the goal back to approved; then unapprove it", err)
        # All or none: #3 stays approved too.
        self.refuse("user", "roadmap", "unapprove", "3", "1")
        self.assertEqual(rm.get_item(self.conn, "demo", 3)["state"],
                         "approved")


class Links(Seeded):
    def test_task_show_names_its_goal(self):
        self.ok("pm", "task", "add", "sw", "Service worker", "--sprint",
                "S20", "--roadmap", "#1")
        d = self.j("pm", "task", "show", "sw")
        self.assertEqual(d["roadmap_item"], {"id": 1, "title": "Offline board",
                                             "state": "approved",
                                             "sprint": None})
        self.assertIn("  roadmap goal: #1 Offline board (approved)",
                      self.ok("pm", "task", "show", "sw"))
        self.ok("pm", "roadmap", "planned", "1", "--sprint", "S20")
        self.assertIn("  roadmap goal: #1 Offline board (planned as sprint "
                      "S20)", self.ok("pm", "task", "show", "sw"))
        # A task filed otherwise has none.
        self.ok("pm", "task", "add", "other", "Other", "--sprint", "S20")
        self.assertIsNone(self.j("pm", "task", "show", "other")
                          ["roadmap_item"])
        self.assertNotIn("roadmap goal", self.ok("pm", "task", "show",
                                                 "other"))

    def test_roadmap_show_has_tasks_and_count(self):
        for slug in ("a", "b"):
            self.ok("pm", "task", "add", slug, slug.upper(), "--sprint",
                    "S20", "--roadmap", "3")
        v = self.j("user", "roadmap", "show")
        by = {i["id"]: i for i in v["items"]}
        self.assertEqual((by[3]["tasks"], by[3]["task_count"]),
                         (["a", "b"], 2))
        self.assertEqual((by[1]["tasks"], by[1]["task_count"]), ([], 0))
        # A dropped task no longer counts.
        self.ok("pm", "task", "drop", "a", "--yes")
        self.assertEqual(rm.get_item(self.conn, "demo", 3)["tasks"], ["b"])


class SprintDelete(Seeded):
    def plan(self, name="S30"):
        db.add_sprint(self.conn, "demo", name, goal="Offline board")
        self.ok("pm", "task", "add", "sw", "Service worker", "--sprint",
                name, "--roadmap", "1")
        self.ok("pm", "roadmap", "planned", "1", "--sprint", name)

    def test_deleting_the_sprint_puts_the_goal_back_to_approved(self):
        self.plan()
        approved_at = rm.get_item(self.conn, "demo", 1)["approved_at"]
        self.assertEqual(self.status()["roadmap_to_plan"][0]["id"], 3)
        # Not empty: refused as before, the goal stays planned.
        self.assertIn("it has 1 task", self.refuse("pm", "sprint", "delete",
                                                   "S30"))
        self.ok("pm", "task", "drop", "sw", "--yes")
        out = self.ok("pm", "sprint", "delete", "S30")
        self.assertIn("roadmap goal #1 is back to approved (planned into it; "
                      "the PM plans it again)", out)
        it = rm.get_item(self.conn, "demo", 1)
        self.assertEqual((it["state"], it["sprint"], it["sprint_status"],
                          it["planned_at"], it["approved_at"]),
                         ("approved", None, None, None, approved_at))
        self.assertEqual([i["id"] for i in self.status()["roadmap_to_plan"]],
                         [1, 3])
        ev = [d for k, d in self.events() if d.get("action") == "unplan"]
        self.assertEqual(ev, [{"action": "unplan", "item": 1,
                               "title": "Offline board", "state": "approved",
                               "by": "pm", "from": "planned",
                               "sprint": "S30"}])
        kind, data = self.conn.execute(
            "SELECT kind, data FROM events WHERE kind = 'sprint_delete'"
            ).fetchone()
        self.assertEqual(json.loads(data)["roadmap"], [1])
        # Planned again into a new sprint, as any approved goal.
        db.add_sprint(self.conn, "demo", "S31", goal="Offline board")
        self.ok("pm", "task", "add", "sw2", "Service worker", "--sprint",
                "S31", "--roadmap", "1")
        self.ok("pm", "roadmap", "planned", "1", "--sprint", "S31")
        # ... and once back to approved it may be unapproved.
        self.ok("pm", "task", "drop", "sw2", "--yes")
        self.ok("pm", "sprint", "delete", "S31")
        self.ok("user", "roadmap", "unapprove", "1")
        self.assertEqual(rm.get_item(self.conn, "demo", 1)["state"],
                         "proposed")

    def test_another_sprint_leaves_goals_alone(self):
        self.plan()
        db.add_sprint(self.conn, "demo", "Empty", goal="x")
        d = self.j("pm", "sprint", "delete", "Empty")
        self.assertEqual(d["roadmap"], [])
        self.assertEqual(rm.get_item(self.conn, "demo", 1)["state"],
                         "planned")
        self.assertNotIn("roadmap goal", self.ok("pm", "sprint", "list"))

    def test_moving_tasks_out_then_deleting(self):
        self.plan()
        db.add_sprint(self.conn, "demo", "S40", goal="later")
        self.ok("pm", "task", "update", "sw", "--sprint", "S40")
        d = self.j("pm", "sprint", "delete", "S30")
        self.assertEqual(d["roadmap"], [1])
        it = rm.get_item(self.conn, "demo", 1)
        # The task keeps its link (it was filed for the goal).
        self.assertEqual((it["state"], it["tasks"]), ("approved", ["sw"]))
        self.assertEqual(self.status()["roadmap_to_plan"][0]["tasks"],
                         ["sw"])


class Api(ServerTestCase):
    def _conn(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        return conn

    def test_api_items_have_tasks_and_board_delete_unplans(self):
        conn = self._conn()
        db.add_sprint(conn, "alpha", "S20", goal="x")
        rm.add_item(conn, "alpha", "Offline board")
        rm.approve(conn, "alpha", [1])
        db.add_task(conn, "alpha", "sw", "Service worker", sprint="S20",
                    source=roadmap_handoff.task_source(
                        conn, "alpha", 1, "S20", environ={}))
        rm.mark_planned(conn, "alpha", 1, "S20")
        item = self.get("/api/roadmap/alpha")["items"][0]
        self.assertEqual((item["sprint"], item["sprint_status"],
                          item["tasks"], item["task_count"]),
                         ("S20", "planned", ["sw"], 1))
        db.delete_task(conn, "alpha", "sw")
        resp, data = self.request("DELETE", "/api/sprints/alpha/S20")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data)["roadmap"], [1])
        item = self.get("/api/roadmap/alpha")["items"][0]
        self.assertEqual((item["state"], item["sprint"], item["task_count"]),
                         ("approved", None, 0))
        ev = [json.loads(r[0]) for r in conn.execute(
            "SELECT data FROM events WHERE kind = 'roadmap_item'")]
        self.assertEqual(ev[-1]["action"], "unplan")
        self.assertEqual(ev[-1]["by"], "you")


class EndToEnd(Base):
    def test_from_the_vision_to_a_planned_sprint(self):
        # The user writes the vision; the product owner proposes.
        self.ok("user", "roadmap", "vision", "Offline, then phones, then "
                "teams")
        self.ok("owner", "roadmap", "say", "Three sprints, offline first")
        for title in ("Offline board", "Phone layout", "Teams"):
            self.ok("owner", "roadmap", "item", "add", title, "--goal",
                    "goal of " + title, "--rationale", "why " + title)
        # Nothing approved: nothing for the PM to plan, and it can't.
        self.assertEqual(self.j("pm", "status")["roadmap_to_plan"], [])
        self.refuse("pm", "task", "add", "x", "X", "--sprint", "S20",
                    "--roadmap", "1")
        self.refuse("pm", "roadmap", "planned", "1", "--sprint", "S20")
        # The owner can't create sprints or tasks either.
        self.refuse("owner", "sprint", "add", "Sprint 21", "--goal", "x")
        self.refuse("owner", "task", "add", "x", "X", "--roadmap", "1")
        # The user approves #1 and #3 and removes #2.
        self.ok("user", "roadmap", "approve", "1", "3")
        self.ok("user", "roadmap", "item", "remove", "2")
        todo = self.j("pm", "status")["roadmap_to_plan"]
        self.assertEqual([(i["id"], i["title"]) for i in todo],
                         [(1, "Offline board"), (3, "Teams")])
        # The PM plans each as a sprint, as SKILL.md says.
        for item, name in ((todo[0], "Sprint 21"), (todo[1], "Sprint 22")):
            self.ok("pm", "sprint", "add", name, "--goal", item["title"])
            for n in (1, 2):
                self.ok("pm", "task", "add", "r%d-t%d" % (item["id"], n),
                        "Part %d of %s" % (n, item["title"]), "--sprint",
                        name, "--roadmap", str(item["id"]))
            out = self.ok("pm", "roadmap", "planned", str(item["id"]),
                          "--sprint", name)
            self.assertIn("roadmap item #%d planned as %s" % (item["id"], name),
                          out)
        self.assertEqual(self.j("pm", "status")["roadmap_to_plan"], [])
        v = self.j("user", "roadmap", "show")
        got = [(i["id"], i["state"], i["sprint"], i["task_count"])
               for i in v["items"]]
        self.assertEqual(got, [(1, "planned", "Sprint 21", 2),
                               (3, "planned", "Sprint 22", 2),
                               (2, "removed", None, 0)])
        # Every task links back; the removed goal got nothing.
        for t in db.list_tasks(self.conn, "demo"):
            link = self.j("pm", "task", "show", t["slug"])["roadmap_item"]
            self.assertIn(link["id"], (1, 3))
            self.assertEqual(link["sprint"], t["sprint"])
        self.refuse("pm", "task", "add", "y", "Y", "--sprint", "Sprint 21",
                    "--roadmap", "2")
        self.assertEqual(sorted(s["name"] for s in db.list_sprints(
            self.conn, "demo")), ["S20", "Sprint 21", "Sprint 22"])
