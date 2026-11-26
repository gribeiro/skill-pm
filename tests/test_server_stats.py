"""``/api/stats``, runs in ``/api/tasks/<p>/<s>`` and sprint order/retro."""

import json
import unittest

from pmtool import db, runs, stats
from tests.test_server import ServerTestCase


class TestStatsEndpoint(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1", goal="core")
        db.add_sprint(conn, "alpha", "S2", goal="polish")
        db.start_sprint(conn, "alpha", "S1")
        db.update_task(conn, "alpha", "api", sprint="S1")
        db.update_task(conn, "alpha", "ui", sprint="S2")
        db.update_task(conn, "alpha", "api", status="in_progress")
        runs.start_run(conn, "alpha", "api", model="opus")
        runs.finish_run(conn, "alpha", "api", "failed", "tests red")
        runs.start_run(conn, "alpha", "api", model="opus")
        conn.close()

    def expected(self, sel):
        conn = db.connect()
        try:
            # Round-trip through JSON like the server does.
            return json.loads(json.dumps(stats.stats(conn, "alpha", sel),
                                         default=str))
        finally:
            conn.close()

    def test_default_is_active_sprint(self):
        for q in ("", "&sprint=", "&sprint=%20"):
            data = self.get("/api/stats?project=alpha" + q)
            self.assertEqual(data, self.expected(None))
            self.assertEqual(data["scope"], "S1")
            self.assertEqual([t["slug"] for t in data["tasks"]], ["api"])
        t = data["tasks"][0]
        self.assertEqual((t["runs"], t["rework"], t["open_run"],
                          t["finished_runs"]), (2, 1, True, 1))
        self.assertEqual(t["outcomes"]["failed"], 1)

    def test_named_sprint(self):
        data = self.get("/api/stats?project=alpha&sprint=S2")
        self.assertEqual(data, self.expected("S2"))
        self.assertEqual(data["scope"], "S2")
        self.assertEqual([t["slug"] for t in data["tasks"]], ["ui"])
        # Whitespace is normalised like `pm stats --sprint`.
        self.assertEqual(self.get("/api/stats?project=alpha&sprint=%20S2"),
                         data)

    def test_all_sprints(self):
        for word in ("all", "ALL", "*"):
            data = self.get("/api/stats?project=alpha&sprint=" + word)
            self.assertEqual(data, self.expected("*"))
            self.assertEqual(data["scope"], "all")
        self.assertEqual(sorted(t["slug"] for t in data["tasks"]),
                         ["api", "ui"])
        self.assertEqual([g["name"] for g in data["sprints"]], ["S1", "S2"])

    def test_errors(self):
        self.assertIn("project", self.error("GET", "/api/stats", 400))
        self.error("GET", "/api/stats?project=", 400)
        self.error("GET", "/api/stats?project=nope", 404)
        self.error("GET", "/api/stats?project=nope&sprint=all", 404)
        self.assertIn("no sprint",
                      self.error("GET", "/api/stats?project=alpha&sprint=S9",
                                 404))
        self.error("GET", "/api/stats/alpha", 404)
        self.error("POST", "/api/stats?project=alpha", 405,
                   body={"status": "done"})

    def test_project_without_sprints(self):
        data = self.get("/api/stats?project=beta")
        self.assertEqual(data["scope"], "all")
        self.assertEqual([t["slug"] for t in data["tasks"]], ["docs"])


class TestTaskRuns(ServerTestCase):
    def test_runs_and_summary(self):
        data = self.get("/api/tasks/alpha/api")
        self.assertEqual(data["runs"], [])
        self.assertEqual(data["run_summary"], {"runs": 0, "rework": 0,
                                               "open": False,
                                               "total_seconds": 0})
        conn = db.connect()
        runs.start_run(conn, "alpha", "api", model="opus", note="first")
        runs.finish_run(conn, "alpha", "api", "ok", "looks good")
        runs.start_run(conn, "alpha", "api", model="sonnet")
        conn.close()
        data = self.get("/api/tasks/alpha/api")
        self.assertEqual(data["task"]["slug"], "api")
        first, second = data["runs"]
        self.assertEqual((first["run"], first["outcome"], first["verdict"],
                          first["model"], first["note"]),
                         (1, "ok", "looks good", "opus", "first"))
        self.assertIsNotNone(first["finished"])
        self.assertIsInstance(first["seconds"], int)
        self.assertEqual((second["run"], second["finished"],
                          second["outcome"], second["seconds"],
                          second["model"]), (2, None, None, None, "sonnet"))
        summary = data["run_summary"]
        self.assertEqual((summary["runs"], summary["rework"],
                          summary["open"]), (2, 1, True))
        self.assertEqual(summary["total_seconds"], first["seconds"])
        # Run events still show up in the raw events list.
        self.assertIn("run_start", [e["kind"] for e in data["events"]])


class TestSprintOrderAndRetro(ServerTestCase):
    def test_order_and_retro(self):
        conn = db.connect()
        for name in ("Old", "Older", "Now", "Later", "Next"):
            db.add_sprint(conn, "alpha", name)
        # Positions: Old 1, Older 2, Now 3, Later 4, Next 5; make Next
        # come before Later in planning order.
        conn.execute("UPDATE sprints SET position = 10 WHERE name = 'Later'")
        conn.commit()
        db.start_sprint(conn, "alpha", "Older")
        db.close_sprint(conn, "alpha", "Older")
        db.start_sprint(conn, "alpha", "Old")
        db.close_sprint(conn, "alpha", "Old")
        # Same-second closes would tie; pin distinct timestamps.
        conn.execute("UPDATE sprints SET closed = '2026-01-01T00:00:00Z'"
                     " WHERE name = 'Older'")
        conn.execute("UPDATE sprints SET closed = '2026-02-01T00:00:00Z'"
                     " WHERE name = 'Old'")
        conn.commit()
        db.start_sprint(conn, "alpha", "Now")
        db.add_sprint(conn, "beta", "B1")
        conn.close()

        data = self.get("/api/sprints?project=alpha")
        self.assertEqual([(s["name"], s["status"]) for s in data["sprints"]],
                         [("Now", "active"), ("Next", "planned"),
                          ("Later", "planned"), ("Old", "closed"),
                          ("Older", "closed")])
        by_name = {s["name"]: s for s in data["sprints"]}
        for name in ("Old", "Older"):
            retro = by_name[name]["retro"]
            self.assertIsInstance(retro, dict)
            self.assertEqual(retro["sprint"], name)
        for name in ("Now", "Next", "Later"):
            self.assertEqual(by_name[name]["retro"], {})

        everything = self.get("/api/sprints")["sprints"]
        self.assertEqual([s["project"] for s in everything],
                         ["alpha"] * 5 + ["beta"])

    def test_invalid_retro_falls_back(self):
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1")
        db.add_sprint(conn, "alpha", "S2")
        db.add_sprint(conn, "alpha", "S3")
        conn.execute("UPDATE sprints SET retro = 'not json' WHERE name='S1'")
        conn.execute("UPDATE sprints SET retro = '' WHERE name = 'S2'")
        conn.execute("UPDATE sprints SET retro = '[1]' WHERE name = 'S3'")
        conn.commit()
        conn.close()
        data = self.get("/api/sprints?project=alpha")
        self.assertEqual([s["retro"] for s in data["sprints"]], [{}, {}, {}])


if __name__ == "__main__":
    unittest.main()
