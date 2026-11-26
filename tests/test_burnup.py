"""pmtool.burnup: the sprint burn-up series, ``pm stats --burnup``."""

import json
from datetime import datetime, timedelta, timezone
from unittest import mock

from pmtool import burnup, db
from tests.test_cli import CLITestCase

T0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
E0 = int(T0.timestamp())


def iso(minutes):
    return (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class StepTest(CLITestCase):
    def test_step_follows_the_span(self):
        cases = [(0, 60), (59, 60), (48 * 60, 60), (48 * 60 + 1, 120),
                 (3 * 3600, 300), (8 * 3600, 600), (8 * 3600 + 1, 900), (2 * 86400, 3600),
                 (10 * 86400, 6 * 3600), (40 * 86400, 86400),
                 (400 * 86400, 14 * 86400), (5000 * 86400, 105 * 86400)]
        for span, step in cases:
            with self.subTest(span=span):
                self.assertEqual(burnup.pick_step(span), step)

    def test_points_are_capped_and_end_on_the_end(self):
        for span in (0, 1, 61, 3599, 3600, 7 * 3600 + 17, 3 * 86400 + 5,
                     365 * 86400, 5000 * 86400 + 3):
            with self.subTest(span=span):
                times, step = burnup.sample_times(E0, E0 + span)
                self.assertLessEqual(len(times), burnup.MAX_POINTS + 1)
                self.assertEqual((times[0], times[-1]), (E0, E0 + span))
                self.assertEqual(times, sorted(set(times)))
                gaps = {b - a for a, b in zip(times, times[1:-1])}
                self.assertLessEqual(gaps, {step})

    def test_unit(self):
        self.assertEqual([burnup.unit_of(s) for s in (60, 1800, 3600,
                                                      43200, 86400)],
                         ["minute", "minute", "hour", "hour", "day"])


class SeriesTest(CLITestCase):
    """series() on hand-made events: one sprint "S", 10:00 to 11:00."""

    def setUp(self):
        super().setUp()
        self.events = []

    def ev(self, minutes, tid, kind, **data):
        self.events.append({"id": len(self.events) + 1,
                            "ts": E0 + minutes * 60, "task_id": tid,
                            "kind": kind, "data": data})

    def add(self, minutes, slug, sprint="S"):
        self.ev(minutes, slug, "task_add", slug=slug, sprint=sprint)

    def move(self, minutes, slug, frm, to):
        self.ev(minutes, slug, "status", **{"from": frm, "to": to})

    def sprint(self, minutes, slug, old, new):
        self.ev(minutes, slug, "update",
                changes={"sprint": {"old": old, "new": new}})

    def at(self, tasks=(), end=60, **kw):
        points, step = burnup.series("S", E0, E0 + end * 60, self.events,
                                     list(tasks), **kw)
        return {p["t"]: (p["scope"], p["started"], p["completed"])
                for p in points}, step

    def test_scope_started_completed(self):
        self.add(-30, "a")                       # planned before the start
        self.add(-30, "b")
        self.move(5, "a", "backlog", "in_progress")
        self.move(20, "a", "in_progress", "done")
        self.add(30, "c")                        # added mid-sprint
        self.move(40, "b", "backlog", "done")    # straight to done
        pts, step = self.at()
        self.assertEqual(step, 120)
        self.assertEqual(pts[iso(0)], (2, 0, 0))
        self.assertEqual(pts[iso(10)], (2, 1, 0))
        self.assertEqual(pts[iso(20)], (2, 1, 1))   # an event at t counts
        self.assertEqual(pts[iso(30)], (3, 1, 1))
        self.assertEqual(pts[iso(60)], (3, 2, 2))

    def test_moved_out_deleted_and_moved_in(self):
        self.add(-5, "a")
        self.add(-5, "b")
        self.add(-5, "c", sprint="T")
        self.move(2, "a", "backlog", "in_progress")
        self.sprint(10, "a", "S", "T")             # moved out
        self.ev(20, "b", "task_delete", slug="b")  # deleted
        self.sprint(30, "c", "T", "S")             # moved in
        pts, _ = self.at()
        self.assertEqual(pts[iso(4)], (2, 1, 0))
        self.assertEqual(pts[iso(10)], (1, 0, 0))
        self.assertEqual(pts[iso(20)], (0, 0, 0))
        self.assertEqual(pts[iso(60)], (1, 0, 0))
        # A sprint change riding on a status event counts too.
        self.events.append({"id": 99, "ts": E0 + 50 * 60, "task_id": "a",
                            "kind": "status", "data": {
                                "from": "in_progress", "to": "done",
                                "changes": {"sprint": {"old": "T",
                                                       "new": "S"}}}})
        pts, _ = self.at()
        self.assertEqual(pts[iso(60)], (2, 1, 1))

    def test_reopened_task_drops_out_of_completed_not_started(self):
        self.add(-1, "a")
        self.move(5, "a", "backlog", "in_progress")
        self.move(10, "a", "in_progress", "done")
        self.move(20, "a", "done", "backlog")
        pts, _ = self.at()
        self.assertEqual(pts[iso(10)], (1, 1, 1))
        self.assertEqual(pts[iso(20)], (1, 1, 0))
        self.assertEqual(pts[iso(60)], (1, 1, 0))

    def test_skip_and_cutoff(self):
        self.add(-1, "a")
        self.add(-1, "b")
        self.move(10, "a", "backlog", "done")
        self.sprint(60, "b", "S", "T")     # the carry-over at close: id 4
        self.move(60, "a", "done", "backlog")  # after the close: id 5
        pts, _ = self.at(skip={4}, cutoff=4)
        self.assertEqual(pts[iso(60)], (2, 1, 1))
        pts, _ = self.at()
        self.assertEqual(pts[iso(60)], (1, 1, 0))

    def test_events_out_of_id_order_are_replayed_by_time(self):
        self.add(-1, "a")
        self.move(30, "a", "backlog", "in_progress")
        self.add(10, "b")                  # logged later, stamped earlier
        pts, _ = self.at()
        self.assertEqual(pts[iso(10)], (2, 0, 0))
        self.assertEqual(pts[iso(30)], (2, 1, 0))

    def test_tasks_without_events_keep_their_current_state(self):
        tasks = [{"id": "old", "sprint": "S", "status": "done"},
                 {"id": "other", "sprint": "T", "status": "done"},
                 {"id": "pre", "sprint": "S", "status": "in_progress"}]
        # "pre" was added before sprints existed: no sprint in task_add.
        self.events.append({"id": 1, "ts": E0 - 600, "task_id": "pre",
                            "kind": "task_add", "data": {"slug": "pre"}})
        self.move(30, "pre", "backlog", "in_progress")
        pts, _ = self.at(tasks)
        self.assertEqual(pts[iso(0)], (2, 1, 1))
        self.assertEqual(pts[iso(60)], (2, 2, 1))
        # Status history without its task_add: the first move's "from".
        self.events = []
        self.move(30, "x", "review", "done")
        pts, _ = self.at([{"id": "x", "sprint": "S", "status": "done"}])
        self.assertEqual(pts[iso(0)], (1, 1, 0))
        self.assertEqual(pts[iso(60)], (1, 1, 1))

    def test_empty_and_zero_span(self):
        pts, step = self.at(end=0)
        self.assertEqual(pts, {iso(0): (0, 0, 0)})
        self.assertEqual(step, 60)


class BurnupDBTest(CLITestCase):
    """burnup() over a real DB, with db.now() on a fake clock."""

    def setUp(self):
        super().setUp()
        self.minute = 0
        p = mock.patch("pmtool.db.now", lambda: iso(self.minute))
        p.start()
        self.addCleanup(p.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)

    def at(self, minute):
        self.minute = minute

    def seed(self):
        c, P = self.conn, "demo"
        db.upsert_project(c, P)
        for name in ("S1", "S2", "S3"):
            db.add_sprint(c, P, name)
        for s in "abc":
            db.add_task(c, P, s, s, sprint="S1")
        self.at(10)
        db.start_sprint(c, P, "S1")
        self.at(20)
        db.update_task(c, P, "a", status="in_progress")
        self.at(30)
        db.update_task(c, P, "a", status="done")
        db.update_task(c, P, "b", status="in_progress")
        self.at(40)
        db.add_task(c, P, "d", "d", sprint="S1")
        self.at(70)
        db.close_sprint(c, P, "S1", carry_to="S2")  # carries b, c and d
        db.start_sprint(c, P, "S2")
        self.at(80)
        db.update_task(c, P, "b", status="done")    # after S1's close

    def test_closed_sprint_keeps_carried_tasks_and_ignores_later_events(self):
        self.seed()
        data = burnup.burnup(self.conn, "demo", "S1", now=E0 + 999 * 60)
        self.assertEqual((data["start"], data["end"]), (iso(10), iso(70)))
        self.assertEqual((data["step_seconds"], data["unit"]), (120, "minute"))
        self.assertEqual(data["totals"],
                         {"scope": 4, "started": 2, "completed": 1})
        self.assertEqual(data["points"][0], {"t": iso(10), "scope": 3,
                                             "started": 0, "completed": 0})
        self.assertEqual(data["ideal"], [{"t": iso(10), "completed": 0},
                                         {"t": iso(70), "completed": 4}])
        self.assertEqual(len(data["points"]), 31)

    def test_active_sprint_runs_to_now(self):
        self.seed()
        data = burnup.burnup(self.conn, "demo", now=E0 + 100 * 60)
        self.assertEqual((data["sprint"], data["status"]), ("S2", "active"))
        self.assertEqual((data["start"], data["end"]), (iso(70), iso(100)))
        self.assertIsNone(data["ideal"])
        self.assertEqual(data["points"][0]["scope"], 3)
        self.assertEqual(data["totals"],
                         {"scope": 3, "started": 1, "completed": 1})

    def test_selectors(self):
        self.seed()
        planned = burnup.burnup(self.conn, "demo", "S3")
        self.assertEqual((planned["points"], planned["start"]), ([], None))
        self.assertIn("not started", burnup.fmt_text(planned))
        with self.assertRaises(ValueError):
            burnup.burnup(self.conn, "demo", "*")
        with self.assertRaises(KeyError):
            burnup.burnup(self.conn, "demo", "nope")
        with self.assertRaises(KeyError):
            burnup.burnup(self.conn, "ghost")
        db.close_sprint(self.conn, "demo", "S2")
        with self.assertRaisesRegex(ValueError, "no active sprint"):
            burnup.burnup(self.conn, "demo")

    def test_cli(self):
        self.seed()
        data = self.j("-p", "demo", "stats", "--burnup", "--sprint", "S1")
        self.assertEqual(data, json.loads(json.dumps(
            burnup.burnup(self.conn, "demo", "S1"))))
        out = self.ok("-p", "demo", "stats", "--burnup", "--sprint", "S1")
        lines = out.splitlines()
        self.assertEqual(lines[0],
                         "burn-up for demo / S1 (closed, 2-minute steps)")
        self.assertEqual(lines[1].split(),
                         ["time", "scope", "started", "completed"])
        self.assertEqual(lines[2].split(), ["2026-01-05", "10:10:00",
                                            "3", "0", "0"])
        self.assertEqual(lines[-1].split(), ["2026-01-05", "11:10:00",
                                             "4", "2", "1"])
        _, err = self.pm_fail("-p", "demo", "stats", "--burnup",
                              "--sprint", "all")
        self.assertIn("per sprint", err)
