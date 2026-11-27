"""Sprint updates (sprint-updates): ``pm sprint update`` / ``pm sprint
updates``, the latest update in ``pm sprint show``, the automatic update
at ``pm sprint close``, ``/api/sprint-updates`` and the board module
(sprint-updates.js, css/330-sprint-updates.css)."""
import io
import json
import re
import unittest
from unittest import mock

from pmtool import db, sprint_update_cli, sprint_updates
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase


class SprintUpdateCLITest(CLITestCase):
    P = ("-p", "demo")

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "S1", "--goal", "Ship it")
        self.ok(*self.P, "sprint", "add", "S2")
        self.ok(*self.P, "sprint", "start", "S1")

    def test_update_defaults_to_active_sprint_and_reads_stdin(self):
        u = self.j(*self.P, "sprint", "update", "--health", "at-risk",
                   "--text", "Login flaky.\nWaiting on review.")
        self.assertEqual((u["sprint"], u["health"], u["author"], u["body"]),
                         ("S1", "at-risk", "pm",
                          "Login flaky.\nWaiting on review."))
        with mock.patch("sys.stdin", io.StringIO("from stdin\n")):
            v = self.j(*self.P, "sprint", "update", "S2", "--health",
                       "on-track", "--author", "you")
        self.assertEqual((v["sprint"], v["author"], v["body"]),
                         ("S2", "you", "from stdin"))
        self.assertEqual(set(u), {"id", "project", "sprint", "health",
                                  "body", "author", "created"})
        out = self.ok(*self.P, "sprint", "update", "--health", "off-track",
                      "--text", "x")
        self.assertIn("posted update #3 on S1: Off track", out)

    def test_bad_input(self):
        _, err = self.pm_fail(*self.P, "sprint", "update", "--health", "meh",
                              "--text", "x")
        self.assertIn("invalid choice", err)
        self.pm_fail(*self.P, "sprint", "update", "--health", "on-track",
                     "--text", "   ")
        self.pm_fail(*self.P, "sprint", "update", "--health", "on-track",
                     "--text", "x", "--author", "worker")
        self.pm_fail(*self.P, "sprint", "update", "Nope", "--health",
                     "on-track", "--text", "x")
        self.pm_fail(*self.P, "sprint", "update", "--text", "x")

    def test_updates_list_and_show(self):
        self.assertIn("no updates on S1 yet",
                      self.ok(*self.P, "sprint", "updates"))
        self.assertIsNone(self.j(*self.P, "sprint", "show")["latest_update"])
        self.ok(*self.P, "sprint", "update", "--health", "on-track",
                "--text", "first")
        self.ok(*self.P, "sprint", "update", "--health", "at-risk",
                "--text", "second\nline two")
        data = self.j(*self.P, "sprint", "updates")
        self.assertEqual((data["project"], data["sprint"]), ("demo", "S1"))
        self.assertEqual([u["body"] for u in data["updates"]],
                         ["second\nline two", "first"])
        text = self.ok(*self.P, "sprint", "updates", "S1")
        self.assertIn("At risk, by PM", text)
        self.assertIn("    line two", text)
        show = self.j(*self.P, "sprint", "show")
        self.assertEqual(show["latest_update"]["body"], "second\nline two")
        self.assertIn("tasks", show)  # the wrapped command's own output
        self.assertIn("latest update:", self.ok(*self.P, "sprint", "show"))
        self.assertEqual(self.j(*self.P, "sprint", "updates", "S2")
                         ["updates"], [])

    def test_update_is_a_new_sprint_subcommand(self):
        out = self.ok(*self.P, "sprint", "--help")
        for name in ("update", "updates", "close", "show"):
            self.assertIn(name, out)

    def test_close_posts_an_update_from_the_retro(self):
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B")
        self.ok(*self.P, "task", "move", "a", "done")
        retro = self.j(*self.P, "sprint", "close")
        u = retro["update"]
        self.assertEqual((u["sprint"], u["health"], u["author"]),
                         ("S1", "at-risk", "pm"))
        self.assertEqual(u["body"],
                         "Sprint closed: 1 done, 1 carried over to S2.")
        self.ok(*self.P, "sprint", "start", "S2")
        self.ok(*self.P, "task", "add", "c", "C")
        out = self.ok(*self.P, "sprint", "close", "--carry-to", "")
        self.assertIn("posted update", out)
        last = self.j(*self.P, "sprint", "updates", "S2")["updates"][0]
        self.assertEqual(last["health"], "off-track")
        self.assertEqual(last["body"], "Sprint closed: 0 done, 2 carried "
                         "over (unscheduled).")

    def test_close_keeps_a_recent_update(self):
        self.ok(*self.P, "sprint", "update", "--health", "on-track",
                "--text", "All done, closing.")
        retro = self.j(*self.P, "sprint", "close")
        self.assertIsNone(retro["update"])
        rows = self.j(*self.P, "sprint", "updates", "S1")["updates"]
        self.assertEqual([u["body"] for u in rows], ["All done, closing."])

    def test_close_posts_after_an_old_update(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        sprint_updates.add_sprint_update(conn, "demo", "S1", "at-risk", "old")
        with conn:
            conn.execute("UPDATE sprint_updates SET created ="
                         " '2020-01-01T00:00:00Z'")
        retro = self.j(*self.P, "sprint", "close")
        self.assertEqual(retro["update"]["health"], "on-track")
        self.assertEqual(retro["update"]["body"], "Sprint closed: 0 done.")


class CloseRulesTest(unittest.TestCase):
    def test_health(self):
        h = sprint_update_cli.close_health
        self.assertEqual(h({"done": ["a"], "carried": [], "blocked": []}),
                         "on-track")
        self.assertEqual(h({"done": [], "carried": [], "blocked": []}),
                         "on-track")
        self.assertEqual(h({"done": ["a"], "carried": ["b"]}), "at-risk")
        self.assertEqual(h({"done": ["a", "b"], "carried": ["c"],
                            "blocked": ["c"]}), "at-risk")
        self.assertEqual(h({"done": ["a"], "carried": [], "blocked": ["x"]}),
                         "at-risk")
        self.assertEqual(h({"done": ["a"], "carried": ["b", "c"]}),
                         "off-track")

    def test_summary(self):
        s = sprint_update_cli.close_summary({
            "done": ["a", "b"], "carried": ["c"], "carried_to": "S3",
            "blocked": ["c"], "rework": ["a"]})
        self.assertEqual(s, "Sprint closed: 2 done, 1 carried over to S3, "
                         "1 blocked, 1 reworked.")


class SprintUpdateAPITest(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "Sprint 1")
        db.add_sprint(conn, "alpha", "Sprint/2")
        self.pm_update = sprint_updates.add_sprint_update(
            conn, "alpha", "Sprint 1", "at-risk", "From the PM")
        conn.close()

    def call(self, method, path, body=None, status=200, **kw):
        resp, data = self.request(method, path, body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_list_add_delete(self):
        out = self.get("/api/sprint-updates/alpha/Sprint%201")
        self.assertEqual((out["project"], out["sprint"]), ("alpha", "Sprint 1"))
        self.assertEqual([u["body"] for u in out["updates"]], ["From the PM"])
        u = self.post("/api/sprint-updates/alpha/Sprint%201",
                      {"health": "on-track", "body": "Line 1\nLine 2"},
                      status=201)
        self.assertEqual((u["author"], u["health"], u["body"]),
                         ("you", "on-track", "Line 1\nLine 2"))
        rows = self.get("/api/sprint-updates/alpha")["updates"]
        self.assertEqual([r["id"] for r in rows],
                         [u["id"], self.pm_update["id"]])
        # A sprint name with a slash, percent-encoded.
        v = self.post("/api/sprint-updates/alpha/Sprint%2F2",
                      {"health": "off-track", "body": "x"}, status=201)
        self.assertEqual(v["sprint"], "Sprint/2")
        # Delete: only your own, only on its sprint.
        err = self.call("DELETE", "/api/sprint-updates/alpha/Sprint%%201/%d"
                        % self.pm_update["id"], status=403)
        self.assertIn("pm", err["error"])
        self.call("DELETE", "/api/sprint-updates/alpha/Sprint%%2F2/%d"
                  % u["id"], status=404)
        d = self.call("DELETE", "/api/sprint-updates/alpha/Sprint%%201/%d"
                      % u["id"])
        self.assertTrue(d["deleted"])
        self.call("DELETE", "/api/sprint-updates/alpha/Sprint%%201/%d"
                  % u["id"], status=404)
        self.call("DELETE", "/api/sprint-updates/alpha/Sprint%201/x",
                  status=404)
        kinds = [e["kind"] for e in self.get("/api/events?project=alpha")
                 ["events"]]
        self.assertIn("sprint_update", kinds)
        self.assertIn("sprint_update_delete", kinds)

    def test_bad_requests(self):
        p = "/api/sprint-updates/alpha/Sprint%201"
        err = self.call("POST", p, {"health": "fine", "body": "x"}, 400)
        self.assertEqual(err["field"], "health")
        err = self.call("POST", p, {"health": "on-track", "body": "  "}, 400)
        self.assertEqual(err["field"], "body")
        err = self.call("POST", p, {"health": "on-track", "body": "x",
                                    "author": "pm"}, 400)
        self.assertIn("unknown field", err["error"])
        self.call("POST", p, {"health": "on-track",
                              "body": "x" * 20000}, 400)
        self.call("GET", "/api/sprint-updates/alpha/Nope", status=404)
        self.call("GET", "/api/sprint-updates/nope", status=404)

    def test_writes_have_the_origin_guard(self):
        resp, _ = self.request("POST", "/api/sprint-updates/alpha/Sprint%201",
                               body={"health": "on-track", "body": "x"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)


class BoardModuleTest(unittest.TestCase):
    def test_feature_and_hooks(self):
        feats = board_files.features()
        self.assertIn("sprint-updates", feats)
        name, order, call = feats["sprint-updates"]
        self.assertEqual((name, order), ("sprint-updates.js", 330))
        for hook in ("bind: bind", "onEvents: onEvents", "render: render"):
            self.assertIn(hook, call)
        # sprint.js is untouched: the module adds its own DOM.
        self.assertNotIn("sprint-update", board_files.read("sprint.js"))

    def test_text_is_plain_and_event_kinds_registered(self):
        code = board_files.read("sprint-updates.js")
        self.assertLessEqual(code.count("\n"), 400)
        self.assertNotIn("innerHTML", code)
        self.assertNotIn("insertAdjacentHTML", code)
        self.assertIn('el("p", "su-body", u.body || "")', code)
        for kind in ("sprint_update", "sprint_update_delete"):
            self.assertIn('eventKind("%s", { board: false' % kind, code)
        for text in ('"On track"', '"At risk"', '"Off track"', '"Post update"',
                     '"Your update"', '"History"', '"Delete this update?"',
                     '"No updates yet."', '"Post an update"',
                     '"Post a sprint update…"'):
            self.assertIn(text, code)

    def test_css(self):
        css = board_files.read("css/330-sprint-updates.css")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(", css))
        self.assertIn("min-height: 44px", css)
        self.assertIn("white-space: pre-wrap", css)
        self.assertIn(".sprint-strip.compact .su-mini", css)
        self.assertEqual(css.count("{"), css.count("}"))
        self.assertIn("330-sprint-updates.css", board_files.page())


if __name__ == "__main__":
    unittest.main()
