"""``pm stats`` reads only what it needs (stats-without-decoding-every-event):
the numbers are exactly those of the reads it replaced
(tests/stats_reference.py: every task, every status and run event
decoded in Python), on a board with every case stats handles; and
``/api/stats`` reuses a payload only while the project has no new event."""

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

from pmtool import db, relations, runs, server, squads, stats
from pmtool.routes import stats as stats_route
from tests import stats_reference

P = "p"


def _ev(conn, project, task, kind, data, ts=None):
    """An event written as is: ``data`` is stored text, not encoded."""
    conn.execute("INSERT INTO events (ts, project, task_id, kind, data)"
                 " VALUES (?, ?, ?, ?, ?)",
                 (ts or db.now(), project, db.task_id(project, task)
                  if task else None, kind, data))


def seed(conn):
    """A project with every case stats handles, and an empty one."""
    db.upsert_project(conn, P, goal="g")
    db.upsert_project(conn, "empty")
    db.upsert_project(conn, "other")
    for s in ("S1", "S2", "S3"):
        db.add_sprint(conn, P, s, goal="goal " + s)
    db.start_sprint(conn, P, "S1")
    squads.add_squad(conn, P, "api")
    add = lambda slug, **kw: db.add_task(conn, P, slug, slug.title(), **kw)
    # Cycle time: in_progress -> done, with dated moves.
    add("plain", sprint="S1", squad="api", priority="P0")
    _ev(conn, P, "plain", "status", json.dumps(
        {"from": "backlog", "to": "in_progress"}), "2026-01-01T10:00:00Z")
    _ev(conn, P, "plain", "status", json.dumps(
        {"from": "in_progress", "to": "done"}), "2026-01-01T12:30:00Z")
    conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?",
                 (db.task_id(P, "plain"),))
    # Rework: three runs, one failed, then ok; done through update_task.
    add("rework", sprint="S1", squad="api")
    db.update_task(conn, P, "rework", status="in_progress")
    for outcome in ("failed", "abandoned", "ok"):
        runs.start_run(conn, P, "rework", model="m")
        runs.finish_run(conn, P, "rework", outcome, archive=False)
    db.update_task(conn, P, "rework", status="done")
    # Reopened: done, back to in_progress, done again (first start, last
    # done count), plus a start after the last done.
    add("reopened", sprint="S1")
    for to, ts in (("in_progress", "2026-01-02T08:00:00Z"),
                   ("done", "2026-01-02T09:00:00Z"),
                   ("in_progress", "2026-01-03T08:00:00Z"),
                   ("done", "2026-01-04T08:00:00Z"),
                   ("review", "2026-01-04T09:00:00Z"),
                   ("done", "2026-01-05T08:00:00Z")):
        _ev(conn, P, "reopened", "status", json.dumps({"to": to}), ts)
    conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?",
                 (db.task_id(P, "reopened"),))
    # Done before it started (no cycle), and done with no start.
    add("backwards", sprint="S2")
    _ev(conn, P, "backwards", "status", '{"to": "done"}',
        "2026-01-02T08:00:00Z")
    _ev(conn, P, "backwards", "status", '{"to": "in_progress"}',
        "2026-01-03T08:00:00Z")
    add("nostart", sprint="S2")
    db.update_task(conn, P, "nostart", status="done")
    # Moved between sprints, with an open run.
    add("moved", sprint="S1")
    db.update_task(conn, P, "moved", sprint="S2")
    db.update_task(conn, P, "moved", sprint="S3")
    db.update_task(conn, P, "moved", status="in_progress")
    runs.start_run(conn, P, "moved", model="m")
    # Duplicates: one closed as a duplicate, one reopened after.
    add("orig", sprint="S2")
    add("dup", sprint="S2")
    db.update_task(conn, P, "dup", status="in_progress")
    relations.relate(conn, P, "dup", "duplicate", "orig")
    add("dup2", sprint="S2")
    relations.relate(conn, P, "dup2", "duplicate", "orig")
    db.update_task(conn, P, "dup2", status="in_progress")
    relations.relate(conn, P, "orig", "related", "plain")
    # Archived: done long ago.
    add("old", sprint="S3")
    _ev(conn, P, "old", "status", '{"to": "in_progress"}',
        "2025-01-01T08:00:00Z")
    _ev(conn, P, "old", "status", '{"to": "done"}', "2025-01-09T08:00:00Z")
    conn.execute("UPDATE tasks SET status = 'done', updated = ? WHERE id = ?",
                 ("2025-01-09T08:00:00Z", db.task_id(P, "old")))
    # Unscheduled, and a task with no events at all.
    add("loose")
    runs.start_run(conn, P, "loose", model="m")
    runs.finish_run(conn, P, "loose", "ok", archive=False)
    add("silent", sprint="S3")
    conn.execute("DELETE FROM events WHERE task_id = ?",
                 (db.task_id(P, "silent"),))
    # Odd event data: not JSON, not an object, null fields, numbered
    # finishes that match no run, a finish with no open run, a run
    # number of 0, a timestamp that doesn't parse.
    add("odd", sprint="S3")
    for kind, data in (("run_finish", '{"run": 1, "outcome": "ok"}'),
                       ("run_start", "{not json"),
                       ("run_start", '{"run": 0}'),
                       ("run_finish", '{"run": 7, "outcome": "failed"}'),
                       ("run_start", ""),
                       ("run_finish", '{"outcome": null}'),
                       ("run_transcript", '{"run": 1, "transcript": "x"}'),
                       ("run_start", '{"run": "2"}'),
                       ("run_finish", '{"run": "2", "outcome": "ok",'
                                      ' "seconds": 1.5}'),
                       ("status", "{not json"), ("status", "[]"),
                       ("status", '{"to": null}'),
                       ("status", '{"to": "in_progress"}')):
        _ev(conn, P, "odd", kind, data)
    _ev(conn, P, "odd", "status", '{"to": "done"}', "yesterday")
    conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?",
                 (db.task_id(P, "odd"),))
    # Another project's events in between, and a project event.
    db.add_task(conn, "other", "x", "X")
    runs.start_run(conn, "other", "x", model="m")
    _ev(conn, P, None, "note", "{}")
    conn.commit()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dbfile = os.path.join(tmp.name, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile,
                                           "PM_NO_PLUGINS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        seed(self.conn)


class SameNumbersTest(Case):
    SCOPES = (None, "*", "S1", "S2", "S3")

    def same(self):
        for project in (P, "empty", "other", "nope"):
            for sel in self.SCOPES if project == P else (None, "*"):
                with self.subTest(project=project, sprint=sel):
                    want = stats_reference.old_stats(self.conn, project, sel)
                    got = stats.stats(self.conn, project, sel)
                    self.assertEqual(json.dumps(got, sort_keys=True),
                                     json.dumps(want, sort_keys=True))
                    self.assertEqual(got, want)

    def test_identical_to_the_old_reads(self):
        self.same()

    def test_identical_either_way_of_reading_a_sprint(self):
        for n in (0, 10 ** 6):  # by kind over the project, task by task
            with self.subTest(probe_max=n), \
                    mock.patch.object(stats, "PROBE_MAX", n):
                self.same()

    def test_the_fixture_covers_every_case(self):
        data = stats.stats(self.conn, P, "*")
        by = {t["slug"]: t for t in data["tasks"]}
        self.assertEqual(by["plain"]["cycle_seconds"], 9000)
        self.assertEqual(by["reopened"]["cycle_seconds"], 3 * 86400)
        self.assertIsNone(by["backwards"]["cycle_seconds"])
        self.assertIsNone(by["odd"]["cycle_seconds"])
        self.assertEqual((by["rework"]["runs"], by["rework"]["rework"],
                          by["rework"]["outcomes"]),
                         (3, 2, {"ok": 1, "failed": 1, "abandoned": 1}))
        self.assertTrue(by["moved"]["open_run"])
        self.assertEqual(by["moved"]["sprint"], "S3")
        self.assertTrue(by["dup"]["duplicate"])
        self.assertFalse(by["dup2"]["duplicate"])
        self.assertEqual(data["totals"]["duplicates"], 1)
        self.assertEqual(by["silent"]["runs"], 0)
        self.assertIn(None, [g["name"] for g in data["sprints"]])
        self.assertEqual(stats.stats(self.conn, "empty", "*")["tasks"], [])
        from pmtool import archive
        self.assertIn(db.task_id(P, "old"), archive.archived_ids(
            self.conn, db.list_tasks(self.conn, P)))
        self.assertGreater(by["odd"]["runs"], 1)

    def test_fewer_statements_and_no_event_decoded(self):
        def measure(fn):
            seen, loads = [], [0]
            real = json.loads

            def counted(*a, **kw):
                loads[0] += 1
                return real(*a, **kw)
            self.conn.set_trace_callback(seen.append)
            try:
                with mock.patch.object(json, "loads", counted):
                    fn()
            finally:
                self.conn.set_trace_callback(None)
            return len(seen), loads[0]
        new = measure(lambda: stats.stats(self.conn, P, "*"))
        old = measure(lambda: stats_reference.old_stats(self.conn, P, "*"))
        events = self.conn.execute(
            "SELECT count(*) FROM events WHERE project = ? AND kind IN"
            " ('status', 'run_start', 'run_finish')", (P,)).fetchone()[0]
        self.assertGreaterEqual(old[1], events)
        # Only the sprints' own fields are decoded (db.list_sprints).
        self.assertLessEqual(new[1], 3 * len(db.list_sprints(self.conn, P)))
        self.assertLessEqual(new[0], old[0])


class CacheTest(Case):
    def setUp(self):
        super().setUp()
        self.srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        self.srv.quiet = True
        th = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(),
                                 th.join(5)))
        self.calls = 0
        real = stats.stats

        def counted(*a, **kw):
            self.calls += 1
            return real(*a, **kw)
        patch = mock.patch.object(stats, "stats", counted)
        patch.start()
        self.addCleanup(patch.stop)

    def get(self, q):
        url = "http://127.0.0.1:%d/api/stats?%s" % (self.srv.port, q)
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read())

    def fresh(self, sel):
        c = db.connect(self.dbfile)
        try:
            return json.loads(json.dumps(stats_reference.old_stats(
                c, P, sel), default=str))
        finally:
            c.close()

    def test_reused_until_the_project_has_a_new_event(self):
        first = self.get("project=p&sprint=all")
        self.assertEqual(first, self.fresh("*"))
        self.assertEqual(self.get("project=p&sprint=all"), first)
        self.assertEqual(self.calls, 1)
        # Another project's write changes nothing here.
        runs.finish_run(self.conn, "other", "x", "ok", archive=False)
        self.assertEqual(self.get("project=p&sprint=all"), first)
        self.assertEqual(self.calls, 1)
        db.update_task(self.conn, P, "moved", status="done")
        after = self.get("project=p&sprint=all")
        self.assertEqual(self.calls, 2)
        self.assertEqual(after, self.fresh("*"))
        self.assertNotEqual(after["totals"], first["totals"])

    def test_each_scope_has_its_own_entry_and_the_cache_is_bounded(self):
        self.assertEqual(self.get("project=p")["scope"], "S1")
        self.assertEqual(self.get("project=p&sprint=S2")["scope"], "S2")
        self.assertEqual(self.get("project=p")["scope"], "S1")
        self.assertEqual(self.calls, 2)
        db.close_sprint(self.conn, P, "S1")
        db.start_sprint(self.conn, P, "S2")  # the default scope moves
        self.assertEqual(self.get("project=p")["scope"], "S2")
        with mock.patch.object(stats_route, "CACHE_SIZE", 2):
            for s in ("S1", "S2", "S3", "all"):
                self.get("project=p&sprint=" + s)
            self.assertEqual(len(self.srv._stats_cache), 2)


if __name__ == "__main__":
    unittest.main()
