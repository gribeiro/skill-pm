"""``pm stats``, the sprint retro and ``/api/squads?sprint=`` read in a
fixed number of statements (the pattern of tests/test_batch_reads.py):
runs come from one read of the project's run events
(``runs.runs_by_task``), and the squads rows look their sprint up once."""

import collections
import os
import re
import tempfile
import unittest
from unittest import mock

from pmtool import db, runs, squads, stats

_LIT = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b")


def norm(sql):
    return " ".join(_LIT.sub("?", sql).split())


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp.name, "pm.db"), "PM_NO_PLUGINS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)

    def board(self, project, n):
        c = self.conn
        db.upsert_project(c, project, goal="g")
        db.add_sprint(c, project, "S1")
        squads.add_squad(c, project, "api")
        for i in range(n):
            slug = "t%03d" % i
            db.add_task(c, project, slug, "Task %d" % i, sprint="S1",
                        squad="api" if i % 2 else None)
            for k in range(1 + i % 3):  # 1 to 3 runs: some rework
                runs.start_run(c, project, slug, model="m")
                runs.finish_run(c, project, slug, "ok" if k else "failed",
                                archive=False)
            if i % 4 == 0:
                db.update_task(c, project, slug, status="done")
        db.start_sprint(c, project, "S1")

    def statements(self, fn):
        seen = []
        self.conn.set_trace_callback(seen.append)
        try:
            out = fn()
        finally:
            self.conn.set_trace_callback(None)
        return out, seen


class StatsTest(Case):
    def test_fixed_number_of_statements(self):
        self.board("small", 20)
        self.board("big", 80)
        small, s_seen = self.statements(
            lambda: stats.stats(self.conn, "small", "*"))
        big, b_seen = self.statements(
            lambda: stats.stats(self.conn, "big", "*"))
        top = collections.Counter(norm(s) for s in b_seen).most_common(1)
        self.assertEqual(len(s_seen), len(b_seen), top)
        self.assertEqual(big["totals"]["runs"], sum(1 + i % 3
                                                    for i in range(80)))
        self.assertEqual(len(big["reworked"]), 80 - len(range(0, 80, 3)))

    def test_same_numbers_as_per_task_reads(self):
        self.board("p", 30)
        got = stats.stats(self.conn, "p", "*")
        sevents = stats._status_events(self.conn, "p")
        want = [stats.task_stats(self.conn, "p", t, sevents.get(t["id"], []))
                for t in db.list_tasks(self.conn, "p")]
        self.assertEqual(got["tasks"], want)
        self.assertEqual(runs.runs_by_task(self.conn, "p")[
            db.task_id("p", "t002")], runs.list_runs(self.conn, "p", "t002"))


class RetroTest(Case):
    def test_retro_reads_runs_once(self):
        self.board("p", 24)
        calls = collections.Counter()
        real_many, real_one = runs.runs_by_task, runs.list_runs

        def many(*a, **kw):
            calls["many"] += 1
            return real_many(*a, **kw)

        def one(*a, **kw):
            calls["one"] += 1
            return real_one(*a, **kw)
        with mock.patch.object(runs, "runs_by_task", many), \
                mock.patch.object(runs, "list_runs", one):
            out = db.close_sprint(self.conn, "p", "S1")
        self.assertEqual(calls, {"many": 1})
        retro = out["retro"] if "retro" in out else out
        self.assertIn("rework", str(retro))


class SquadsSprintTest(Case):
    def test_sprint_looked_up_once(self):
        self.board("p", 10)
        rows, seen = self.statements(
            lambda: squads.board_rows(self.conn, "p", "S1"))
        lookups = [s for s in seen if re.search(r"FROM sprints WHERE", s)]
        self.assertEqual(len(lookups), 1, lookups)
        self.assertEqual(sum(r["total"] for r in rows), 10)
        with self.assertRaises(KeyError):
            squads.board_rows(self.conn, "p", "nope")


if __name__ == "__main__":
    unittest.main()
