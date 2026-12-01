"""Squad views of the local board: /api/squads, /api/tasks?squad=, and the
/squads and /squad/<name> page routes."""

import unittest
import urllib.parse

from pmtool import db, squads
from tests.test_server import ServerTestCase

SUP = urllib.parse.quote(squads.SUPERVISOR)


class SquadServerTestCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        # alpha: api, ui (from ServerTestCase); split into two squads.
        conn = db.connect()
        squads.add_squad(conn, "alpha", "front", goal="the UI",
                         scope=["web/**"])
        squads.add_squad(conn, "alpha", "back", goal="the API",
                         scope=["srv/**"])
        squads.update_squad(conn, "alpha", "front", status="running",
                            lead_pid=4242)
        db.add_task(conn, "alpha", "css", "Style it", squad="front")
        db.add_task(conn, "alpha", "db", "Schema", squad="back")
        db.add_task(conn, "alpha", "ci", "CI")  # supervisor-level
        squads.assign(conn, "alpha", "ui", "front")
        squads.assign(conn, "alpha", "api", "back")
        db.update_task(conn, "alpha", "ui", status="in_progress",
                       owner="worker")
        db.update_task(conn, "alpha", "css", status="review", owner="you")
        db.update_task(conn, "alpha", "db", status="done")
        db.update_task(conn, "alpha", "ci", status="blocked")
        conn.close()


class TestSquadsList(SquadServerTestCase):
    def test_rows_with_counts(self):
        data = self.get("/api/squads?project=alpha")
        self.assertEqual(data["project"], "alpha")
        self.assertIsNone(data["sprint"])
        rows = {r["name"]: r for r in data["squads"]}
        self.assertEqual([r["name"] for r in data["squads"]],
                         ["back", "front", squads.SUPERVISOR])

        front = rows["front"]
        self.assertFalse(front["supervisor"])
        self.assertEqual(front["status"], "running")
        self.assertEqual(front["goal"], "the UI")
        self.assertEqual((front["done"], front["total"]), (0, 2))
        self.assertEqual(front["counts"]["in_progress"], 1)
        self.assertEqual(front["counts"]["review"], 1)
        self.assertEqual(front["needs_you"], 1)          # css in review
        self.assertEqual(front["needs_you_tasks"], ["css"])
        self.assertEqual(front["in_progress"], ["ui"])
        self.assertEqual(front["running"],
                         [{"slug": "ui", "title": "Build the UI",
                           "owner": "worker", "branch": ""}])
        self.assertEqual(front["squad"]["lead_pid"], 4242)
        self.assertEqual(front["squad"]["scope"], ["web/**"])

        back = rows["back"]
        self.assertEqual((back["done"], back["total"]), (1, 2))
        self.assertEqual(back["needs_you"], 0)
        self.assertEqual(back["running"], [])
        self.assertEqual(back["ready"], ["api"])

        sup = rows[squads.SUPERVISOR]
        self.assertTrue(sup["supervisor"])
        self.assertIsNone(sup["squad"])
        self.assertIsNone(sup["status"])
        self.assertEqual(sup["goal"], "ship it")        # the project goal
        self.assertEqual((sup["done"], sup["total"]), (0, 1))
        # blocked with owner pm: an escalation to the supervisor
        self.assertEqual(sup["needs_you_tasks"], [])
        self.assertEqual(sup["escalation_tasks"], ["ci"])

    def test_matches_rollup(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        want = squads.rollup(conn, "alpha", sprint="*")
        got = self.get("/api/squads?project=alpha")["squads"]
        for w, g in zip(want, got):
            for k, v in w.items():
                self.assertEqual(g[k], v, k)

    def test_live(self):
        before = self.get("/api/squads?project=alpha")["squads"][0]
        self.assertEqual(before["name"], "back")
        self.pm("-p", "alpha", "task", "move", "api", "done")
        after = self.get("/api/squads?project=alpha")["squads"][0]
        self.assertEqual((after["done"], after["total"]), (2, 2))

    def test_sprint_filter(self):
        conn = db.connect()
        db.add_sprint(conn, "alpha", "s1")
        db.update_task(conn, "alpha", "css", sprint="s1")
        conn.close()
        data = self.get("/api/squads?project=alpha&sprint=s1")
        self.assertEqual(data["sprint"], "s1")
        totals = {r["name"]: r["total"] for r in data["squads"]}
        self.assertEqual(totals, {"back": 0, "front": 1,
                                  squads.SUPERVISOR: 0})
        self.error("GET", "/api/squads?project=alpha&sprint=nope", 404)

    def test_project_without_squads(self):
        data = self.get("/api/squads?project=beta")
        self.assertEqual(len(data["squads"]), 1)
        sup = data["squads"][0]
        self.assertTrue(sup["supervisor"])
        self.assertEqual(sup["total"], 1)

    def test_needs_project(self):
        self.assertIn("project", self.error("GET", "/api/squads", 400))
        self.assertIn("unknown project",
                      self.error("GET", "/api/squads?project=nope", 404))


class TestSquadDetail(SquadServerTestCase):
    def test_one_squad(self):
        data = self.get("/api/squads/alpha/front")
        self.assertEqual(data["project"], "alpha")
        self.assertEqual(data["squad"]["name"], "front")
        self.assertEqual(data["squad"]["total"], 2)
        # Names are normalized like the CLI does.
        self.assertEqual(self.get("/api/squads/alpha/Front")["squad"]["name"],
                         "front")

    def test_supervisor(self):
        data = self.get("/api/squads/alpha/" + SUP)
        self.assertTrue(data["squad"]["supervisor"])
        self.assertEqual(data["squad"]["total"], 1)

    def test_unknown(self):
        self.assertIn("no squad 'nope'",
                      self.error("GET", "/api/squads/alpha/nope", 404))
        self.assertIn("unknown project",
                      self.error("GET", "/api/squads/nope/front", 404))
        self.error("GET", "/api/squads/alpha", 404)
        self.error("GET", "/api/squads/alpha/front/x", 404)

    def test_read_only(self):
        for path in ("/api/squads", "/api/squads/alpha/front"):
            self.error("POST", path, 405, body={"status": "idle"})


class TestTasksBySquad(SquadServerTestCase):
    def slugs(self, query):
        data = self.get("/api/tasks?" + query)
        return data, [t["slug"] for t in data["tasks"]]

    def test_filter(self):
        data, slugs = self.slugs("project=alpha&squad=front")
        self.assertEqual(data["squad"], "front")
        self.assertEqual(sorted(slugs), ["css", "ui"])
        self.assertTrue(all(t["squad"] == "front" for t in data["tasks"]))
        _, slugs = self.slugs("project=alpha&squad=back")
        self.assertEqual(sorted(slugs), ["api", "db"])

    def test_supervisor_bucket(self):
        data, slugs = self.slugs("project=alpha&squad=" + SUP)
        self.assertEqual(data["squad"], squads.SUPERVISOR)
        self.assertEqual(slugs, ["ci"])

    def test_with_status(self):
        _, slugs = self.slugs("project=alpha&squad=front&status=review")
        self.assertEqual(slugs, ["css"])

    def test_without_squad_unchanged(self):
        data, slugs = self.slugs("project=alpha")
        self.assertNotIn("squad", data)
        self.assertEqual(len(slugs), 5)

    def test_unknown_squad_404(self):
        self.assertIn("no squad 'nope'", self.error(
            "GET", "/api/tasks?project=alpha&squad=nope", 404))
        # A squad of another project is unknown here too.
        self.error("GET", "/api/tasks?project=beta&squad=front", 404)

    def test_needs_project(self):
        self.assertIn("project", self.error(
            "GET", "/api/tasks?squad=front", 400))


class TestSquadPages(SquadServerTestCase):
    def test_routes_serve_the_board(self):
        _, index = self.request("GET", "/")
        for path in ("/squads", "/squads/", "/squad/front", "/squad/front/",
                     "/squad/nope", "/squad/" + SUP, "/squad/front?x=1"):
            resp, data = self.request("GET", path)
            self.assertEqual(resp.status, 200, path)
            self.assertTrue(resp.getheader("Content-Type")
                            .startswith("text/html"), path)
            self.assertEqual(data, index, path)
        resp, _ = self.request("HEAD", "/squads")
        self.assertEqual(resp.status, 200)

    def test_other_paths_404(self):
        for path in ("/squad", "/squad/", "/squad/a/b", "/squads/front",
                     "/squadsx", "/squad/../server.py"):
            self.error("GET", path, 404)

    def test_page_has_squad_views(self):
        _, html = self.request("GET", "/")
        for needle in (b'id="squads-view"', b'id="squad"',
                       b'href="/squads"', b'id="squads-empty"'):
            self.assertIn(needle, html)
        js = b"".join(self.request("GET", "/%s.js" % m)[1]
                      for m in ("app", "core", "route", "poll", "board",
                                "squads"))
        for needle in (b"/api/squads", b"&squad=", b"pushState",
                       b"popstate"):
            self.assertIn(needle, js)
        self.assertNotIn(b"innerHTML", js)


if __name__ == "__main__":
    unittest.main()
