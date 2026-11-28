"""Fixes for the bugs QA found in Sprint 14 (task fixes-s14; QA's write-ups
in docs/qa/sprint-14/, its tests in tests/qa/). One class per bug, named
after it."""
import glob
import json
import multiprocessing
import os
import shutil
import tempfile
import unittest
from unittest import mock

from pmtool import assistant, db, request_goal, requests_store as rs
from tests import request_state_procs as procs
from tests import test_board_leftovers_4 as leftovers_4
from tests.test_request_assistant import CLICase


class GoalCase(CLICase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "Now")
        self.ok(*self.P, "sprint", "start", "Now")

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def goal(self, title):
        rid = self.add(title, "--no-assistant")
        self.pj("request", "result", str(rid), "--data",
                json.dumps({"goal": {"title": title}}))
        return rid

    def file(self, sprint, slugs, *extra):
        for slug in slugs:
            self.ok(*self.P, "task", "add", slug, "Do " + slug, "--sprint",
                    sprint, "--label", "from-user", *extra)

    def close(self, rid, sprint, *extra):
        return self.run_pm("--json", *self.P, "request", "close", str(rid),
                           "--status", "planned", "--sprint", sprint, *extra)

    def goals(self):
        return [g["id"] for g in self.pj("status")["goals_to_plan"]]


class GoalPlanTakesOtherRequestsTasks(GoalCase):
    """qa-bug-goal-plan-takes-other-requests-tasks: the default links only
    the tasks tied to the request, never the sprint's other tasks."""

    def test_two_goals_in_one_sprint(self):
        a, b = self.goal("a"), self.goal("b")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["a1", "a2"], "--request", str(a))
        code, out, err = self.close(a, "X")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["plan"]["task_slugs"], ["a1", "a2"])
        self.file("X", ["b1"], "--request", str(b))
        # Filed after both requests, tied to neither: in no plan.
        self.file("X", ["loose"])
        code, out, err = self.close(b, "X")
        self.assertEqual(code, 0, err)
        v = json.loads(out)
        self.assertEqual(v["plan"]["task_slugs"], ["b1"])
        self.assertEqual(v["request"]["task_slugs"], ["b1"])
        out = assistant.undo(self.conn(), "demo", b)
        self.assertEqual([x["slug"] for x in out["removed"]], ["b1"])
        left = sorted(t["slug"] for t in self.pj("task", "list")["tasks"])
        self.assertEqual(left, ["a1", "a2", "loose", "old"])
        va = self.pj("request", "show", str(a))
        self.assertTrue(all(t["exists"] for t in va["plan"]["tasks"]))

    def test_untied_tasks_refused_without_task(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["x1"])  # filed after the request, but not for it
        code, out, err = self.close(rid, "X")
        self.assertEqual(code, 2, out)
        self.assertIn("no task in sprint X is tied to request #%d" % rid, err)
        self.assertIn("--request %d" % rid, err)
        self.assertIn("--task SLUG", err)
        v = self.pj("request", "show", str(rid))
        self.assertIsNone(v["plan"])
        self.assertEqual(v["request"]["status"], "new")
        self.assertIn(rid, self.goals())
        # Named with --task: linked.
        code, out, err = self.close(rid, "X", "--task", "x1")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["plan"]["task_slugs"], ["x1"])

    def test_request_option_is_recorded_like_the_assistants(self):
        rid = self.goal("g")
        self.ok(*self.P, "task", "add", "t1", "T1", "--request", "#%d" % rid)
        ev = [e for e in self.pj("task", "show", "t1")["events"]
              if e["kind"] == "task_add"]
        self.assertEqual(ev[0]["data"]["source"], "request:%d" % rid)
        self.assertEqual(request_goal.filed_for(self.conn(), "demo", rid),
                         ["t1"])
        # An unknown or malformed request: refused, no task filed.
        for bad, text in (("99", "no request 99"), ("x", "invalid request")):
            code, out, err = self.run_pm(*self.P, "task", "add", "t2", "T2",
                                         "--request", bad)
            self.assertEqual(code, 2, out)
            self.assertIn(text, err)
        self.assertNotIn("t2", [t["slug"] for t in
                                self.pj("task", "list")["tasks"]])

    def test_assistant_filed_tasks_still_count(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        with mock.patch.dict(os.environ, {request_goal.ENV: "demo:%d" % rid}):
            self.ok(*self.P, "task", "add", "f1", "F1", "--sprint", "X")
        self.assertEqual(request_goal.default_tasks(
            self.conn(), "demo", rs.get_request(self.conn(), "demo", rid),
            "X"), ["f1"])

    def test_plans_already_in_the_data_keep_loading(self):
        # A plan recorded by the old default (the sprint's tasks filed since
        # the request) keeps its stored task list.
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "X")
        self.file("X", ["o1", "o2"])
        c = self.conn()
        rs.add_message(c, "demo", rid, json.dumps(
            {"kind": "plan", "sprint": "X", "tasks": ["o1", "o2"],
             "new_sprint": True, "status": "planned"}), author="pm",
            via="close")
        rs.update_request(c, "demo", rid, status="planned",
                          task_slugs=["o1", "o2"], via="close")
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["plan"]["task_slugs"], ["o1", "o2"])
        self.assertEqual(v["label"], "Planned as sprint X")
        self.assertNotIn(rid, self.goals())


class GoalCloseSprintNoTasks(GoalCase):
    """qa-bug-goal-close-sprint-no-tasks: closing as planned into a sprint
    with none of the goal's tasks is refused; the goal stays to plan."""

    def unchanged(self, rid):
        v = self.pj("request", "show", str(rid))
        self.assertIsNone(v["plan"])
        self.assertEqual(v["request"]["status"], "new")
        self.assertIsNotNone(v["pm_waiting"])
        self.assertIn(rid, self.goals())

    def test_empty_sprint_and_sprint_of_older_tasks(self):
        self.ok(*self.P, "sprint", "add", "Before")
        self.file("Before", ["b1"])
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "Empty")
        n = len(self.pj("request", "show", str(rid))["messages"])
        for sprint in ("Empty", "Before"):
            code, out, err = self.close(rid, sprint)
            self.assertEqual(code, 2, out)
            self.assertIn("no task in sprint %s is tied to request #%d"
                          % (sprint, rid), err)
            self.unchanged(rid)
        # Nothing was written for the refused closes.
        self.assertEqual(len(self.pj("request", "show", str(rid))[
            "messages"]), n)

    def test_tasks_filed_into_another_sprint_say_where(self):
        rid = self.goal("g")
        self.ok(*self.P, "sprint", "add", "Offline")
        self.ok(*self.P, "sprint", "add", "Ofline")  # the typo
        self.file("Ofline", ["c1"], "--request", str(rid))
        code, out, err = self.close(rid, "Offline")
        self.assertEqual(code, 2, out)
        self.assertIn("(c1, tied to it, is in another sprint)", err)
        self.unchanged(rid)


class GoalWithdrawWording(GoalCase):
    """qa-bug-goal-withdraw-wording: a goal withdrawn before the PM said
    anything says it was withdrawn, and the feed words it so."""

    def feed(self, rid):
        evs = self.conn().execute(
            "SELECT id, kind, data FROM events WHERE kind LIKE 'request_%'"
            " AND json_extract(data, '$.request') = ? ORDER BY id",
            (rid,)).fetchall()
        rows = leftovers_4.run_feed([
            leftovers_4.ev(i, k, json.loads(d)) for i, k, d in evs])
        return [r[2] for r in rows if r[1]]

    def test_withdrawn_before_the_pm_replied(self):
        rid = self.goal("G")
        assistant.undo(self.conn(), "demo", rid)
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["request"]["status"], v["label"], v["pm_waiting"]),
                         ("declined", "Withdrawn", None))
        self.assertEqual(v["next"], request_goal.WITHDRAWN_CLOSED)
        self.assertNotIn("next check", v["next"])
        if leftovers_4.NODE:
            said = self.feed(rid)
            self.assertIn("You withdrew the goal of request %d" % rid, said)
            self.assertFalse([s for s in said if "undid the tasks" in s
                              or "closed" in s], said)

    def test_withdrawn_after_an_ack_still_tells_the_pm(self):
        rid = self.goal("G")
        self.ok(*self.P, "request", "ack", str(rid))
        assistant.undo(self.conn(), "demo", rid)
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["next"], request_goal.WITHDRAWN_NEXT)
        self.assertIsNotNone(v["pm_waiting"])

    def test_an_old_withdrawal_reads_as_one_too(self):
        # Written before "withdrawn" came first in the message.
        rows = leftovers_4.run_feed([leftovers_4.ev(
            1, "request_message", {"request": 3, "author": "you",
                                   "message": 1, "preview":
                                   '{"kind": "undo", "removed": [], "kept": '
                                   '[], "withdrawn": "G"}'})]) \
            if leftovers_4.NODE else []
        if rows:
            self.assertEqual(rows[0][2], "You withdrew the goal of request 3")


class RequestStateTmpFileRace(unittest.TestCase):
    """qa-bug-request-state-tmp-file-race: several processes write and read
    one request's state file at once; no writer fails (each has its own
    temp file), no reader sees a missing or torn file, no temp file is
    left behind."""

    WRITERS, READERS, ROUNDS = 4, 2, 300

    def test_writers_and_readers_race(self):
        home = tempfile.mkdtemp(prefix="pm-state-race-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            assistant.write_state(procs.PROJECT, procs.RID, {"seed": True})
            folder = assistant._dir(procs.PROJECT)
        ctx = multiprocessing.get_context("spawn")
        n = self.WRITERS + self.READERS
        barrier = ctx.Barrier(n)
        outs = [os.path.join(home, "out-%d.json" % i) for i in range(n)]
        ps = [ctx.Process(target=procs.writer if i < self.WRITERS
                          else procs.reader,
                          args=(i, home, self.ROUNDS, barrier, outs[i]))
              for i in range(n)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(procs.BARRIER_TIMEOUT + 60)
            self.assertEqual(p.exitcode, 0)
        res = []
        for o in outs:
            with open(o) as f:
                res.append(json.load(f))
        self.assertEqual([r["errors"] for r in res], [[]] * n)
        self.assertEqual([r["empty"] for r in res[self.WRITERS:]],
                         [0] * self.READERS)
        self.assertEqual(glob.glob(os.path.join(folder, "*.tmp")), [])
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            self.assertIn("writer", assistant.read_state(procs.PROJECT,
                                                         procs.RID))

    def test_a_failed_write_leaves_no_temp_file(self):
        home = tempfile.mkdtemp(prefix="pm-state-race-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"PM_HOME": home}):
            with self.assertRaises(TypeError):
                assistant.write_state("p", 2, {"x": object()})
            self.assertEqual(os.listdir(assistant._dir("p")), [])
            self.assertEqual(assistant.read_state("p", 2), {})
            self.assertEqual(assistant.read_state("nowhere", 3), {})


if __name__ == "__main__":
    unittest.main()
