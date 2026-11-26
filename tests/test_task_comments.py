"""Task comments: ``pm comment`` / ``pm task comment``, ``/api/comments``,
``comment_count`` on the board's tasks, and the sheet's Activity thread
(comments.js, comment-text.js, comment-chips.js)."""
import io
import json
import re
import unittest
from unittest import mock

from pmtool import comments, db, runs
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase


class CommentCLITest(CLITestCase):
    P = ("-p", "demo")

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "task", "add", "fix-login", "Fix login")
        self.ok(*self.P, "task", "add", "other", "Other")

    def test_add_defaults_to_pm_and_takes_stdin(self):
        c = self.j(*self.P, "task", "comment", "fix-login", "Is X ok?")
        self.assertEqual((c["author"], c["body"], c["slug"]),
                         ("pm", "Is X ok?", "fix-login"))
        with mock.patch("sys.stdin", io.StringIO("line 1\nline 2\n")):
            c = self.j(*self.P, "comment", "add", "fix-login",
                       "--author", "worker")
        self.assertEqual((c["author"], c["body"]),
                         ("worker", "line 1\nline 2"))
        _, err = self.pm_fail(*self.P, "comment", "add", "fix-login", "x",
                              "--author", "boss")
        self.assertIn("invalid choice", err)
        self.pm_fail(*self.P, "comment", "add", "nope", "x")
        self.pm_fail(*self.P, "comment", "add", "fix-login", "   ")

    def test_task_show_includes_comments(self):
        self.ok(*self.P, "comment", "add", "fix-login", "first")
        t = self.j(*self.P, "task", "show", "fix-login")
        self.assertEqual([c["body"] for c in t["comments"]], ["first"])
        self.assertIn("events", t)  # the wrapped command's own output
        self.assertIn("comments:\n", self.ok(*self.P, "task", "show",
                                             "fix-login"))
        self.assertEqual(self.j(*self.P, "task", "show", "other")
                         ["comments"], [])

    def test_list_edit_delete(self):
        a = self.j(*self.P, "comment", "add", "fix-login", "a")
        self.j(*self.P, "comment", "add", "other", "b", "--author", "you")
        rows = self.j(*self.P, "comment", "list", "fix-login")["comments"]
        self.assertEqual([r["body"] for r in rows], ["a"])
        e = self.j(*self.P, "comment", "edit", str(a["id"]), "a2")
        self.assertEqual(e["body"], "a2")
        self.assertIsNotNone(e["edited"])
        d = self.j(*self.P, "comment", "delete", "#%d" % a["id"])
        self.assertTrue(d["deleted"])
        self.assertEqual(self.j(*self.P, "comment", "list", "fix-login")
                         ["comments"], [])
        self.pm_fail(*self.P, "comment", "delete", str(a["id"]))
        self.pm_fail(*self.P, "comment", "edit", "x", "y")

    def test_project_list_since_and_author(self):
        self.ok(*self.P, "comment", "add", "fix-login", "pm says")
        first = self.j(*self.P, "comment", "list", "--author", "you")
        self.assertEqual(first["comments"], [])
        mark = first["latest_event_id"]
        self.ok(*self.P, "comment", "add", "other", "do Y", "--author", "you")
        self.ok(*self.P, "comment", "add", "fix-login", "and Z",
                "--author", "you")
        new = self.j(*self.P, "comment", "list", "--author", "you",
                     "--since", str(mark))
        self.assertEqual([(c["slug"], c["body"]) for c in new["comments"]],
                         [("other", "do Y"), ("fix-login", "and Z")])
        self.assertTrue(all(c["event_id"] > mark for c in new["comments"]))
        again = self.j(*self.P, "comment", "list", "--author", "you",
                       "--since", str(new["latest_event_id"]))
        self.assertEqual(again["comments"], [])
        by_time = self.j(*self.P, "comment", "list", "--since",
                         "2000-01-01T00:00:00Z")
        self.assertEqual(len(by_time["comments"]), 3)
        _, err = self.pm_fail(*self.P, "comment", "list", "--since",
                              "yesterday")
        self.assertIn("event id or a UTC time", err)
        self.pm_fail(*self.P, "comment", "list", "fix-login", "--author",
                     "you")


class CommentEventsTest(CLITestCase):
    def test_each_event_has_task_author_and_comment(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "p")
        db.add_task(conn, "p", "t", "T")
        c = comments.add_comment(conn, "p", "t", "hi", author="worker")
        comments.edit_comment(conn, "p", c["id"], "hello")
        comments.delete_comment(conn, "p", c["id"])
        evs = [e for e in db.list_events(conn, "p")
               if e["kind"].startswith("comment_")]
        self.assertEqual(len(evs), 3)
        for e in evs:
            self.assertEqual(e["task_id"], "p--t")
            self.assertEqual(e["data"]["author"], "worker")
            self.assertEqual(e["data"]["comment"], c["id"])


class CommentAPITest(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.pm_comment = comments.add_comment(conn, "alpha", "api",
                                               "From the PM", author="pm")
        conn.close()

    def put(self, path, body):
        return self.request("PUT", path, body=body)

    def test_thread_has_comments_and_runs_with_verdicts(self):
        conn = db.connect()
        runs.start_run(conn, "alpha", "api", model="opus")
        runs.finish_run(conn, "alpha", "api", "failed", verdict="Redo X")
        conn.close()
        d = self.get("/api/comments/alpha/api")
        self.assertEqual([c["body"] for c in d["comments"]], ["From the PM"])
        self.assertEqual(d["runs"][0]["verdict"], "Redo X")
        self.error("GET", "/api/comments/alpha/nope", 404)
        self.error("GET", "/api/comments/nope/api", 404)

    def test_post_is_always_you(self):
        c = self.post("/api/comments/alpha/api", {"body": " Hi\nthere "},
                      status=201)
        self.assertEqual((c["author"], c["body"]), ("you", "Hi\nthere"))
        resp, data = self.request("POST", "/api/comments/alpha/api",
                                  body={"body": "x", "author": "pm"})
        self.assertEqual(resp.status, 400, data)
        resp, _ = self.request("POST", "/api/comments/alpha/api",
                               body={"body": "  "})
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/comments/alpha/api",
                               body={"body": "x" * (16 * 1024 + 1)})
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/comments/alpha/api",
                               body={"body": "x"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)

    def test_edit_and_delete_only_your_own(self):
        mine = self.post("/api/comments/alpha/api", {"body": "mine"},
                         status=201)
        resp, data = self.put("/api/comments/alpha/api/%d" % mine["id"],
                              {"body": "mine, edited"})
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data)["body"], "mine, edited")
        theirs = "/api/comments/alpha/api/%d" % self.pm_comment["id"]
        resp, _ = self.put(theirs, {"body": "hijack"})
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("DELETE", theirs)
        self.assertEqual(resp.status, 403)
        # The id must belong to the task in the path.
        resp, _ = self.put("/api/comments/alpha/ui/%d" % mine["id"],
                           {"body": "y"})
        self.assertEqual(resp.status, 404)
        resp, data = self.request("DELETE", "/api/comments/alpha/api/%d"
                                  % mine["id"])
        self.assertEqual(resp.status, 200, data)
        self.assertTrue(json.loads(data)["deleted"])
        resp, _ = self.request("DELETE", "/api/comments/alpha/api/%d"
                               % mine["id"])
        self.assertEqual(resp.status, 404)

    def test_tasks_carry_comment_count(self):
        self.post("/api/comments/alpha/api", {"body": "2nd"}, status=201)
        tasks = {t["slug"]: t for t in self.get("/api/tasks")["tasks"]}
        self.assertEqual(tasks["api"]["comment_count"], 2)
        self.assertEqual(tasks["ui"]["comment_count"], 0)
        self.assertEqual(tasks["docs"]["comment_count"], 0)
        one = self.get("/api/tasks/alpha/api")["task"]
        self.assertEqual(one["comment_count"], 2)

    def test_project_comments(self):
        d = self.get("/api/comments/alpha?author=pm")
        self.assertEqual([c["slug"] for c in d["comments"]], ["api"])
        d2 = self.get("/api/comments/alpha?since=%d" % d["latest_event_id"])
        self.assertEqual(d2["comments"], [])
        self.error("GET", "/api/comments/alpha?since=x", 400)


class ThreadUITest(unittest.TestCase):
    def test_modules_register_and_hook_the_sheet(self):
        feats = board_files.features()
        self.assertEqual(feats["task-comments"][:2], ("comments.js", 260))
        self.assertEqual(feats["comment-chips"][:2],
                         ("comment-chips.js", 261))
        self.assertIn("renderThread", feats["task-comments"][2])
        detail = board_files.read("detail.js")
        self.assertIn("if (ui.renderThread) ui.renderThread();", detail)

    def test_text_is_never_html(self):
        for name in ("comments.js", "comment-text.js", "comment-chips.js"):
            src = board_files.read(name)
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML",
                        "document.write", "DOMParser"):
                self.assertNotIn(bad, src, name)
        text = board_files.read("comment-text.js")
        # Only http(s) URLs become links (no javascript: hrefs).
        self.assertIn("https?:", text)
        self.assertRegex(text, r"node\.href = used")

    def test_box_has_a_name_shortcut_and_draft(self):
        src = board_files.read("comments.js")
        for part in ('"Add a comment"', "sessionStorage", "Meta+Enter",
                     "Control+Enter", '"Delete this comment?"',
                     '"role", "status"'):
            self.assertIn(part, src)
        self.assertIn("Task comments", board_files.page())

    def test_css_is_token_based(self):
        css = board_files.read("css/260-task-comments.css")
        self.assertNotRegex(re.sub(r"/\*.*?\*/", "", css, flags=re.S),
                            r"#[0-9a-fA-F]{3,8}\b|rgb\(")
        self.assertIn("44px", css)


if __name__ == "__main__":
    unittest.main()
