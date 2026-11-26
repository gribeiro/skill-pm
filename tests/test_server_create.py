"""``POST /api/tasks``: creating a task from the board."""
import json
import unittest

from pmtool import db, server
from tests.test_server import ServerTestCase


class TestCreateTask(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "s1")
        db.add_sprint(conn, "alpha", "s2")
        db.add_sprint(conn, "alpha", "old")
        db.start_sprint(conn, "alpha", "s1")
        db.close_sprint(conn, "alpha", "old")
        conn.close()

    def create(self, body, status=201, **kw):
        resp, data = self.request("POST", "/api/tasks", body=body, **kw)
        self.assertEqual(resp.status, status, data)
        self.assertTrue(resp.getheader("Content-Type")
                        .startswith("application/json"))
        self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))
        return resp, json.loads(data)

    def field_error(self, body, status, field):
        _, out = self.create(body, status)
        self.assertEqual(set(out), {"error", "field"}, out)
        self.assertEqual(out["field"], field, out)
        return out["error"]

    def last_event(self, project="alpha"):
        conn = db.connect()
        try:
            return db.list_events(conn, project, limit=1)[0]
        finally:
            conn.close()

    def count(self):
        return len(self.get("/api/tasks")["tasks"])

    def test_creates_like_pm_task_add_and_logs_local_board(self):
        resp, t = self.create({
            "project": "alpha", "title": "  Fix the  login page ",
            "slug": "fix-login", "detail": "Done when it works.\n",
            "priority": "P0", "owner": "you", "sprint": "s2"},
            headers={"Origin": "http://" + self.host})
        self.assertEqual(resp.getheader("Location"),
                         "/api/tasks/alpha/fix-login")
        self.assertEqual(
            (t["id"], t["slug"], t["title"], t["detail"], t["status"],
             t["priority"], t["owner"], t["sprint"], t["squad"]),
            ("alpha--fix-login", "fix-login", "Fix the login page",
             "Done when it works.", "backlog", "P0", "you", "s2", None))
        self.assertEqual(self.get("/api/tasks/alpha/fix-login")["task"],
                         dict(t, comment_count=0))
        ev = self.last_event()
        self.assertEqual((ev["kind"], ev["task_id"]),
                         ("task_add", "alpha--fix-login"))
        self.assertEqual(ev["data"], {
            "slug": "fix-login", "title": "Fix the login page",
            "priority": "P0", "owner": "you", "depends_on": [],
            "sprint": "s2", "squad": None, "labels": [],
            "source": "local-board"})
        # The PM sees it on its next re-read.
        rc, out, err = self.pm("--json", "task", "list", "-p", "alpha")
        self.assertEqual(rc, 0, err)
        self.assertIn("fix-login",
                      [x["slug"] for x in json.loads(out)["tasks"]])

    def test_defaults_slug_from_title_and_active_sprint(self):
        _, t = self.create({"project": "alpha", "title": "Add a Labels field!"})
        self.assertEqual((t["slug"], t["priority"], t["owner"], t["sprint"],
                          t["detail"]),
                         ("add-a-labels-field", "P1", "pm", "s1", ""))
        _, t = self.create({"project": "alpha", "title": "No sprint",
                            "sprint": ""})
        self.assertIsNone(t["sprint"])
        # A project without sprints: none.
        _, t = self.create({"project": "beta", "title": "Beta thing"})
        self.assertIsNone(t["sprint"])

    def test_cli_and_board_add_the_same_task(self):
        rc, _, err = self.pm("--json", "task", "add", "cli-one", "Same task",
                             "-p", "alpha", "--detail", "d")
        self.assertEqual(rc, 0, err)
        _, board = self.create({"project": "alpha", "slug": "board-one",
                                "title": "Same task", "detail": "d"})
        cli = self.get("/api/tasks/alpha/cli-one")["task"]
        for k in ("status", "priority", "owner", "sprint", "squad",
                  "detail", "depends_on", "branch", "notes"):
            self.assertEqual(cli[k], board[k], k)

    def test_field_errors(self):
        before = self.count()
        cases = [
            ({"title": "x"}, 400, "project"),
            ({"project": " ", "title": "x"}, 400, "project"),
            ({"project": "nope", "title": "x"}, 404, "project"),
            ({"project": "alpha"}, 400, "title"),
            ({"project": "alpha", "title": "  \n "}, 400, "title"),
            ({"project": "alpha", "title": "!!!"}, 400, "slug"),
            ({"project": "alpha", "title": "x", "slug": "Has Space"}, 400,
             "slug"),
            ({"project": "alpha", "title": "x", "slug": "a--b"}, 400, "slug"),
            ({"project": "alpha", "title": "x", "slug": "x" * 49}, 400,
             "slug"),
            ({"project": "alpha", "title": "x", "priority": "P9"}, 400,
             "priority"),
            ({"project": "alpha", "title": "x", "owner": "boss"}, 400,
             "owner"),
            ({"project": "alpha", "title": "x", "sprint": "nope"}, 400,
             "sprint"),
            ({"project": "alpha", "title": "x", "sprint": "old"}, 400,
             "sprint"),
            ({"project": "alpha", "title": 3}, 400, "title"),
        ]
        for body, status, field in cases:
            with self.subTest(body=body):
                self.field_error(body, status, field)
        msg = self.field_error({"project": "alpha", "title": "x",
                                "slug": "Has Space"}, 400, "slug")
        self.assertIn("'has-space'", msg)
        self.assertIn("closed", self.field_error(
            {"project": "alpha", "title": "x", "sprint": "old"}, 400,
            "sprint"))
        self.assertEqual(self.count(), before)

    def test_duplicate_slug_is_409(self):
        msg = self.field_error({"project": "alpha", "title": "Again",
                                "slug": "api"}, 409, "slug")
        self.assertIn("already exists", msg)
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["title"],
                         "Build the API")
        # The same slug in another project is fine.
        self.create({"project": "beta", "title": "API", "slug": "api"})

    def test_other_bad_bodies(self):
        before = self.count()
        self.assertIn("unknown field", self.error(
            "POST", "/api/tasks", 400,
            body={"project": "alpha", "title": "x", "squad": "core"}))
        self.error("POST", "/api/tasks", 400,
                   body={"project": "alpha", "title": "x", "status": "done"})
        for body in ([1], "x", b"{nope"):
            self.error("POST", "/api/tasks", 400, body=body)
        self.assertEqual(self.count(), before)

    def test_same_guards_as_edits(self):
        body = {"project": "alpha", "title": "Sneaky"}
        for origin in ("http://evil.example.com", "null"):
            self.assertIn("cross-origin", self.error(
                "POST", "/api/tasks", 403, body=body,
                headers={"Origin": origin}))
        self.error("POST", "/api/tasks", 400, body=body,
                   host="evil.example.com")
        self.error("POST", "/api/tasks", 415, body=json.dumps(body).encode(),
                   headers={"Content-Type": "text/plain"})
        big = json.dumps({"project": "alpha", "title": "x",
                          "detail": "x" * server.MAX_BODY}).encode()
        self.error("POST", "/api/tasks", 413, body=big)
        self.assertNotIn("sneaky", [t["slug"] for t in
                                    self.get("/api/tasks")["tasks"]])
        self.assertIn("/api/tasks/<project>/<slug>", server.__doc__)
        self.assertIn("POST /api/tasks  ", server.__doc__)

    def test_other_collections_still_405(self):
        self.error("POST", "/api/sprints", 405, body={"project": "alpha"})
        self.error("POST", "/api/projects", 405, body={"name": "x"})


if __name__ == "__main__":
    unittest.main()
