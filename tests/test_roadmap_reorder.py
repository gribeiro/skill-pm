"""Moving a planned roadmap goal: its sprint moves with it
(roadmap-reorder-store; pmtool/roadmap_order.py, docs/roadmap.md section
15).

- This project's own shape: nine goals planned as Sprints 19 to 27, 19
  closed, 20 active. Goal 7 to the top of what has not started: the sprint
  list, ``pm status``, sprint close's carry-over and QA's task all follow;
  undo puts it back.
- Moving a planned goal up, down, to the top, before and after another,
  between unplanned and planned goals; goals of one sprint move together.
- Refusals: the active sprint's goal, a closed one, a goal whose sprint
  started, a move ahead of a started goal, every agent caller.
- The preview (``--dry-run``, the route): the new order, the sprint pairs
  that changed, each warning, "no dependency recorded between them".
- Undo: exact, and refused (nothing written) when the order changed since.
- Planned sprints with no goal keep their slot; a sprint started out of
  order; ``pm roadmap planned`` places the sprint by the goal's place.
- The invariant (:func:`roadmap_order.check`) after every kind of write,
  project rename included.
- The board API: the move route's new bodies, the preview and the undo.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, prefs, project_rename, qa, roadmap as rm
from pmtool import roadmap_order as ro, sprint_delete
from tests.test_roadmap import ACTORS, clean_env
from tests.test_server import ServerTestCase

TITLES = ["Board polish", "Header and phone", "Squads page revamp",
          "Knowledge base search", "Insights v2", "Roadmap reorder",
          "Real Codex and Antigravity runs", "Teams", "Offline board"]


def seed(conn, project="demo"):
    """This project's shape: goals 1..9 planned as Sprints 19..27, each
    with two tasks; Sprint 19 closed, Sprint 20 active."""
    db.upsert_project(conn, project, goal="g")
    for n, title in enumerate(TITLES, 1):
        name = "Sprint %d" % (18 + n)
        db.add_sprint(conn, project, name, goal=title)
        rm.add_item(conn, project, title)
        rm.approve(conn, project, [n])
        for k in (1, 2):
            db.add_task(conn, project, "s%d-t%d" % (18 + n, k), "T",
                        sprint=name)
        rm.mark_planned(conn, project, n, name, by=rm.PM)
    db.start_sprint(conn, project, "Sprint 19")
    db.close_sprint(conn, project, "Sprint 19")
    db.start_sprint(conn, project, "Sprint 20")


def names(conn, project="demo", status=None):
    return [s["name"] for s in db.list_sprints(conn, project)
            if status is None or s["status"] == status]


def order(conn, project="demo"):
    return [i["id"] for i in rm.list_items(conn, project)
            if i["state"] != "removed"]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        p = mock.patch.dict(os.environ, {
            "PM_DB": self.dbfile, "PM_HOME": os.path.join(self.tmp, "home"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        cwd = os.getcwd()
        os.chdir(plain)
        self.addCleanup(os.chdir, cwd)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)

    def run_as(self, who, *argv):
        env = clean_env(ACTORS[who])
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "demo"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv, who="user"):
        rc, out, err = self.run_as(who, *argv)
        self.assertEqual(rc, 0, "pm %s: %s" % (argv, err))
        return out

    def j(self, *argv, who="user"):
        return json.loads(self.ok("--json", *argv, who=who))

    def refuse(self, *argv, who="user"):
        rc, out, err = self.run_as(who, *argv)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return err

    def holds(self):
        self.assertEqual(ro.check(self.conn, "demo"), [])

    def moves(self):
        return [json.loads(r[0]) for r in self.conn.execute(
            "SELECT data FROM events WHERE kind = 'roadmap_item' AND"
            " json_extract(data, '$.action') = 'move' ORDER BY id")]


class ThisProject(Base):
    """Goal 7 (Sprint 25) ahead of goal 3 (Sprint 21), nobody renaming or
    planning anything by hand."""

    def setUp(self):
        super().setUp()
        seed(self.conn)
        self.holds()

    def test_goal_7_to_the_top_and_everything_follows(self):
        out = self.ok("roadmap", "item", "move", "7", "--top")
        self.assertIn("roadmap item #7 is now at position 3 (Real Codex and "
                      "Antigravity runs, ahead of #3 Squads page revamp)",
                      out)
        self.assertIn("Sprint 25 runs before Sprint 21 (no dependency "
                      "recorded between them)", out)
        self.assertIn("next planned sprint: Sprint 25 (was Sprint 21)", out)
        self.assertIn("pm roadmap item move --undo puts the order back", out)
        self.holds()
        self.assertEqual(order(self.conn), [1, 2, 7, 3, 4, 5, 6, 8, 9])
        self.assertEqual(names(self.conn), [
            "Sprint 19", "Sprint 20", "Sprint 25", "Sprint 21", "Sprint 22",
            "Sprint 23", "Sprint 24", "Sprint 26", "Sprint 27"])
        # pm sprint list: the run order, and it says it isn't the numbers'.
        text = self.ok("sprint", "list")
        rows = [ln.split("  ")[0] for ln in text.splitlines()
                if ln.startswith("Sprint ")]
        self.assertEqual(rows[2:4], ["Sprint 25 (planned): Real Codex and "
                                     "Antigravity runs",
                                     "Sprint 21 (planned): Squads page "
                                     "revamp"])
        self.assertIn("Run order differs from the sprint numbers (the "
                      "roadmap's order): Sprint 25 runs before Sprint 21, "
                      "Sprint 22, Sprint 23, Sprint 24", text)
        d = self.j("sprint", "list")
        self.assertEqual(d["next_sprint"], "Sprint 25")
        self.assertTrue(d["run_order_note"])
        # pm status and pm orient name the next sprint to run.
        self.assertIn("Next sprint to run: Sprint 25 (the roadmap's order: "
                      "it runs before Sprint 21, Sprint 22, Sprint 23, "
                      "Sprint 24)", self.ok("status"))
        self.assertEqual(self.j("status")["next_sprint"]["name"],
                         "Sprint 25")
        import subprocess
        subprocess.run(["git", "init", "-q"], check=True)
        self.assertEqual(self.j("orient")["project"]["next_sprint"],
                         "Sprint 25")
        # The board's sprint list (the picker and the strip) follows.
        from pmtool.routes import core
        self.assertEqual([s["name"] for s in core.list_sprints(
            self.conn, "demo") if s["status"] == "planned"][:2],
            ["Sprint 25", "Sprint 21"])
        # The roadmap reads in the same order.
        v = self.j("roadmap", "show")
        self.assertEqual([(i["id"], i["sprint"]) for i in v["items"]][2:4],
                         [(7, "Sprint 25"), (3, "Sprint 21")])

        # Sprint close carries over to the sprint that is now next, and the
        # QA task goes there too.
        prefs.set_pref(self.conn, "project", qa.KEY_ENABLED, True,
                       project="demo")
        db.update_task(self.conn, "demo", "s20-t1", status="done")
        out = self.ok("sprint", "close", "Sprint 20")
        self.assertIn("carried to: Sprint 25", out)
        self.assertEqual(db.get_task(self.conn, "demo", "s20-t2")["sprint"],
                         "Sprint 25")
        self.assertEqual(db.get_task(self.conn, "demo",
                                     qa.task_slug("Sprint 20"))["sprint"],
                         "Sprint 25")
        self.holds()

    def test_undo_restores_it_exactly(self):
        before = (order(self.conn), [(s["name"], s["position"])
                                     for s in db.list_sprints(self.conn,
                                                              "demo")])
        self.ok("roadmap", "item", "move", "7", "--top")
        out = self.ok("roadmap", "item", "move", "--undo")
        self.assertIn("put back the order from before the move of #7 Real "
                      "Codex and Antigravity runs", out)
        self.assertIn("Sprint 21 runs before Sprint 25", out)
        self.assertEqual((order(self.conn), [
            (s["name"], s["position"])
            for s in db.list_sprints(self.conn, "demo")]), before)
        self.holds()
        ev = self.moves()
        self.assertEqual(len(ev), 2)
        self.assertEqual(ev[1]["order_before"], ev[0]["order_after"])
        self.assertEqual(ev[1]["order_after"], ev[0]["order_before"])
        self.assertTrue(ev[1]["undo_of"])
        # A second undo redoes the move.
        self.ok("roadmap", "item", "move", "--undo")
        self.assertEqual(order(self.conn), [1, 2, 7, 3, 4, 5, 6, 8, 9])
        self.holds()

    def test_undo_refused_when_the_order_changed_since(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        n = len(self.moves())
        db.close_sprint(self.conn, "demo", "Sprint 20")
        db.start_sprint(self.conn, "demo", "Sprint 25")
        snap = (order(self.conn), names(self.conn))
        err = self.refuse("roadmap", "item", "move", "--undo")
        self.assertIn("can't undo the move of #7 Real Codex and Antigravity "
                      "runs: since then, Sprint 20 closed; Sprint 25 started."
                      " Nothing was changed", err)
        self.assertEqual((order(self.conn), names(self.conn)), snap)
        self.assertEqual(len(self.moves()), n)

    def test_undo_refused_after_a_goal_was_planned(self):
        self.ok("roadmap", "item", "move", "9", "--up")
        rm.add_item(self.conn, "demo", "Phones")
        err = self.refuse("roadmap", "item", "move", "--undo")
        self.assertIn("since then, goal #10 Phones was added", err)
        rm.approve(self.conn, "demo", [10])
        db.add_sprint(self.conn, "demo", "Sprint 28")
        rm.mark_planned(self.conn, "demo", 10, "Sprint 28", by=rm.PM)
        err = self.refuse("roadmap", "item", "move", "--undo")
        self.assertIn("goal #10 Phones was planned as Sprint 28", err)
        self.assertIn("Sprint 28 was added", err)

    def test_undo_with_nothing_to_undo_and_a_stale_event(self):
        self.assertIn("no move of a roadmap goal to undo",
                      self.refuse("roadmap", "item", "move", "--undo"))
        a = ro.move(self.conn, "demo", 9, by_step=-1)["event"]
        ro.move(self.conn, "demo", 8, by_step=-1)
        with self.assertRaisesRegex(ValueError, "isn't the latest one"):
            ro.undo(self.conn, "demo", event=a)

    def test_refusals(self):
        n = len(self.moves())
        self.assertIn("roadmap item #2 is planned as Sprint 20, which has "
                      "started: only goals that have not started can be "
                      "moved", self.refuse("roadmap", "item", "move", "2",
                                           "--down"))
        self.assertIn("roadmap item #1 is planned as Sprint 19, which is "
                      "closed", self.refuse("roadmap", "item", "move", "1",
                                            "--to", "5"))
        self.assertIn("nothing moves ahead of a goal whose sprint started",
                      self.refuse("roadmap", "item", "move", "7",
                                  "--before", "2"))
        rm.add_item(self.conn, "demo", "Gone")
        rm.remove_item(self.conn, "demo", 10)
        self.assertIn("was removed", self.refuse(
            "roadmap", "item", "move", "10", "--top"))
        self.assertIn("was removed", self.refuse(
            "roadmap", "item", "move", "7", "--before", "10"))
        self.assertIn("give one of", self.refuse(
            "roadmap", "item", "move", "7"))
        self.assertIn("--undo takes no goal", self.refuse(
            "roadmap", "item", "move", "7", "--undo"))
        for who in ("pm", "worker", "owner", "lead", "assistant", "other"):
            with self.subTest(who=who):
                err = self.refuse("roadmap", "item", "move", "7", "--top",
                                  who=who)
                self.assertIn("`pm roadmap item move` is for you, and this "
                              "is ", err)
                self.assertIn("only the user orders the goals", err)
                self.refuse("roadmap", "item", "move", "--undo", who=who)
                self.refuse("roadmap", "item", "move", "7", "--top",
                            "--dry-run", who=who)
        with self.assertRaises(rm.Refused):
            ro.move(self.conn, "demo", 7, top=True, by=rm.PM)
        self.assertEqual(len(self.moves()), n)
        self.assertEqual(order(self.conn), list(range(1, 10)))
        self.holds()

    def test_to_top_means_first_among_what_has_not_started(self):
        for kw in ({"top": True}, {"to": 1}, {"after": 1}):
            with self.subTest(kw=kw):
                mv = ro.move(self.conn, "demo", 9, **kw)
                self.assertEqual(mv["to"], 3)
                ro.undo(self.conn, "demo")
        mv = ro.move(self.conn, "demo", 9, after=2)
        self.assertEqual(order(self.conn), [1, 2, 9, 3, 4, 5, 6, 7, 8])
        self.assertEqual(mv["ahead_of"], {"item": 3,
                                          "title": "Squads page revamp"})
        self.holds()

    def test_up_down_before_after(self):
        mv = ro.move(self.conn, "demo", 5, by_step=-1)
        self.assertEqual(order(self.conn), [1, 2, 3, 5, 4, 6, 7, 8, 9])
        self.assertEqual([p["text"] for p in mv["pairs"]],
                         ["Sprint 23 runs before Sprint 22"])
        mv = ro.move(self.conn, "demo", 3, by_step=1)
        self.assertEqual(order(self.conn), [1, 2, 5, 3, 4, 6, 7, 8, 9])
        self.assertEqual(mv["behind"], {"item": 5, "title": "Insights v2"})
        ro.move(self.conn, "demo", 3, before=9)
        self.assertEqual(order(self.conn), [1, 2, 5, 4, 6, 7, 8, 3, 9])
        ro.move(self.conn, "demo", 4, after=9)
        self.assertEqual(order(self.conn), [1, 2, 5, 6, 7, 8, 3, 9, 4])
        self.assertEqual(names(self.conn, status="planned"), [
            "Sprint 23", "Sprint 24", "Sprint 25", "Sprint 26", "Sprint 21",
            "Sprint 27", "Sprint 22"])
        self.holds()
        # Already there: nothing changes, no event.
        n = len(self.moves())
        self.assertIn("it was there already", self.ok(
            "roadmap", "item", "move", "4", "--down"))
        self.assertEqual(len(self.moves()), n)

    def test_the_event_and_its_activity_sentence(self):
        self.ok("roadmap", "item", "move", "7", "--top")
        ev = self.moves()[-1]
        self.assertEqual((ev["item"], ev["from"], ev["to"], ev["by"]),
                         (7, 7, 3, "you"))
        self.assertEqual(ev["order_before"], list(range(1, 10)))
        self.assertEqual(ev["order_after"], [1, 2, 7, 3, 4, 5, 6, 8, 9])
        self.assertEqual(ev["ahead_of"], {"item": 3,
                                          "title": "Squads page revamp"})
        self.assertEqual(set(ev["sprints_before"]), {
            "Sprint 21", "Sprint 22", "Sprint 23", "Sprint 24", "Sprint 25"})
        self.assertIn("Sprint 25 runs before Sprint 21", ev["pairs"])
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "pmtool", "static", "roadmap-feed.js"),
                  encoding="utf-8") as f:
            js = f.read()
        self.assertIn('" moved " + d.title + " ahead of " + d.ahead_of.title',
                      js)
        self.assertIn('" undid the move of "', js)

    def test_preview_and_warnings(self):
        # A task in Sprint 25 builds on one in Sprint 22.
        db.update_task(self.conn, "demo", "s25-t1", depends_on=["s22-t2"])
        n = len(self.moves())
        before = (order(self.conn), names(self.conn))
        d = self.j("roadmap", "item", "move", "7", "--top", "--dry-run")
        self.assertNotIn("roadmap", d)
        mv = d["move"]
        self.assertTrue(mv["dry_run"] and mv["changed"])
        self.assertEqual(mv["order_after"], [1, 2, 7, 3, 4, 5, 6, 8, 9])
        self.assertEqual([g["id"] for g in mv["goals"]], mv["order_after"])
        self.assertEqual(mv["sprints_after"][2:4], ["Sprint 25", "Sprint 21"])
        pairs = {p["then"]: p for p in mv["pairs"]}
        self.assertEqual(sorted(pairs), ["Sprint 21", "Sprint 22",
                                         "Sprint 23", "Sprint 24"])
        self.assertEqual(pairs["Sprint 21"]["note"],
                         "no dependency recorded between them")
        self.assertEqual(pairs["Sprint 22"]["dependencies"],
                         [{"task": "s25-t1", "depends_on": "s22-t2"}])
        self.assertIsNone(pairs["Sprint 22"]["note"])
        self.assertEqual(mv["warnings"], [{
            "kind": "builds_on", "sprint": "Sprint 25",
            "builds_on": "Sprint 22",
            "tasks": [{"task": "s25-t1", "depends_on": "s22-t2"}],
            "text": "Sprint 25 builds on Sprint 22: its task s25-t1 depends"
                    " on s22-t2, which would now run after it"}])
        self.assertEqual((mv["next_sprint_before"], mv["next_sprint"]),
                         ("Sprint 21", "Sprint 25"))
        # Nothing was written.
        self.assertEqual((order(self.conn), names(self.conn)), before)
        self.assertEqual(len(self.moves()), n)
        text = self.ok("roadmap", "item", "move", "7", "--top", "--dry-run")
        self.assertIn("roadmap item #7 would be at position 3", text)
        self.assertIn("new order: 1. #1 Board polish; 2. #2 Header and "
                      "phone; 3. #7 Real Codex", text)
        self.assertIn("warning: Sprint 25 builds on Sprint 22", text)
        self.assertIn("dry run: nothing changed", text)
        # A dependency the right way round after the move is no warning,
        # and no "no dependency" note either: Sprint 26 builds on 27.
        db.update_task(self.conn, "demo", "s26-t1", depends_on=["s27-t1"])
        mv = ro.move(self.conn, "demo", 9, before=8, dry_run=True)
        self.assertEqual(mv["warnings"], [])
        self.assertEqual([(p["text"], p["note"]) for p in mv["pairs"]],
                         [("Sprint 27 runs before Sprint 26", None)])
        # And down past a sprint that builds on it: a warning.
        mv = ro.move(self.conn, "demo", 4, after=8, dry_run=True)
        self.assertEqual([w["text"][:36] for w in mv["warnings"]],
                         ["Sprint 25 builds on Sprint 22: its t"])
        # A dry run of an undo writes nothing either.
        ro.move(self.conn, "demo", 9, by_step=-1)
        u = ro.undo(self.conn, "demo", dry_run=True)
        self.assertEqual(u["order_after"], list(range(1, 10)))
        self.assertEqual(order(self.conn), [1, 2, 3, 4, 5, 6, 7, 9, 8])

    def test_project_rename_keeps_the_order_and_the_undo(self):
        ro.move(self.conn, "demo", 7, top=True)
        project_rename.rename(self.conn, "demo", "svc", db_only=True)
        self.assertEqual(ro.check(self.conn, "svc"), [])
        self.assertEqual(order(self.conn, "svc"), [1, 2, 7, 3, 4, 5, 6, 8, 9])
        self.assertEqual(names(self.conn, "svc")[2], "Sprint 25")
        self.assertEqual(db.next_planned_sprint(self.conn, "svc")["name"],
                         "Sprint 25")
        ro.undo(self.conn, "svc")
        self.assertEqual(order(self.conn, "svc"), list(range(1, 10)))
        self.assertEqual(ro.check(self.conn, "svc"), [])


class Mixed(Base):
    """Proposed, approved and planned goals, and planned sprints with no
    goal (the PM's own, a QA sprint)."""

    def setUp(self):
        super().setUp()
        c = self.conn
        db.upsert_project(c, "demo", goal="g")
        db.add_sprint(c, "demo", "S1")
        db.start_sprint(c, "demo", "S1")
        for t in ("A", "B", "C", "D", "E"):
            rm.add_item(c, "demo", t)
        rm.approve(c, "demo", [1, 2, 3, 4])
        db.add_sprint(c, "demo", "SA")
        rm.mark_planned(c, "demo", 1, "SA", by=rm.PM)
        db.add_sprint(c, "demo", "Hardening")      # the PM's own
        db.add_sprint(c, "demo", "SB")
        rm.mark_planned(c, "demo", 2, "SB", by=rm.PM)
        db.add_sprint(c, "demo", "SC")
        rm.mark_planned(c, "demo", 3, "SC", by=rm.PM)
        # Goals: A(SA) B(SB) C(SC) D(approved) E(proposed)
        self.assertEqual(names(c), ["S1", "SA", "Hardening", "SB", "SC"])
        self.holds()

    def test_a_sprint_with_no_goal_keeps_its_slot(self):
        ro.move(self.conn, "demo", 3, top=True)
        self.assertEqual(order(self.conn), [3, 1, 2, 4, 5])
        self.assertEqual(names(self.conn), ["S1", "SC", "Hardening", "SA",
                                            "SB"])
        ro.move(self.conn, "demo", 3, to=5)
        self.assertEqual(order(self.conn), [1, 2, 4, 5, 3])
        self.assertEqual(names(self.conn), ["S1", "SA", "Hardening", "SB",
                                            "SC"])
        self.holds()

    def test_between_unplanned_and_planned_goals(self):
        # A proposed goal to the top: no sprint changes place.
        mv = ro.move(self.conn, "demo", 5, top=True)
        self.assertEqual(order(self.conn), [5, 1, 2, 3, 4])
        self.assertEqual((mv["pairs"], mv["sprints_after"]),
                         ([], mv["sprints_before"]))
        # A planned goal past unplanned ones: only the planned order counts.
        mv = ro.move(self.conn, "demo", 1, after=4)
        self.assertEqual(order(self.conn), [5, 2, 3, 4, 1])
        self.assertEqual(names(self.conn), ["S1", "SB", "Hardening", "SC",
                                            "SA"])
        # Every pair that changed, the goal-less sprint's too (it kept its
        # slot, so SB now runs before it).
        self.assertEqual([p["text"] for p in mv["pairs"]],
                         ["SB runs before Hardening", "SB runs before SA",
                          "Hardening runs before SA", "SC runs before SA"])
        self.holds()
        # The PM plans D: its sprint goes in D's place, before SA.
        db.add_sprint(self.conn, "demo", "SD")
        self.assertEqual(names(self.conn)[-1], "SD")
        rm.mark_planned(self.conn, "demo", 4, "SD", by=rm.PM)
        self.assertEqual(names(self.conn), ["S1", "SB", "Hardening", "SC",
                                            "SD", "SA"])
        self.holds()

    def test_goals_of_one_sprint_move_together(self):
        # A sprint holds one goal since the rule (docs/roadmap.md, section
        # 17), but an older database may hold two: they still move as one.
        from tests.test_roadmap_one_goal import plan_as_before_the_rule
        plan_as_before_the_rule(self.conn, "demo", 4, "SA")
        self.assertEqual(order(self.conn), [1, 4, 2, 3, 5])
        self.holds()
        ro.move(self.conn, "demo", 4, to=5)
        self.assertEqual(order(self.conn), [2, 3, 5, 1, 4])
        self.assertEqual(names(self.conn), ["S1", "SB", "Hardening", "SC",
                                            "SA"])
        self.holds()

    def test_a_sprint_started_out_of_order(self):
        db.start_sprint(self.conn, "demo", "S1")   # already active: no-op
        db.close_sprint(self.conn, "demo", "S1")
        db.start_sprint(self.conn, "demo", "SC")
        self.assertEqual(names(self.conn), ["S1", "SC", "SA", "Hardening",
                                            "SB"])
        self.assertEqual(order(self.conn), [3, 1, 2, 4, 5])
        self.holds()
        self.assertIn("which has started", self.refuse(
            "roadmap", "item", "move", "3", "--down"))
        mv = ro.move(self.conn, "demo", 2, top=True)
        self.assertEqual(order(self.conn), [3, 2, 1, 4, 5])
        self.assertEqual(mv["to"], 2)
        self.holds()

    def test_qa_sprint_at_close_and_the_invariant_after_every_write(self):
        c = self.conn
        prefs.set_pref(c, "project", qa.KEY_ENABLED, True, project="demo")
        steps = [
            ("move", lambda: ro.move(c, "demo", 2, top=True)),
            ("undo", lambda: ro.undo(c, "demo")),
            ("approve", lambda: rm.approve(c, "demo", [5])),
            ("unapprove", lambda: rm.unapprove(c, "demo", [5])),
            ("add", lambda: rm.add_item(c, "demo", "F", at=1)),
            ("remove", lambda: rm.remove_item(c, "demo", 6)),
            ("restore", lambda: rm.restore_item(c, "demo", 6)),
            ("sprint add", lambda: db.add_sprint(c, "demo", "SX")),
            ("plan into the active sprint",
             lambda: rm.mark_planned(c, "demo", 4, "S1", by=rm.PM)),
            ("unplan by sprint delete", lambda: (
                rm.mark_planned(c, "demo", 5, "SX", by=rm.YOU)
                if rm.approve(c, "demo", [5]) else None,
                sprint_delete.delete_sprint(c, "demo", "SX"))),
            ("close with QA", lambda: (
                db.add_task(c, "demo", "s1-done", "T", sprint="S1"),
                db.update_task(c, "demo", "s1-done", status="done"),
                db.close_sprint(c, "demo", "S1"),
                qa.plan_after_close(c, "demo", "S1"))),
            ("start out of order", lambda: db.start_sprint(c, "demo", "SB")),
            ("close", lambda: db.close_sprint(c, "demo", "SB")),
            ("rename", lambda: project_rename.rename(c, "demo", "svc",
                                                     db_only=True)),
        ]
        project = "demo"
        for what, fn in steps:
            with self.subTest(write=what):
                fn()
                if what == "rename":
                    project = "svc"
                self.assertEqual(ro.check(c, project), [])
        # QA's task went to the next sprint in run order when S1 closed.
        self.assertEqual(db.get_task(c, "svc", qa.task_slug("S1"))["sprint"],
                         "SA")


class Plan(unittest.TestCase):
    """:func:`roadmap_order.plan` on its own."""

    def sprint(self, i, name, status="planned"):
        return {"id": i, "name": name, "status": status, "position": i}

    def test_legacy_orders_are_made_one(self):
        sprints = [self.sprint(1, "P1"), self.sprint(2, "Done", "closed"),
                   self.sprint(3, "P2")]
        items = [{"id": 1, "state": "planned", "sprint": "P2"},
                 {"id": 2, "state": "proposed", "sprint": None},
                 {"id": 3, "state": "planned", "sprint": "Done"},
                 {"id": 4, "state": "planned", "sprint": "P1"}]
        ids, run, pos = ro.plan(items, sprints)
        self.assertEqual(run, ["Done", "P2", "P1"])
        self.assertEqual(ids, [3, 2, 1, 4])
        self.assertEqual(sorted(pos.values()), [1, 2, 3])


class Api(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        for n, t in enumerate(("A", "B", "C"), 1):
            db.add_sprint(conn, "alpha", "S%d" % n)
            rm.add_item(conn, "alpha", t)
            rm.approve(conn, "alpha", [n])
            rm.mark_planned(conn, "alpha", n, "S%d" % n, by=rm.PM)
        db.start_sprint(conn, "alpha", "S1")
        self.c = conn

    def bad(self, method, path, body, status, word):
        resp, data = self.request(method, path, body=body)
        self.assertEqual(resp.status, status, data)
        self.assertIn(word, json.loads(data)["error"])

    def test_preview_move_and_undo(self):
        d = self.post("/api/roadmap/alpha/items/3/move/preview",
                      {"top": True})
        self.assertEqual(d["move"]["order_after"], [1, 3, 2])
        self.assertEqual([p["text"] for p in d["move"]["pairs"]],
                         ["S3 runs before S2"])
        self.assertEqual(d["move"]["pairs"][0]["note"],
                         "no dependency recorded between them")
        self.assertEqual(order(self.c, "alpha"), [1, 2, 3])
        d = self.post("/api/roadmap/alpha/items/3/move", {"before": 2})
        self.assertEqual((d["item"]["position"], d["move"]["to"]), (2, 2))
        self.assertEqual([i["id"] for i in d["roadmap"]["items"]], [1, 3, 2])
        self.assertEqual(names(self.c, "alpha"), ["S1", "S3", "S2"])
        ev = d["move"]["event"]
        d = self.post("/api/roadmap/alpha/moves/undo", {"event": ev})
        self.assertEqual(d["move"]["undo_of"], ev)
        self.assertEqual(names(self.c, "alpha"), ["S1", "S2", "S3"])
        # The old bodies still work.
        d = self.post("/api/roadmap/alpha/items/3/move", {"by": -1})
        self.assertEqual(d["item"]["position"], 2)
        d = self.post("/api/roadmap/alpha/items/3/move", {"after": 2})
        self.assertEqual(d["item"]["position"], 3)

    def test_errors(self):
        for body, word in (({}, "send one of"), ({"top": True, "to": 1},
                                                  "send one of"),
                           ({"by": 2}, "by must be"), ({"top": 1}, "top"),
                           ({"x": 1}, "unknown field"),
                           ({"before": "2"}, "whole number")):
            with self.subTest(body=body):
                self.bad("POST", "/api/roadmap/alpha/items/3/move", body,
                         400, word)
        self.bad("POST", "/api/roadmap/alpha/items/1/move", {"top": True},
                 400, "has started")
        self.bad("POST", "/api/roadmap/alpha/items/3/move/preview",
                 {"before": 1}, 400, "nothing moves ahead")
        self.bad("POST", "/api/roadmap/alpha/items/9/move", {"top": True},
                 404, "no roadmap item #9")
        self.bad("POST", "/api/roadmap/alpha/moves/undo", {}, 400,
                 "no move of a roadmap goal to undo")
        self.bad("POST", "/api/roadmap/alpha/moves/undo", {"event": "x"},
                 400, "event id")
        self.bad("POST", "/api/roadmap/nope/moves/undo", {}, 404,
                 "unknown project")


if __name__ == "__main__":
    unittest.main()
