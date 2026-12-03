import json

from pmtool import db, stats
from tests.test_cli import CLITestCase



def ts(minutes):
    h, m = divmod(minutes, 60)
    return "2026-01-05T%02d:%02d:00Z" % (10 + h, m)


class StatsTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ["-p", "demo"]

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def insert(self, slug, kind, data, when):
        c = self.conn()
        with c:
            c.execute("INSERT INTO events (ts, project, task_id, kind, data)"
                      " VALUES (?, 'demo', ?, ?, ?)",
                      (when, db.task_id("demo", slug), kind,
                       json.dumps(data)))

    def moves(self, slug, *steps):
        """steps: (minutes, from, to); also sets the task's status."""
        for minutes, frm, to in steps:
            self.insert(slug, "status", {"from": frm, "to": to}, ts(minutes))
        c = self.conn()
        with c:
            c.execute("UPDATE tasks SET status = ? WHERE id = ?",
                      (steps[-1][2], db.task_id("demo", slug)))

    def add_run(self, slug, n, start, finish=None, outcome=None):
        self.insert(slug, "run_start", {"run": n, "model": "opus"}, ts(start))
        if finish is not None:
            self.insert(slug, "run_finish",
                        {"run": n, "outcome": outcome, "verdict": None,
                         "seconds": (finish - start) * 60}, ts(finish))

    def seed(self):
        self.ok(*self.P, "sprint", "add", "S1", "--goal", "first")
        self.ok(*self.P, "sprint", "add", "S2")
        self.ok(*self.P, "sprint", "start", "S1")
        for s in "abc":
            self.ok(*self.P, "task", "add", s, "Task " + s)
        self.ok(*self.P, "task", "add", "d", "Task d", "--sprint", "S2")
        self.ok(*self.P, "task", "add", "e", "Task e", "--sprint", "")
        # a: re-entered in_progress; cycle = first in_progress -> done.
        self.moves("a", (0, "backlog", "in_progress"),
                   (60, "in_progress", "review"),
                   (120, "review", "in_progress"),
                   (134, "in_progress", "done"))
        self.add_run("a", 1, 0, 60, "ok")
        # b: done, reopened, done again: cycle runs to the last done.
        self.moves("b", (0, "backlog", "in_progress"),
                   (60, "in_progress", "done"),
                   (70, "done", "in_progress"),
                   (180, "in_progress", "done"))
        self.add_run("b", 1, 0, 50, "failed")
        self.add_run("b", 2, 70, 170, "ok")
        # c: started, run never finished.
        self.moves("c", (5, "backlog", "in_progress"))
        self.add_run("c", 1, 5)
        # d: imported as done, no status events.
        c = self.conn()
        with c:
            c.execute("UPDATE tasks SET status = 'done' WHERE id = ?",
                      (db.task_id("demo", "d"),))

    def by_slug(self, data):
        return {t["slug"]: t for t in data["tasks"]}

    def test_default_scope_is_active_sprint(self):
        self.seed()
        data = self.j(*self.P, "stats")
        self.assertEqual(data["scope"], "S1")
        self.assertEqual([s["name"] for s in data["sprints"]], ["S1"])
        t = self.by_slug(data)
        self.assertEqual(sorted(t), ["a", "b", "c"])
        self.assertEqual(t["a"]["cycle_seconds"], 134 * 60)
        self.assertEqual(t["b"]["cycle_seconds"], 180 * 60)
        self.assertIsNone(t["c"]["cycle_seconds"])
        self.assertEqual((t["a"]["runs"], t["a"]["rework"]), (1, 0))
        self.assertEqual((t["b"]["runs"], t["b"]["rework"]), (2, 1))
        self.assertEqual(t["b"]["outcomes"],
                         {"ok": 1, "failed": 1, "abandoned": 0})
        self.assertEqual(t["c"]["runs"], 1)
        self.assertTrue(t["c"]["open_run"])
        self.assertEqual(t["c"]["finished_runs"], 0)
        self.assertEqual(t["c"]["outcomes"],
                         {"ok": 0, "failed": 0, "abandoned": 0})
        s1 = data["sprints"][0]
        self.assertEqual(s1["done"], 2)
        self.assertEqual(s1["total"], 3)
        self.assertEqual(s1["avg_cycle_seconds"], (134 + 180) * 30)
        self.assertEqual(s1["rework_rate"], 0.5)
        self.assertEqual(s1["success_rate"], round(2 / 3, 4))
        self.assertEqual(s1["status"], "active")
        self.assertIsNotNone(s1["started"])
        self.assertIsNone(s1["closed"])
        self.assertEqual(data["slowest"], ["b", "a"])
        self.assertEqual(data["reworked"], ["b"])
        self.assertEqual(data["totals"]["done"], 2)

    def test_rework_uses_closed_outcomes(self):
        for slug in ("recorded-again", "retried", "abandoned"):
            self.ok(*self.P, "task", "add", slug, slug)
            self.moves(slug, (10, "backlog", "done"))
        self.add_run("recorded-again", 1, 0, 1, "ok")
        self.add_run("recorded-again", 2, 2, 3, "ok")
        self.add_run("retried", 1, 0, 1, "failed")
        self.add_run("retried", 2, 2, 3, "ok")
        self.add_run("abandoned", 1, 0, 1, "abandoned")
        data = self.j(*self.P, "stats")
        tasks = self.by_slug(data)
        self.assertEqual({slug: t["rework"] for slug, t in tasks.items()},
                         {"recorded-again": 0, "retried": 1, "abandoned": 1})
        self.assertCountEqual(data["reworked"], ["retried", "abandoned"])
        self.assertEqual(data["totals"]["rework_rate"], 0.6667)

    def test_all_scope(self):
        self.seed()
        data = self.j(*self.P, "stats", "--sprint", "all")
        self.assertEqual(data["scope"], "all")
        groups = {g["name"]: g for g in data["sprints"]}
        self.assertEqual(list(groups), ["S1", "S2", None])
        s2 = groups["S2"]
        self.assertEqual((s2["done"], s2["total"]), (1, 1))
        self.assertIsNone(s2["avg_cycle_seconds"])  # imported: no events
        self.assertEqual(s2["rework_rate"], 0.0)
        self.assertIsNone(s2["success_rate"])  # no runs
        self.assertIsNone(s2["started"])
        self.assertEqual(groups[None]["status"], "unscheduled")
        self.assertEqual((groups[None]["done"], groups[None]["total"]),
                         (0, 1))
        self.assertIsNone(groups[None]["rework_rate"])
        tot = data["totals"]
        self.assertEqual((tot["done"], tot["total"]), (3, 5))
        self.assertEqual(tot["avg_cycle_seconds"], (134 + 180) * 30)
        self.assertEqual(tot["rework_rate"], round(1 / 3, 4))
        self.assertEqual(tot["success_rate"], round(2 / 3, 4))
        self.assertEqual((tot["runs"], tot["finished_runs"], tot["ok_runs"]),
                         (4, 3, 2))
        self.assertIsNone(self.by_slug(data)["d"]["cycle_seconds"])

    def test_named_and_closed_sprint(self):
        self.seed()
        self.ok(*self.P, "sprint", "close", "--carry-to", "S2")
        data = self.j(*self.P, "stats", "--sprint", "S1")
        s1 = data["sprints"][0]
        self.assertEqual(s1["status"], "closed")
        self.assertIsNotNone(s1["closed"])
        self.assertEqual((s1["done"], s1["total"]), (2, 2))  # c carried
        data = self.j(*self.P, "stats", "--sprint", "S2")
        self.assertEqual(sorted(self.by_slug(data)), ["c", "d"])
        # No active sprint now -> default is all.
        self.assertEqual(self.j(*self.P, "stats")["scope"], "all")

    def test_retro_cycle_time_matches_stats(self):
        """The retro's cycle_time_avg_s and pm stats' avg_cycle_seconds use
        one definition: first in_progress -> last done, whole history."""
        self.seed()  # a: reworked via review; b: reopened after done
        for s in ("rw", "straight", "early"):
            self.ok(*self.P, "task", "add", s, "Task " + s)
        # rw: sent back to backlog, then in_progress again, then done.
        self.moves("rw", (10, "backlog", "in_progress"),
                   (40, "in_progress", "review"),
                   (50, "review", "backlog"),
                   (90, "backlog", "in_progress"),
                   (130, "in_progress", "done"))
        # straight: backlog -> done, never in_progress: no cycle time.
        self.moves("straight", (20, "backlog", "done"))
        # early: started before the sprint's start time, done after it.
        self.moves("early", (0, "backlog", "in_progress"),
                   (200, "in_progress", "done"))
        c = self.conn()
        with c:
            c.execute("UPDATE sprints SET started = ? WHERE name = 'S1'",
                      (ts(30),))
        before = self.j(*self.P, "stats", "--sprint", "S1")["sprints"][0]
        expect = (134 + 180 + 120 + 200) * 60 // 4
        self.assertEqual(before["avg_cycle_seconds"], expect)
        retro = self.j(*self.P, "sprint", "close", "--carry-to", "S2")
        after = self.j(*self.P, "stats", "--sprint", "S1")["sprints"][0]
        self.assertEqual(retro["cycle_time_avg_s"], expect)
        self.assertEqual(after["avg_cycle_seconds"], expect)
        self.assertIn("rw", retro["rework"])
        self.assertIn("straight", retro["done"])

    def test_text_output(self):
        self.seed()
        out = self.ok(*self.P, "stats", "--sprint", "all")
        self.assertIn("stats for demo (all sprints)", out)
        self.assertIn("2h 14m", out)
        self.assertIn("3h 0m", out)
        self.assertIn("(unscheduled)", out)
        self.assertIn("67% (2/3)", out)
        self.assertIn("slowest:", out)
        self.assertIn("rework:", out)
        self.assertIn("1 ok, 1 failed", out)
        self.assertIn("total", out)

    def test_read_only(self):
        self.seed()
        c = self.conn()
        before = db.latest_event_id(c)
        self.ok(*self.P, "stats", "--sprint", "all")
        self.ok(*self.P, "stats")
        self.assertEqual(db.latest_event_id(c), before)

    def test_unknown_project_is_empty(self):
        data = self.j("-p", "nope", "stats")
        self.assertEqual(data["tasks"], [])
        self.assertEqual(data["sprints"], [])
        self.assertEqual(data["totals"]["total"], 0)
        self.assertIsNone(data["totals"]["avg_cycle_seconds"])
        self.assertIsNone(data["totals"]["rework_rate"])
        self.assertIsNone(data["totals"]["success_rate"])
        self.assertIn("no tasks", self.ok("-p", "nope", "stats"))
        self.assertIsNone(db.get_project(self.conn(), "nope"))

    def test_no_sprints_tasks_unscheduled(self):
        self.ok(*self.P, "task", "add", "x", "X")
        self.moves("x", (0, "backlog", "in_progress"),
                   (45, "in_progress", "done"))
        data = self.j(*self.P, "stats")
        self.assertEqual(data["scope"], "all")
        self.assertEqual([g["name"] for g in data["sprints"]], [None])
        self.assertEqual(data["totals"]["avg_cycle_seconds"], 45 * 60)
        self.assertEqual(data["totals"]["rework_rate"], 0.0)
        self.assertIsNone(data["totals"]["success_rate"])
        self.assertIn("45m", self.ok(*self.P, "stats"))

    def test_empty_sprint(self):
        self.ok(*self.P, "sprint", "add", "S1")
        self.ok(*self.P, "sprint", "start", "S1")
        data = self.j(*self.P, "stats")
        self.assertEqual(data["scope"], "S1")
        self.assertEqual(data["sprints"][0]["total"], 0)
        self.assertIsNone(data["sprints"][0]["avg_cycle_seconds"])
        self.assertIn("no tasks", self.ok(*self.P, "stats"))

    def test_errors(self):
        self.ok(*self.P, "task", "add", "x", "X")
        out, err = self.pm_fail(*self.P, "stats", "--sprint", "zz")
        self.assertIn("no sprint", err)
        out, err = self.pm_fail("-p", "nope", "stats", "--sprint", "zz")
        self.assertIn("no sprint", err)
        out, err = self.pm_fail(*self.P, "stats", "--sprint", " ")
        self.assertIn("must not be empty", err)

    def test_fmt_duration(self):
        f = stats.fmt_duration
        self.assertEqual(f(None), "-")
        self.assertEqual(f(0), "0s")
        self.assertEqual(f(45), "45s")
        self.assertEqual(f(300), "5m")
        self.assertEqual(f(305), "5m 5s")
        self.assertEqual(f(8040), "2h 14m")
        self.assertEqual(f(3 * 86400 + 4 * 3600 + 59), "3d 4h")
