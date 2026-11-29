"""Insights: ``pmtool/insights.py`` (the maths, groupings, small-n rules,
duplicates and archived tasks), ``pm stats --by``, ``GET /api/insights``,
the /insights page's wiring and, in Node, the chart geometry helpers
(``static/insights-geom.js``)."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, insights, relations
from tests import board_files
from tests.test_server import ServerTestCase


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


class TestRoute(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1")
        db.update_task(conn, "alpha", "api", sprint="S1")
        db.start_sprint(conn, "alpha", "S1")
        db.update_task(conn, "alpha", "api", status="in_progress")
        db.update_task(conn, "alpha", "api", status="done")
        db.close_sprint(conn, "alpha", "S1", carry_to="")
        conn.close()

    def test_payload(self):
        d = self.get("/api/insights?project=alpha")
        self.assertEqual(d["scope"]["sprints"], ["S1"])
        self.assertEqual(set(d["groups"]), set(insights.GROUPINGS))
        self.assertEqual(d["sprints"][0]["done"], 1)
        self.assertEqual(d["chart_min"], 3)
        self.assertEqual(self.get("/api/insights?project=alpha&range=3"
                                  )["scope"]["last"], 3)
        self.assertEqual(self.get("/api/insights?project=beta")["sprints"], [])

    def test_errors(self):
        for q, status in (("", 400), ("?project=ghost", 404),
                          ("?project=alpha&range=7", 400),
                          ("?project=alpha&sprint=nope", 404)):
            with self.subTest(q=q):
                self.assertIn("error", self.get("/api/insights" + q,
                                                status=status))

    def test_page_is_served(self):
        resp, html = self.request("GET", "/insights?project=alpha")
        self.assertEqual(resp.status, 200)
        self.assertIn(b'id="nav-board"', html)


class TestStaticWiring(unittest.TestCase):
    def test_modules_and_styles(self):
        feats = board_files.features()
        self.assertEqual(feats["insights"][:2], ("insights.js", 540))
        src = board_files.read("insights.js")
        self.assertIn('pageRoute("insights", "/insights");', src)
        self.assertIn('goKey("n", "Insights"', src)
        self.assertIn('id: "go:insights"', src)
        self.assertIn('e.kind === "sprint_close"', src)
        for name in ("insights.js", "insights-view.js", "insights-charts.js",
                     "insights-geom.js"):
            text = board_files.read(name)
            self.assertNotRegex(text, r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML", name)
            self.assertLessEqual(len(text.splitlines()), 400, name)
        css = board_files.css()
        self.assertIn("html.view-insights", css)
        # The header link follows the rule for view links (nav-room.js),
        # with no width rule of its own (insights-link-same-rule).
        self.assertIn("#nav-insights", css)  # the phone's rules only
        self.assertIn('link.dataset.navFit = "end";', board_files.read("insights.js"))
        self.assertIn("/* contrast: p1 on card ui:", css)

    def test_no_other_go_key_uses_n(self):
        import re
        for name in board_files.MODULES:
            if name == "insights.js":
                continue
            self.assertIsNone(re.search(r'goKey\("n"', board_files.read(name)),
                              name)

    def test_every_chart_has_a_table_and_finding(self):
        view = board_files.read("insights-view.js")
        for chart in ("cycle", "done", "first-pass", "models", "slowest",
                      "qa", "squads"):
            block = view.split('id: "%s"' % chart, 1)[1][:2500]
            self.assertIn("finding:", block, chart)
            self.assertIn("table:", block, chart)


NODE = shutil.which("node")
RUN = r"""
import * as g from "./geom.mjs";
const out = {};
out.dur = [g.dur(null), g.dur(42), g.dur(61), g.dur(3600 * 2 + 840), g.dur(90000)];
out.short = [g.durShort(2460), g.durShort(7500), g.durShort(3600)];
out.pct = [g.pct(null), g.pct(0.954)];
out.ticksCount = g.ticks(62, 4);
out.ticksTime = g.ticks(8814, 4, true);
out.ticksZero = g.ticks(0, 4);
const y = g.yScale(100, 200, 10);
out.y = [y(0), y(50), y(100), y(-5)];
const b = g.bands(4, 400, 0.5);
out.bands = [b.step, b.band, b.x(0), b.mid(3)];
out.stack = g.stack([{key: "P0", value: 2}, {key: "P1", value: 0}, {key: "P2", value: 3}]);
out.forms = [g.spreadForm({n: 0}), g.spreadForm({n: 2, q1: null}),
             g.spreadForm({n: 3, q1: null}), g.spreadForm({n: 5, q1: 3})];
const sp = (name, n, med) => ({name, cycle: {n, median: med}, done: n,
  done_by_priority: {P0: 1, P1: 0, P2: 0}, first_pass: {n, ok: n - 1, rate: (n - 1) / n}, qa: {filed: 0}});
out.cycle = g.cycleFinding([sp("Sprint 1", 5, 2460), sp("Sprint 2", 2, 60), sp("Sprint 3", 4, 2220)]);
out.cycleFew = g.cycleFinding([sp("Sprint 1", 2, 60)]);
out.through = g.throughputFinding([sp("S1", 5, 1), sp("S2", 9, 1)]);
out.group = g.groupFinding([{key: "qa", done: 30, rework_rate: 0.1, rework_tasks: 3},
                            {key: "x", done: 2, rework_rate: 1, rework_tasks: 2}], "label");
out.squads = g.squadFinding([{squad: "qa", cost_usd: 119.278}, {squad: "ui", cost_usd: 1}]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        for name, text in (("geom.mjs", board_files.read("insights-geom.js")),
                           ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_formats(self):
        self.assertEqual(self.out["dur"], ["–", "42s", "1m 1s", "2h 14m",
                                           "1d 1h"])
        self.assertEqual(self.out["short"], ["41m", "2h 5m", "1h"])
        self.assertEqual(self.out["pct"], ["–", "95%"])

    def test_ticks_and_scales(self):
        self.assertEqual(self.out["ticksCount"],
                         {"top": 80, "step": 20, "ticks": [0, 20, 40, 60, 80]})
        t = self.out["ticksTime"]
        self.assertEqual((t["step"], t["top"]), (3600, 10800))
        self.assertEqual(self.out["ticksZero"]["ticks"], [0, 1])
        self.assertEqual(self.out["y"], [200, 105, 10, 200])
        self.assertEqual(self.out["bands"], [100, 50, 25, 350])
        self.assertEqual(self.out["stack"], [
            {"key": "P0", "from": 0, "to": 2, "value": 2},
            {"key": "P2", "from": 2, "to": 5, "value": 3}])

    def test_small_n_draws_dots_not_boxes(self):
        self.assertEqual(self.out["forms"], ["none", "dots", "dots", "box"])

    def test_findings_state_the_result_with_n(self):
        # Sprint 2 (n=2) is skipped: too few to compare.
        self.assertEqual(self.out["cycle"],
                         "Median cycle time held steady: 41m in Sprint 1, "
                         "37m in Sprint 3 (2 sprints with 3+ timed tasks).")
        self.assertIn("Too few", self.out["cycleFew"])
        self.assertEqual(self.out["through"],
                         "14 tasks done in 2 sprints; the most in S2 (9), 2 "
                         "of them P0.")
        # A group with fewer than 3 done tasks can't be "the worst".
        self.assertEqual(self.out["group"],
                         "Most rework: qa, 10% (3 of 30 done tasks).")
        self.assertEqual(self.out["squads"],
                         "$120.28 across 2 squads; the most: qa ($119.28).")


if __name__ == "__main__":
    unittest.main()
