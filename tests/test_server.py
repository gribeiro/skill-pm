import contextlib
import functools
import http.client
import io
import json
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from pmtool import cli, db, server


class _Handlers:
    """Counts a BoardServer's request threads still running."""

    def __init__(self):
        self.cv = threading.Condition()
        self.active = 0

    def wait_idle(self, timeout):
        with self.cv:
            self.cv.wait_for(lambda: self.active == 0, timeout)


def _track_handlers(srv):
    """Wrap ``srv``'s per-request thread start (counted before the thread
    starts, so none is missed) and body; returns the counter."""
    h = _Handlers()
    process_request = srv.process_request
    process_request_thread = srv.process_request_thread

    def counted(request, client_address):
        with h.cv:
            h.active += 1
        try:
            process_request(request, client_address)
        except BaseException:
            with h.cv:
                h.active -= 1
                h.cv.notify_all()
            raise

    # The same name, so threads still read "(process_request_thread)".
    @functools.wraps(process_request_thread)
    def body(request, client_address):
        try:
            process_request_thread(request, client_address)
        finally:
            with h.cv:
                h.active -= 1
                h.cv.notify_all()
    srv.process_request = counted
    srv.process_request_thread = body
    return h


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dbfile = os.path.join(self._tmp.name, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile})
        env.start()
        self.addCleanup(env.stop)

        conn = db.connect()
        db.upsert_project(conn, "alpha", goal="ship it", base="main")
        db.upsert_project(conn, "beta")
        db.add_task(conn, "alpha", "api", "Build the API", priority="P0")
        db.add_task(conn, "alpha", "ui", "Build the UI", depends_on=["api"])
        db.add_task(conn, "beta", "docs", "Write docs", priority="P2")
        conn.close()

        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.port = self.srv.port
        self.host = "127.0.0.1:%d" % self.port
        handlers = _track_handlers(self.srv)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
            # Request threads are daemons the server doesn't join: one can
            # still be working after its reply (the plugin check reads the
            # DB), and its files would land in the temp dir being removed.
            handlers.wait_idle(10)
        self.addCleanup(stop)

    # ------------------------------------------------------------ helpers

    def board_css(self):
        """Every stylesheet the page links (app.css, then static/css/ in
        cascade order), as served, joined."""
        import re
        _, html = self.request("GET", "/")
        hrefs = re.findall(rb'<link rel="stylesheet" href="([^"]+)">', html)
        return b"".join(self.request("GET", h.decode())[1] for h in hrefs)

    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest(method, path, skip_host=True,
                        skip_accept_encoding=True)
        hdrs = {"Host": host if host is not None else self.host}
        if method not in ("GET", "HEAD"):
            # The board page's write token (headers={TOKEN_HEADER: None}
            # leaves it out).
            hdrs[server.TOKEN_HEADER] = self.srv.write_token
        hdrs.update(headers or {})
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        if body is not None:
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Content-Length", str(len(body)))
        for k, v in hdrs.items():
            if v is not None:
                conn.putheader(k, v)
        conn.endheaders()
        if body is not None:
            conn.send(body)
        resp = conn.getresponse()
        data = resp.read()
        return resp, data

    def get(self, path, status=200, **kw):
        resp, data = self.request("GET", path, **kw)
        self.assertEqual(resp.status, status, data)
        self.assertTrue(resp.getheader("Content-Type")
                        .startswith("application/json"))
        self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))
        return json.loads(data)

    def post(self, path, body, status=200, **kw):
        resp, data = self.request("POST", path, body=body, **kw)
        self.assertEqual(resp.status, status, data)
        self.assertTrue(resp.getheader("Content-Type")
                        .startswith("application/json"))
        return json.loads(data)

    def error(self, method, path, status, **kw):
        resp, data = self.request(method, path, **kw)
        self.assertEqual(resp.status, status, data)
        self.assertTrue(resp.getheader("Content-Type")
                        .startswith("application/json"))
        out = json.loads(data)
        self.assertIsInstance(out.get("error"), str)
        self.assertEqual(set(out), {"error"})
        return out["error"]

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()


class TestReadEndpoints(ServerTestCase):
    def test_projects(self):
        data = self.get("/api/projects")
        self.assertEqual([p["name"] for p in data["projects"]],
                         ["alpha", "beta"])
        self.assertEqual(data["projects"][0]["goal"], "ship it")

    def test_project(self):
        p = self.get("/api/projects/alpha")
        self.assertEqual(p["name"], "alpha")
        self.assertEqual(p["base"], "main")
        self.assertIn("unknown project",
                      self.error("GET", "/api/projects/nope", 404))

    def test_tasks(self):
        data = self.get("/api/tasks")
        self.assertEqual(len(data["tasks"]), 3)
        data = self.get("/api/tasks?project=alpha")
        self.assertEqual([t["slug"] for t in data["tasks"]], ["api", "ui"])
        conn = db.connect()
        # Plus each task's comment_count (task comments).
        self.assertEqual([dict(t, comment_count=0) for t in
                          db.list_tasks(conn, "alpha")], data["tasks"])
        db.update_task(conn, "alpha", "api", status="in_progress")
        conn.close()
        data = self.get("/api/tasks?project=alpha&status=in_progress")
        self.assertEqual([t["slug"] for t in data["tasks"]], ["api"])
        self.assertEqual(data["tasks"][0]["depends_on"], [])
        self.assertEqual(self.get("/api/tasks?project=alpha&status=done")
                         ["tasks"], [])
        self.assertIn("invalid status",
                      self.error("GET", "/api/tasks?status=bogus", 400))
        self.error("GET", "/api/tasks?project=nope", 404)

    def test_task_detail(self):
        data = self.get("/api/tasks/alpha/ui")
        self.assertEqual(data["task"]["title"], "Build the UI")
        self.assertEqual(data["task"]["depends_on"], ["api"])
        self.assertEqual([e["kind"] for e in data["events"]], ["task_add"])
        self.assertEqual(data["events"][0]["task_id"], "alpha--ui")
        self.error("GET", "/api/tasks/alpha/nope", 404)
        self.error("GET", "/api/tasks/nope/ui", 404)

    def test_events(self):
        data = self.get("/api/events")
        ids = [e["id"] for e in data["events"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(data["latest_id"], ids[-1])
        self.assertFalse(data["more"])

        data = self.get("/api/events?project=alpha")
        self.assertTrue(all(e["project"] == "alpha" for e in data["events"]))
        latest = data["latest_id"]
        self.assertEqual(self.get("/api/events?project=alpha&since=%d"
                                  % latest)["events"], [])

        conn = db.connect()
        db.update_task(conn, "alpha", "api", status="review")
        db.update_task(conn, "beta", "docs", status="review")
        db.update_task(conn, "alpha", "ui", notes="hi")
        conn.close()
        data = self.get("/api/events?project=alpha&since=%d" % latest)
        self.assertEqual([e["kind"] for e in data["events"]],
                         ["status", "update"])
        self.assertEqual(data["events"][0]["data"],
                         {"from": "backlog", "to": "review"})
        self.assertEqual(data["latest_id"], data["events"][-1]["id"])

        data = self.get("/api/events?since=%d&limit=1" % latest)
        self.assertEqual(len(data["events"]), 1)
        self.assertEqual(data["events"][0]["id"], latest + 1)
        self.assertTrue(data["more"])

        data = self.get("/api/events?limit=2")
        self.assertEqual(len(data["events"]), 2)
        self.assertEqual(data["events"][-1]["id"], data["latest_id"])

        for bad in ("since=x", "since=-1", "limit=0", "limit=abc"):
            self.error("GET", "/api/events?" + bad, 400)

    def test_events_more_boundary(self):
        latest = self.get("/api/events")["latest_id"]
        conn = db.connect()
        db.update_task(conn, "alpha", "api", notes="1")
        db.update_task(conn, "alpha", "api", notes="2")
        conn.close()
        data = self.get("/api/events?since=%d&limit=2" % latest)
        self.assertEqual([e["id"] for e in data["events"]],
                         [latest + 1, latest + 2])
        self.assertFalse(data["more"])
        self.assertEqual(data["since"], latest)
        self.assertEqual(data["latest_id"], latest + 2)
        data = self.get("/api/events?since=%d&limit=1" % latest)
        self.assertTrue(data["more"])
        data = self.get("/api/events?project=nope&since=0")
        self.assertEqual(data, {"project": "nope", "since": 0,
                                "latest_id": 0, "more": False,
                                "events": []})

    def test_sprints_without_table(self):
        conn = db.connect()
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table'"
            " AND name = 'sprints'").fetchone() is not None
        conn.close()
        data = self.get("/api/sprints?project=alpha")
        self.assertEqual(data, {"project": "alpha", "sprints": []})
        if not has_table:
            self.assertEqual(self.get("/api/sprints")["sprints"], [])
        self.error("GET", "/api/sprints?project=nope", 404)
        self.error("GET", "/api/sprints/x", 404)
        self.error("POST", "/api/sprints", 405, body={"status": "done"})

    def test_sprints_with_table(self):
        # Same shape as the sprints migration; IF NOT EXISTS keeps this
        # test valid once that migration lands.
        conn = db.connect()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS sprints (
                id INTEGER PRIMARY KEY,
                project TEXT NOT NULL,
                name TEXT NOT NULL,
                goal TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'planned',
                position INTEGER NOT NULL,
                created TEXT NOT NULL,
                updated TEXT NOT NULL,
                UNIQUE (project, name));
        """)
        conn.executemany(
            "INSERT INTO sprints (project, name, goal, status, position,"
            " created, updated) VALUES (?, ?, ?, ?, ?, 'now', 'now')",
            [("alpha", "Sprint 2", "polish", "planned", 2),
             ("alpha", "Sprint 1", "core", "active", 1),
             ("beta", "Sprint 1", "docs", "active", 1)])
        conn.commit()
        conn.close()
        data = self.get("/api/sprints?project=alpha")
        self.assertEqual([(s["name"], s["status"], s["goal"])
                          for s in data["sprints"]],
                         [("Sprint 1", "active", "core"),
                          ("Sprint 2", "planned", "polish")])
        self.assertEqual(len(self.get("/api/sprints")["sprints"]), 3)

    def test_head(self):
        resp, data = self.request("HEAD", "/api/projects")
        self.assertEqual(resp.status, 200)
        self.assertEqual(data, b"")


class TestEdit(ServerTestCase):
    def test_post_updates_task_and_logs(self):
        t = self.post("/api/tasks/alpha/api",
                      {"status": "in_progress", "owner": "worker",
                       "notes": "picked up"})
        self.assertEqual((t["status"], t["owner"], t["notes"]),
                         ("in_progress", "worker", "picked up"))
        self.assertEqual(t["slug"], "api")
        conn = db.connect()
        events = db.list_events(conn, "alpha", task_id="alpha--api",
                                limit=2)
        conn.close()
        self.assertEqual(events[0]["kind"], "board_edit")
        self.assertEqual(events[0]["data"], {
            "source": "local-board",
            "fields": {"status": "in_progress", "owner": "worker",
                       "notes": "picked up"},
            "changes": {"status": {"old": "backlog", "new": "in_progress"},
                        "owner": {"old": "pm", "new": "worker"},
                        "notes": {"old": "", "new": "picked up"}}})
        self.assertEqual(events[1]["kind"], "status")

    def test_post_shows_up_in_pm_status(self):
        self.post("/api/tasks/alpha/ui", {"status": "blocked",
                                          "notes": "waiting on design"},
                  headers={"Origin": "http://" + self.host,
                           "Content-Type": "application/json; charset=utf-8"})
        rc, out, err = self.pm("--json", "status", "--project", "alpha")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual([t["slug"] for t in data["columns"]["blocked"]],
                         ["ui"])
        rc, out, err = self.pm("status", "--project", "alpha")
        self.assertIn("waiting on design", out)

    def test_post_noop_logs_nothing(self):
        conn = db.connect()
        before = db.list_events(conn, limit=1)[0]["id"]
        conn.close()
        t = self.post("/api/tasks/alpha/api", {"priority": "P0"})
        self.assertEqual(t["priority"], "P0")
        conn = db.connect()
        self.assertEqual(db.list_events(conn, limit=1)[0]["id"], before)
        conn.close()

    def test_post_bad_input(self):
        for body in ({}, {"title": "x"}, {"status": "nope"},
                     {"priority": "P9"}, {"owner": 3}, [1, 2], "x"):
            self.error("POST", "/api/tasks/alpha/api", 400, body=body)
        self.error("POST", "/api/tasks/alpha/api", 400, body=b"{not json")
        self.error("POST", "/api/tasks/alpha/api", 400, body=b"\xff\xfe")
        self.error("POST", "/api/tasks/alpha/nope", 404,
                   body={"status": "done"})
        self.error("POST", "/api/tasks/nope/api", 404,
                   body={"status": "done"})
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["status"],
                         "backlog")

    def test_post_squad_not_editable(self):
        # The board POST only edits EDITABLE_FIELDS; squad is not one of
        # them, even when the squad exists.
        from pmtool import squads
        conn = db.connect()
        squads.add_squad(conn, "alpha", "core")
        conn.close()
        msg = self.error("POST", "/api/tasks/alpha/api", 400,
                         body={"squad": "core"})
        self.assertIn("squad", msg)
        self.assertIsNone(self.get("/api/tasks/alpha/api")["task"]["squad"])

    def test_post_requires_json_content_type(self):
        for ctype in (None, "text/plain", "application/x-www-form-urlencoded",
                      "multipart/form-data; boundary=x"):
            self.error("POST", "/api/tasks/alpha/api", 415,
                       body=b'{"status": "done"}',
                       headers={"Content-Type": ctype})
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["status"],
                         "backlog")

    def test_post_length_required(self):
        self.error("POST", "/api/tasks/alpha/api", 411,
                   headers={"Content-Type": "application/json"})

    def test_body_cap(self):
        big = json.dumps({"notes": "x" * (server.MAX_BODY + 1)}).encode()
        self.assertIn("too large", self.error(
            "POST", "/api/tasks/alpha/api", 413,
            body=b"", headers={"Content-Length": str(len(big))}))
        ok = {"notes": "y" * (server.MAX_BODY - 100)}
        self.assertEqual(self.post("/api/tasks/alpha/api", ok)["notes"],
                         ok["notes"])


class TestTaskEvents(ServerTestCase):
    """``GET /api/tasks/<p>/<s>?events=<n>``."""

    def setUp(self):
        super().setUp()
        conn = db.connect()
        for i in range(250):
            db.log_event(conn, "alpha", "note", "alpha--api", {"i": i})
        conn.close()
        self.base = "/api/tasks/alpha/api"

    def test_default_is_20_newest_first(self):
        data = self.get(self.base)
        self.assertEqual(len(data["events"]), server.TASK_EVENTS_LIMIT)
        self.assertEqual(server.TASK_EVENTS_LIMIT, 20)
        self.assertEqual(data["events"][0]["data"], {"i": 249})
        self.assertTrue(data["events_more"])

    def test_200_and_clamp(self):
        data = self.get(self.base + "?events=200")
        self.assertEqual(len(data["events"]), 200)
        self.assertTrue(data["events_more"])
        clamped = self.get(self.base + "?events=100000")
        self.assertEqual([e["id"] for e in clamped["events"]],
                         [e["id"] for e in data["events"]])

    def test_more_false_when_all_returned(self):
        data = self.get("/api/tasks/alpha/ui?events=5")
        self.assertEqual([e["kind"] for e in data["events"]], ["task_add"])
        self.assertFalse(data["events_more"])
        data = self.get(self.base + "?events=1")
        self.assertEqual(len(data["events"]), 1)
        self.assertTrue(data["events_more"])

    def test_bad_values(self):
        for bad in ("x", "1.5", "0", "-3", "%20"):
            msg = self.error("GET", self.base + "?events=" + bad, 400)
            self.assertIn("events", msg)
        # Blank means the default, like the other integer parameters.
        self.assertEqual(len(self.get(self.base + "?events=")["events"]), 20)


class TestEditSprint(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "s1")
        db.add_sprint(conn, "alpha", "s2")
        db.add_sprint(conn, "alpha", "old")
        db.close_sprint(conn, "alpha", "old")
        conn.close()
        self.path = "/api/tasks/alpha/api"

    def last_event(self):
        conn = db.connect()
        try:
            return db.list_events(conn, "alpha", task_id="alpha--api",
                                  limit=1)[0]
        finally:
            conn.close()

    def test_set_and_clear(self):
        self.assertIn("sprint", server.EDITABLE_FIELDS)
        t = self.post(self.path, {"sprint": "s1"})
        self.assertEqual(t["sprint"], "s1")
        ev = self.last_event()
        self.assertEqual((ev["kind"], ev["data"]), ("board_edit", {
            "source": "local-board", "fields": {"sprint": "s1"},
            "changes": {"sprint": {"old": None, "new": "s1"}}}))
        t = self.post(self.path, {"sprint": "s2"})
        self.assertEqual(self.get(self.path)["task"]["sprint"], "s2")
        self.assertEqual(self.last_event()["data"]["changes"],
                         {"sprint": {"old": "s1", "new": "s2"}})
        t = self.post(self.path, {"sprint": ""})
        self.assertIsNone(t["sprint"])
        self.assertIsNone(self.get(self.path)["task"]["sprint"])
        ev = self.last_event()
        self.assertEqual((ev["kind"], ev["data"]), ("board_edit", {
            "source": "local-board", "fields": {"sprint": None},
            "changes": {"sprint": {"old": "s2", "new": None}}}))

    def test_status_change_and_noop_edit(self):
        self.post(self.path, {"status": "review", "priority": "P1"})
        ev = self.last_event()
        self.assertEqual(ev["kind"], "board_edit")
        self.assertEqual(ev["data"]["changes"], {
            "status": {"old": "backlog", "new": "review"},
            "priority": {"old": "P0", "new": "P1"}})
        # A field set to its current value is left out of the event...
        self.post(self.path, {"status": "review", "priority": "P2"})
        self.assertEqual(self.last_event()["data"]["changes"],
                         {"priority": {"old": "P1", "new": "P2"}})
        # ...and an edit that changes nothing logs no event at all.
        before = self.last_event()["id"]
        self.post(self.path, {"status": "review", "priority": "P2"})
        self.assertEqual(self.last_event()["id"], before)

    def test_unknown_or_closed_sprint_is_400(self):
        self.post(self.path, {"sprint": "s1"})
        before = self.last_event()["id"]
        msg = self.error("POST", self.path, 400, body={"sprint": "nope"})
        self.assertIn("nope", msg)
        msg = self.error("POST", self.path, 400, body={"sprint": "old"})
        self.assertIn("closed", msg)
        self.error("POST", self.path, 400, body={"sprint": None})
        self.assertEqual(self.get(self.path)["task"]["sprint"], "s1")
        self.assertEqual(self.last_event()["id"], before)
        # The task itself missing is still a 404.
        self.error("POST", "/api/tasks/alpha/nope", 404,
                   body={"sprint": "s1"})


class TestRouting(ServerTestCase):
    def test_unknown_paths_404(self):
        for path in ("/api", "/api/", "/api/nope", "/api/tasks/alpha",
                     "/api/tasks/alpha/api/extra", "/api/projects/a/b",
                     "/api/events/1", "/nope.html", "/static/index.html"):
            self.error("GET", path, 404)
        self.error("POST", "/api/nope", 404, body={"status": "done"})
        self.error("POST", "/index.html", 404, body={"status": "done"})

    def test_405(self):
        # (POST /api/projects/<name> exists: the Settings page's writes,
        # tests/test_board_settings.py.)
        for path in ("/api/projects", "/api/events"):
            self.error("POST", path, 405, body={"status": "done"})
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "FROB"):
            resp, data = self.request(method, "/api/tasks/alpha/api")
            self.assertEqual(resp.status, 405, (method, data))
            self.assertIn("error", json.loads(data))
            self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))

    def test_index_page(self):
        resp, data = self.request("GET", "/")
        self.assertEqual(resp.status, 200)
        self.assertTrue(resp.getheader("Content-Type").startswith("text/html"))
        # Absolute asset paths, so /squad/<name> loads them too.
        self.assertIn(b'<script type="module" src="/app.js"></script>', data)
        self.assertIn(b'href="/app.css"', data)
        # CSP is default-src 'self': no inline scripts or styles.
        self.assertNotIn(b"<script>", data)
        self.assertNotIn(b"<style", data)
        self.assertNotIn(b"style=", data)
        resp, data = self.request("GET", "/index.html")
        self.assertEqual(resp.status, 200)
        resp, data = self.request("GET", "/app.js")
        self.assertEqual(resp.status, 200)
        self.assertIn("javascript", resp.getheader("Content-Type"))
        # The board script is split into modules (tests/test_server_static.py).
        data = b"".join(self.request("GET", "/%s.js" % m)[1]
                        for m in ("app", "core", "poll", "board", "detail",
                                  "squads"))
        for api in (b"/api/projects", b"/api/tasks", b"/api/events?since=",
                    b"/api/sprints"):
            self.assertIn(api, data)
        self.assertNotIn(b"innerHTML", data)
        resp, data = self.request("GET", "/app.css")
        self.assertEqual(resp.status, 200)
        self.assertTrue(resp.getheader("Content-Type").startswith("text/css"))
        # Dark values: light-dark() tokens, switched by color-scheme
        # (the OS, or data-theme from theme.js; tests/test_board_theme.py).
        self.assertIn(b"color-scheme: light dark;", data)
        self.assertIn(b"light-dark(", data)
        self.assertIn(b"prefers-reduced-motion", data)
        resp, data = self.request("GET", "/favicon.svg")
        self.assertEqual(resp.status, 200)
        self.assertTrue(resp.getheader("Content-Type")
                        .startswith("image/svg+xml"))

    def test_path_traversal(self):
        for path in ("/../server.py", "/..%2fserver.py", "/%2e%2e/server.py",
                     "/%2e%2e%2fdb.py", "/./index.html", "//etc/passwd",
                     "/..%5cserver.py", "/index.html%00.js", "/.hidden",
                     "/../../tests/test_server.py", "/foo/../../db.py",
                     "/%2E%2E/%2E%2E/README.md"):
            self.error("GET", path, 404)
        self.assertIsNone(server.resolve_static("/../server.py"))
        self.assertIsNone(server.resolve_static("/%2e%2e/cli.py"))

    def test_symlink_outside_root_refused(self):
        root = os.path.join(self._tmp.name, "static")
        os.makedirs(root)
        with open(os.path.join(root, "ok.txt"), "w") as f:
            f.write("ok")
        os.symlink(self.dbfile, os.path.join(root, "leak.db"))
        self.assertTrue(server.resolve_static("/ok.txt", root))
        self.assertIsNone(server.resolve_static("/leak.db", root))
        self.assertIsNone(server.resolve_static("/missing.txt", root))


class TestGuards(ServerTestCase):
    def test_host_guard(self):
        for host in ("evil.example.com", "evil.example.com:%d" % self.port,
                     "127.0.0.1", "127.0.0.1:1", "localhost:1", ""):
            self.assertIn("Host", self.error("GET", "/api/projects", 400,
                                             host=host))
        resp, data = self.request("GET", "/", host="attacker.test:%d"
                                  % self.port)
        self.assertEqual(resp.status, 400)
        self.assertNotIn(b"app.js", data)
        self.error("POST", "/api/tasks/alpha/api", 400,
                   host="evil.example.com", body={"status": "done"})
        self.get("/api/projects", host="localhost:%d" % self.port)
        self.get("/api/projects", host="LOCALHOST:%d" % self.port)
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["status"],
                         "backlog")

    def test_origin_guard(self):
        for origin in ("http://evil.example.com", "null",
                       "http://127.0.0.1:1", "https://" + self.host):
            self.assertIn("cross-origin", self.error(
                "POST", "/api/tasks/alpha/api", 403,
                body={"status": "done"}, headers={"Origin": origin}))
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["status"],
                         "backlog")
        self.post("/api/tasks/alpha/api", {"status": "done"},
                  headers={"Origin": "http://" + self.host})
        self.post("/api/tasks/alpha/api", {"status": "review"},
                  headers={"Origin": "http://localhost:%d" % self.port})
        self.assertEqual(self.get("/api/tasks/alpha/api")["task"]["status"],
                         "review")

    def test_security_headers(self):
        resp, _ = self.request("GET", "/")
        self.assertIn("frame-ancestors 'none'",
                      resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")


class TestServerSetup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self._tmp.name, "pm.db")})
        env.start()
        self.addCleanup(env.stop)

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_refuses_non_loopback_host(self):
        for host in ("0.0.0.0", "192.168.1.5", "::", "example.com", ""):
            with self.assertRaises(ValueError):
                server.BoardServer(host, 0)
            rc, out, err = self.pm("serve", "--host", host, "--port", "0")
            self.assertEqual(rc, 2)
            self.assertIn("refusing to serve", err)

    def test_bad_port(self):
        rc, out, err = self.pm("serve", "--port", "70000")
        self.assertEqual(rc, 2)
        self.assertIn("invalid port", err)

    def test_localhost_binds_loopback(self):
        srv = server.BoardServer("localhost", 0)
        self.addCleanup(srv.server_close)
        self.assertEqual(srv.addr, "127.0.0.1")
        self.assertNotEqual(srv.port, 0)
        self.assertEqual(srv.url, "http://127.0.0.1:%d/" % srv.port)

    def test_ipv6_loopback(self):
        try:
            srv = server.BoardServer("::1", 0)
        except OSError:
            self.skipTest("no IPv6 loopback")
        self.addCleanup(srv.server_close)
        self.assertEqual(srv.url, "http://[::1]:%d/" % srv.port)
        self.assertIn("[::1]:%d" % srv.port, srv.allowed_hosts)

    def test_serve_command_prints_url_opens_and_stops(self):
        with mock.patch.object(server.BoardServer, "serve_forever",
                               side_effect=KeyboardInterrupt), \
                mock.patch.object(server.webbrowser, "open") as opener:
            rc, out, err = self.pm("serve", "--port", "0", "--open")
        self.assertEqual(rc, 0, err)
        self.assertRegex(out, r"serving the local board at "
                         r"http://127\.0\.0\.1:\d+/")
        url = out.split(" at ")[1].split()[0]
        opener.assert_called_once_with(url)
        self.assertIn("stopped", out)
        # The socket was closed: the port can be bound again.
        port = int(url.rsplit(":", 1)[1].strip("/"))
        s = socket.socket()
        self.addCleanup(s.close)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))

    def test_serve_json(self):
        with mock.patch.object(server.BoardServer, "serve_forever",
                               side_effect=KeyboardInterrupt):
            rc, out, err = self.pm("--json", "serve", "--port", "0")
        self.assertEqual(rc, 0, err)
        self.assertIn("serving the local board", err)
        self.assertEqual(json.loads(out)["stopped"], True)


if __name__ == "__main__":
    unittest.main()
