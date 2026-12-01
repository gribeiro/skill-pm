"""The board reads run details in one request per 200 tasks, not one per
task (task large-board-per-task-requests; pmtool/routes/task_runs.py,
static/runs.js).

On a large board, after each /api/stats refresh, runs.js asked
/api/tasks/<project>/<slug> for every task with an open or a failed run
whose counts changed (71 requests on first load of a 300-task board with
40 such runs; 1,363 on the 5,000-task synthetic board). Now it asks
/api/runs/<project>?slugs=..., which answers the same lists in a fixed
number of SQL statements. Also: runs._pair no longer crashes on run data
that is JSON but not an object.
"""

import json
import re
import urllib.parse

from pmtool import db, runs
from pmtool.routes import task_runs
from tests import board_files
from tests.test_server import ServerTestCase


class TaskRunsRouteTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        for i in range(6):
            db.add_task(conn, "alpha", "t%d" % i, "Task %d" % i)
        runs.start_run(conn, "alpha", "t0", model="opus")         # open
        runs.start_run(conn, "alpha", "t1", model="opus")
        runs.finish_run(conn, "alpha", "t1", "failed")            # failed
        runs.start_run(conn, "alpha", "t1", model="opus")         # rework
        runs.start_run(conn, "alpha", "t2", model="opus")
        runs.finish_run(conn, "alpha", "t2", "ok")
        runs.start_run(conn, "alpha", "t2", model="opus")
        runs.finish_run(conn, "alpha", "t2", "failed")
        runs.start_run(conn, "beta", "docs", model="opus")
        conn.commit()
        self.conn = conn

    def ask(self, project, slugs, status=200):
        return self.get("/api/runs/%s?slugs=%s" % (
            project, ",".join(urllib.parse.quote(s) for s in slugs)),
            status=status)

    def test_the_same_runs_as_the_task_route(self):
        slugs = ["t0", "t1", "t2", "t3", "api"]
        out = self.ask("alpha", slugs + ["nope", "t0"])
        self.assertEqual(out["project"], "alpha")
        self.assertEqual(sorted(out["runs"]), sorted(slugs))
        for slug in slugs:
            with self.subTest(slug=slug):
                full = self.get("/api/tasks/alpha/%s" % slug)["runs"]
                self.assertEqual(out["runs"][slug], [
                    {k: r[k] for k in task_runs.FIELDS} for r in full])
        self.assertEqual(out["runs"]["t3"], [])
        self.assertEqual([r["outcome"] for r in out["runs"]["t2"]],
                         ["ok", "failed"])
        self.assertIsNone(out["runs"]["t0"][0]["finished"])
        # Another project's task of the same name is not this one's.
        self.assertEqual(self.ask("beta", ["docs"])["runs"]["docs"][0]["run"],
                         1)

    def test_bad_asks(self):
        self.ask("alpha", [], status=400)
        self.ask("alpha", ["t%d" % i for i in range(task_runs.MAX_SLUGS
                                                      + 1)], status=400)
        self.ask("alpha", ["t%d" % i for i in range(task_runs.MAX_SLUGS)])
        self.ask("nope", ["t0"], status=404)

    def test_a_fixed_number_of_statements(self):
        from pmtool.routes import match

        def count(slugs):
            seen = []
            conn = db.connect()
            try:
                conn.set_trace_callback(seen.append)
                req = type("R", (), {})()
                req.conn, req.params = conn, {"project": "alpha"}
                req.query = {"slugs": ",".join(slugs)}
                match("GET", ["runs", "alpha"])[0].handler(req)
            finally:
                conn.close()
            return len(seen)

        self.assertEqual(count(["t0"]), count(["t%d" % i for i in range(6)]
                                              + ["api", "ui"]))


class TaskRunsPairTest(ServerTestCase):
    def test_run_data_that_is_json_but_not_an_object(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        t = db.get_task(conn, "alpha", "api")
        for data in ("[1, 2]", "7", '"text"', "null"):
            conn.execute("INSERT INTO events(ts, project, task_id, kind, data)"
                         " VALUES (?, 'alpha', ?, ?, ?)",
                         (db.now(), t["id"], runs.START, data))
        conn.commit()
        got = runs.list_runs(conn, "alpha", "api")
        self.assertEqual([r["run"] for r in got], [1, 2, 3, 4])
        self.assertEqual(runs.runs_by_task(conn, "alpha")[t["id"]], got)
        self.assertEqual(runs.runs_by_task(conn, "alpha", [t["id"]]),
                         {t["id"]: got})
        self.assertEqual(self.get("/api/runs/alpha?slugs=api")["runs"]["api"]
                         [3]["run"], 4)


class TaskRunsJsTest(ServerTestCase):
    def test_one_request_per_chunk_not_per_task(self):
        js = board_files.read("runs.js")
        body = js[js.index("function fillDetails"):]
        body = body[:body.index("\n}\n")]
        self.assertNotIn("/api/tasks/", body)
        self.assertIn('"/api/runs/"', body)
        chunk = int(re.search(r"var CHUNK = (\d+);", js).group(1))
        self.assertEqual(chunk, task_runs.MAX_SLUGS)
        # The route answers with what info() reads.
        for field in task_runs.FIELDS:
            self.assertIn("." + field, js)
        self.assertEqual(json.loads(json.dumps(task_runs.FIELDS)),
                         ["run", "started", "finished", "outcome"])
