"""``pmtool/insights.py`` (the maths, groupings, small-n rules, duplicates
and archived tasks) behind ``pm stats --by``. The board's /insights page
and its old ``GET /api/insights`` went with insights-page-2: the page is
tested in tests/test_insights_page.py."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, insights, relations


def _ts(minute):
    """A fixed timestamp ``minute`` minutes after 2026-01-01 10:00Z."""
    h, m = divmod(600 + minute, 60)
    return "2026-01-01T%02d:%02d:00Z" % (h, m)


class Fixture:
    """A project with closed sprints whose events have fixed times."""

    def __init__(self, conn, project="p"):
        self.conn, self.project = conn, project
        db.upsert_project(conn, project)

    def sprint(self, name, start, end):
        db.add_sprint(self.conn, self.project, name)
        with self.conn:
            self.conn.execute(
                "UPDATE sprints SET status = 'closed', started = ?, closed = ?"
                " WHERE project = ? AND name = ?",
                (_ts(start), _ts(end), self.project, name))

    def ev(self, task, kind, data, minute):
        tid = db.get_task(self.conn, self.project, task)["id"] if task else None
        with self.conn:
            self.conn.execute(
                "INSERT INTO events (ts, project, task_id, kind, data) VALUES"
                " (?, ?, ?, ?, ?)", (_ts(minute), self.project, tid, kind,
                                     json.dumps(data)))

    def task(self, slug, sprint, created, moves=(), runs=(), priority="P1",
             labels=(), squad=None, status=None):
        """moves: [(minute, from, to)]; runs: [(start, finish, model,
        outcome)]; the task ends in the last move's status."""
        db.add_task(self.conn, self.project, slug, slug.title(),
                    priority=priority, labels=list(labels))
        t = db.get_task(self.conn, self.project, slug)
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE task_id = ?",
                              (t["id"],))
            self.conn.execute(
                "UPDATE tasks SET sprint = ?, squad = ?, created = ?,"
                " status = ? WHERE id = ?",
                (sprint, squad, _ts(created),
                 status or (moves[-1][2] if moves else "backlog"), t["id"]))
        for minute, a, b in moves:
            self.ev(slug, "status", {"from": a, "to": b}, minute)
        for n, (start, finish, model, outcome) in enumerate(runs, 1):
            self.ev(slug, "run_start", {"run": n, "model": model}, start)
            if finish is not None:
                self.ev(slug, "run_finish", {"run": n, "outcome": outcome},
                        finish)


def done_moves(start, end, review=None):
    m = [(start, "backlog", "in_progress")]
    if review is not None:
        m.append((review, "in_progress", "review"))
        m.append((end, "review", "done"))
    else:
        m.append((end, "in_progress", "done"))
    return m


class DBTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        env = mock.patch.dict(os.environ, {"PM_DB": os.path.join(tmp, "pm.db"),
                                           "PM_HOME": tmp})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        self.f = Fixture(self.conn)


class TestSpread(unittest.TestCase):
    def test_empty_and_small_n(self):
        self.assertEqual(insights.spread([]), {"n": 0, "min": None, "q1": None,
                                               "median": None, "q3": None,
                                               "max": None})
        s = insights.spread([30, None, 10])
        self.assertEqual((s["n"], s["min"], s["median"], s["max"]),
                         (2, 10, 20, 30))
        # Quartiles need QUARTILES_MIN values.
        self.assertIsNone(insights.spread([1, 2, 3])["q1"])

    def test_median_resists_one_stuck_task(self):
        s = insights.spread([10, 12, 14, 16, 10000])
        self.assertEqual(s["median"], 14)
        self.assertEqual((s["q1"], s["q3"]), (12, 16))
        self.assertEqual(insights.spread([1, 2, 3, 4])["median"], 2.5)

    def test_ratio(self):
        self.assertIsNone(insights.ratio(1, 0))
        self.assertEqual(insights.ratio(1, 3), 0.3333)


class TestInsights(DBTestCase):
    def setUp(self):
        super().setUp()
        f = self.f
        f.sprint("S1", 0, 100)
        f.sprint("S2", 100, 200)
        f.sprint("S3", 200, 300)
        db.add_sprint(self.conn, "p", "S4")  # planned: never in scope
        # S1: a first-pass task, a reworked one, an imported one (no events).
        f.task("a", "S1", 0, done_moves(10, 30), [(10, 30, "opus", "ok")],
               priority="P0", labels=["bug"])
        f.task("b", "S1", 0, done_moves(5, 65, review=40),
               [(5, 20, "sonnet", "failed"), (21, 60, "opus", "ok")],
               labels=["board", "feature"], squad="design")
        f.task("imp", "S1", 0, status="done")
        # S2: three done, one carried over then dropped (still backlog).
        for i, (s, e) in enumerate(((110, 120), (110, 130), (110, 150))):
            f.task("c%d" % i, "S2", 100, done_moves(s, e),
                   [(s, e, "opus", "ok")], priority="P2", labels=["feature"])
        f.task("open", "S2", 100, [(105, "backlog", "in_progress")],
               [(105, None, "opus", None)])
        # S3: a duplicate (left out) and a QA bug.
        f.task("dup", "S3", 200, done_moves(210, 220), [(210, 220, "opus", "ok")])
        f.task("orig", "S3", 200, done_moves(205, 280), [(205, 280, "opus", "abandoned")])
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET status = 'in_progress' WHERE slug = 'orig'")
        relations.relate(self.conn, "p", "dup", "duplicate", "orig",
                         force=True)
        with self.conn:
            self.conn.execute(
                "UPDATE tasks SET status = 'done' WHERE slug = 'orig'")
        f.task("qbug", "S3", 230, done_moves(240, 260), [(240, 260, "opus", "ok")],
               labels=["qa", "bug"])
        self.d = insights.insights(self.conn, "p")
        self.by = {s["name"]: s for s in self.d["sprints"]}

    def test_scope_is_closed_sprints_oldest_first(self):
        self.assertEqual(self.d["scope"], {"mode": "closed", "last": None,
                                           "sprints": ["S1", "S2", "S3"]})
        last = insights.insights(self.conn, "p", last=2)
        self.assertEqual(last["scope"]["sprints"], ["S2", "S3"])
        one = insights.insights(self.conn, "p", sprint="S4")
        self.assertEqual(one["scope"]["sprints"], ["S4"])
        with self.assertRaises(KeyError):
            insights.insights(self.conn, "p", sprint="nope")
        with self.assertRaises(ValueError):
            insights.insights(self.conn, "p", last=0)
        with self.assertRaises(ValueError):
            insights.insights(self.conn, "p", by="colour")

    def test_sprint_numbers(self):
        s1 = self.by["S1"]
        self.assertEqual((s1["done"], s1["tasks"]), (3, 3))
        self.assertEqual(s1["done_by_priority"], {"P0": 1, "P1": 2, "P2": 0})
        # Imported "imp" has no cycle time; a: 20 min, b: 60 min.
        self.assertEqual((s1["cycle"]["n"], s1["cycle"]["min"],
                          s1["cycle"]["max"]), (2, 1200, 3600))
        self.assertEqual(s1["first_pass"], {"n": 2, "ok": 1, "rate": 0.5})
        self.assertEqual((s1["rework_tasks"], s1["rework_runs"]), (1, 1))
        self.assertEqual(s1["runs"]["failed"], 1)
        self.assertEqual(self.by["S1"]["span_seconds"], 6000)
        s2 = self.by["S2"]
        self.assertEqual((s2["done"], s2["tasks"]), (3, 4))
        self.assertEqual(s2["cycle"]["median"], 1200)
        self.assertEqual(s2["runs"]["open"], 1)

    def test_duplicates_left_out_archived_counted(self):
        s3 = self.by["S3"]
        self.assertEqual(s3["duplicates"], 1)
        self.assertEqual(s3["done"], 2)  # orig and qbug, not dup
        self.assertNotIn("dup", [t["slug"] for t in self.d["slowest"]])
        # Every task here is done long ago: archived, and still counted.
        self.assertEqual(self.d["totals"]["done"], 8)

    def test_qa_bugs(self):
        qa = self.by["S3"]["qa"]
        self.assertEqual((qa["filed"], qa["fixed"]), (1, 1))
        self.assertEqual(qa["fix"]["median"], 30 * 60)  # filed 230, done 260
        self.assertEqual(self.by["S1"]["qa"]["filed"], 0)

    def test_models_count_each_run_under_its_model(self):
        m = {x["model"]: x for x in self.d["models"]}
        self.assertEqual((m["sonnet"]["runs"], m["sonnet"]["failed"]), (1, 1))
        self.assertEqual(m["opus"]["abandoned"], 1)
        self.assertEqual(m["opus"]["open"], 1)
        self.assertNotIn("(unknown)", m)

    def test_groupings(self):
        g = {b: {x["key"]: x for x in self.d["groups"][b]}
             for b in insights.GROUPINGS}
        # Labels overlap: b counts under board and feature.
        self.assertEqual(g["label"]["feature"]["tasks"], 4)
        self.assertEqual(g["label"]["board"]["tasks"], 1)
        self.assertIn("(no label)", g["label"])
        # Template: most labels wins (board-feature over feature).
        self.assertEqual(g["template"]["board-feature"]["tasks"], 1)
        self.assertEqual(g["template"]["feature"]["tasks"], 3)
        self.assertEqual(g["template"]["bug"]["tasks"], 2)  # a, qbug
        # Model of the first run: b's rework is charged to sonnet.
        self.assertEqual(g["model"]["sonnet"]["rework_rate"], 1.0)
        self.assertIn("(no run)", g["model"])
        self.assertEqual(g["squad"]["design"]["tasks"], 1)
        self.assertIn("(supervisor)", g["squad"])
        self.assertEqual(g["priority"]["P2"]["done"], 3)

    def test_phases_of_the_slowest(self):
        slow = {t["slug"]: t for t in self.d["slowest"]}
        self.assertEqual(slow["b"]["phases"], {"queue": 300, "in_progress": 2100,
                                               "review": 1500, "blocked": 0})
        self.assertEqual(self.d["slowest"][0]["slug"], "orig")

    def test_cli_by(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["--project", "p", "stats", "--by", "template", "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(list(data["groups"]), ["template"])
        self.assertEqual(data["scope"]["mode"], "closed")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["--project", "p", "stats", "--by", "label", "--last",
                      "1"])
        text = out.getvalue()
        self.assertIn("stats for p by label (the last 1 closed sprints: 1)",
                      text)
        self.assertIn("median cycle (min-max)", text)
        self.assertIn("counts under each of its labels", text)
        for argv in (["--last", "2"], ["--by", "label", "--burnup"],
                     ["--by", "label", "--sprint", "S1", "--last", "1"]):
            err = io.StringIO()
            with self.subTest(argv=argv), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["--project", "p", "stats"] + argv),
                                 2)
                self.assertIn("pm: error:", err.getvalue())


class TestSquadCost(unittest.TestCase):
    def ev(self, ts, squad, session, cost, kind="squad_exit"):
        return {"ts": ts, "kind": kind, "data": {"squad": squad,
                                                 "session": session,
                                                 "cost_usd": cost}}

    def test_cumulative_sessions(self):
        evs = [self.ev("1", "qa", "s1", 2.0), self.ev("2", "qa", "s1", 5.5),
               self.ev("3", "ui", "u1", 1.0, "squad_stop"),
               self.ev("4", "ui", "u2", 3.0), self.ev("5", "qa", "s1", None)]
        rows = insights.squad_cost(evs)
        self.assertEqual(rows, [
            {"squad": "qa", "cost_usd": 5.5, "sessions": 1, "stops": 2},
            {"squad": "ui", "cost_usd": 4.0, "sessions": 2, "stops": 2}])
        # In a window, a stop adds only what the session grew by since the
        # one before.
        self.assertEqual(insights.squad_cost(evs, "2", "3")[0],
                         {"squad": "qa", "cost_usd": 3.5, "sessions": 1,
                          "stops": 1})




if __name__ == "__main__":
    unittest.main()
