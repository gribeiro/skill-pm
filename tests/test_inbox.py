"""The Inbox: ``pmtool/inbox_feed.py`` (items from events), ``/api/inbox``,
``pm inbox`` and the board's Inbox page (inbox.js, inbox-view.js)."""
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from pmtool import (assistant, board_assets, comments, db, inbox_feed,
                    requests_store, runs, server)
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

P = "demo"


class FeedTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = os.path.join(self._tmp.name, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": path})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect(path)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, P, base="main")
        db.add_task(self.conn, P, "login", "Fix login")
        db.add_task(self.conn, P, "docs", "Write docs")

    def items(self, **kw):
        return {i["key"]: i for i in inbox_feed.build(self.conn, P, **kw)[0]}

    def tid(self, slug):
        return db.task_id(P, slug)


class ItemsTest(FeedTestCase):
    def test_plain_task_add_is_not_an_item(self):
        self.assertEqual(self.items(), {})

    def test_merge_groups_per_task_newest_first(self):
        comments.add_comment(self.conn, P, "login", "Split in two.",
                             author="pm")
        db.log_event(self.conn, P, "merge", self.tid("login"),
                     {"into": "main", "merge_sha": "abcdef123",
                      "tests": {"returncode": 0}})
        i = self.items()["task:login"]
        self.assertEqual((i["kind"], i["title"], i["task"], i["count"]),
                         ("merged", "Merged: Fix login", "login", 2))
        self.assertEqual(i["summary"],
                         "Merged Fix login into main (abcdef1), tests passed")
        self.assertEqual([e["kind"] for e in i["events"]],
                         ["merged", "comment"])
        self.assertEqual((i["importance"], i["unread"], i["new"]),
                         ("fyi", True, True))

    def test_review_and_owner_you_need_you(self):
        db.update_task(self.conn, P, "login", status="review")
        db.update_task(self.conn, P, "docs", owner="you")
        it = self.items()
        self.assertEqual(it["task:login"]["title"],
                         "Ready for your review: Fix login")
        self.assertEqual(it["task:login"]["summary"],
                         "Moved Fix login backlog → review")
        self.assertTrue(it["task:login"]["needs_you"])
        self.assertEqual(it["task:docs"]["kind"], "sent_to_you")
        self.assertEqual(it["task:docs"]["summary"],
                         "Updated Write docs: owner pm → you")
        # Once the task no longer needs you, the item is for your information.
        db.update_task(self.conn, P, "docs", owner="worker")
        self.assertEqual(self.items()["task:docs"]["importance"], "fyi")

    def test_blocked_escalation_is_fyi(self):
        db.update_task(self.conn, P, "login", status="blocked",
                       owner="worker", notes="Which provider?")
        self.assertTrue(self.items()["task:login"]["needs_you"])
        db.update_task(self.conn, P, "docs", status="blocked", owner="pm")
        self.assertFalse(self.items()["task:docs"]["needs_you"])

    def test_board_edits_and_your_comments_are_not_items(self):
        before = db.get_task(self.conn, P, "login")
        db.update_task(self.conn, P, "login", owner="you")
        db.log_event(self.conn, P, "board_edit", before["id"],
                     {"source": "local-board", "fields": {"owner": "you"}})
        comments.add_comment(self.conn, P, "docs", "Mine.", author="you")
        db.add_task(self.conn, P, "qa-x", "Board bug", labels=["qa", "bug"],
                    source="local-board")
        self.assertEqual(self.items(), {})

    def test_failed_run_sent_back_qa_bug_veto(self):
        runs.start_run(self.conn, P, "login", model="opus")
        runs.finish_run(self.conn, P, "login", "failed",
                        verdict="tests fail")
        db.update_task(self.conn, P, "docs", status="review")
        db.update_task(self.conn, P, "docs", status="in_progress")
        db.add_task(self.conn, P, "qa-bug", "Logo overlaps",
                    labels=["qa", "bug"])
        it = self.items()
        self.assertEqual(it["task:login"]["title"], "Run failed: Fix login")
        self.assertTrue(it["task:login"]["summary"].startswith(
            "Run 1 on Fix login finished: failed — tests fail"))
        self.assertEqual(it["task:docs"]["kind"], "sent_back")
        self.assertEqual(it["task:qa-bug"]["title"],
                         "QA bug filed: Logo overlaps")
        db.log_event(self.conn, P, "plugin_veto", self.tid("login"),
                     {"plugin": "guard", "action": "merge",
                      "reason": "no ticket"})
        self.assertEqual(self.items()["task:login"]["summary"],
                         "Plugin guard refused the merge of Fix login: "
                         "no ticket")

    def test_project_level_items(self):
        db.add_sprint(self.conn, P, "S1")
        db.start_sprint(self.conn, P, "S1")
        db.update_task(self.conn, P, "login", sprint="S1", status="done")
        db.close_sprint(self.conn, P, "S1")
        db.log_event(self.conn, P, "push_failed", None,
                     {"branch": "main", "remote": "origin",
                      "error": "denied"})
        db.log_event(self.conn, P, "squad_exit", None,
                     {"squad": "web", "stop_reason": "budget"})
        db.log_event(self.conn, P, "squad_exit", None,
                     {"squad": "core", "stop_reason": "end_turn"})
        db.log_event(self.conn, P, "project_rename", None,
                     {"from": "old", "to": P})
        it = self.items()
        closed = [i for i in it.values() if i["kind"] == "sprint_closed"][0]
        self.assertEqual(closed["title"], "Sprint closed: S1")
        self.assertTrue(closed["summary"].startswith("S1 closed: 1 done"))
        self.assertEqual(it["push"]["title"],
                         "Push failed: auto-push is paused")
        self.assertTrue(it["push"]["needs_you"])
        self.assertEqual(it["squad:web"]["title"], "Squad web needs a resume")
        self.assertNotIn("squad:core", it)
        self.assertIn("Project renamed from old to demo",
                      [i["summary"] for i in it.values()])
        db.log_event(self.conn, P, "push_resumed", None, {})
        self.assertFalse(self.items()["push"]["needs_you"])

    def test_requests(self):
        r = requests_store.add_request(self.conn, P, "Add dark screenshots")
        self.assertEqual(self.items(), {})  # your own request
        assistant.record_questions(self.conn, P, r["id"], {"questions": [{
            "header": "Where", "question": "Which section?",
            "options": [{"label": "A", "description": "a"},
                        {"label": "B", "description": "b"}]}]})
        i = self.items()["request:%d" % r["id"]]
        self.assertEqual(i["title"],
                         "The assistant asked you: Add dark screenshots")
        self.assertEqual(i["summary"],
                         "The PM assistant asked you about request %d"
                         % r["id"])
        self.assertTrue(i["needs_you"])
        requests_store.update_request(self.conn, P, r["id"],
                                      status="declined")
        i = self.items()["request:%d" % r["id"]]
        self.assertEqual((i["title"], i["needs_you"]),
                         ("Closed by the PM: Add dark screenshots", False))

    def test_deleted_task_drops_its_item(self):
        db.update_task(self.conn, P, "login", status="review")
        db.delete_task(self.conn, P, "login")
        self.assertEqual(self.items(), {})


class StateTest(FeedTestCase):
    def setUp(self):
        super().setUp()
        db.update_task(self.conn, P, "login", status="review")
        db.update_task(self.conn, P, "docs", owner="you")

    def test_read_until_a_newer_event(self):
        inbox_feed.set_read(self.conn, P, "task:login")
        i = self.items()["task:login"]
        self.assertFalse(i["unread"])
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            comments.add_comment(self.conn, P, "login", "Hi", author="pm")
        self.assertTrue(self.items()["task:login"]["unread"])
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:05Z"):
            inbox_feed.set_read(self.conn, P, "task:login")
        self.assertFalse(self.items(now="2099-01-01T00:00:06Z")
                         ["task:login"]["unread"])
        inbox_feed.set_read(self.conn, P, "task:login", read=False)
        self.assertTrue(self.items()["task:login"]["unread"])

    def test_read_all_and_counts(self):
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["unread"], out["needs_you"], out["new"]),
                         (2, 2, 2))
        self.assertEqual(sorted(inbox_feed.read_all(self.conn, P)),
                         ["task:docs", "task:login"])
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["unread"], len(out["items"])), (0, 2))
        self.assertEqual(inbox_feed.inbox(self.conn, P, unread=True)["items"],
                         [])
        inbox_feed.read_all(self.conn, P, read=False)
        self.assertEqual(inbox_feed.inbox(self.conn, P)["unread"], 2)

    def test_seen_marks_new_only(self):
        from pmtool import inbox
        inbox.set_last_seen(self.conn, P)
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["new"], out["unread"]), (0, 2))

    def test_snooze_until_time(self):
        inbox_feed.snooze(self.conn, P, "task:login",
                          until="2099-01-01T00:00:00Z")
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual([i["key"] for i in out["items"]], ["task:docs"])
        self.assertEqual(out["snoozed"], 1)
        self.assertEqual([i["key"] for i in inbox_feed.inbox(
            self.conn, P, snoozed=True)["items"]], ["task:login"])
        # Back at its time.
        self.assertFalse(self.items(now="2099-01-01T00:00:01Z")
                         ["task:login"]["snoozed"])
        inbox_feed.snooze(self.conn, P, "task:login", until=None)
        self.assertFalse(self.items()["task:login"]["snoozed"])

    def test_snooze_until_change(self):
        inbox_feed.snooze(self.conn, P, "task:login", until_change=True)
        self.assertTrue(self.items()["task:login"]["snoozed"])
        # Any new event on the task (even one that isn't an item) brings it back.
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            db.log_event(self.conn, P, "note", self.tid("login"),
                         {"text": "x"})
        i = self.items()["task:login"]
        self.assertFalse(i["snoozed"])
        self.assertIsNone(i["snoozed_until"])

    def test_unknown_key(self):
        with self.assertRaises(KeyError):
            inbox_feed.set_read(self.conn, P, "task:nope")
        with self.assertRaises(ValueError):
            inbox_feed.snooze(self.conn, P, "has space", until_change=True)

    def test_paging(self):
        out = inbox_feed.inbox(self.conn, P, limit=1)
        self.assertEqual((len(out["items"]), out["more"]), (1, True))
        rest = inbox_feed.inbox(self.conn, P,
                                before=out["items"][0]["event_id"])
        self.assertEqual([i["key"] for i in rest["items"]], ["task:login"])


class InboxAPITest(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.update_task(conn, "alpha", "api", status="review")
        comments.add_comment(conn, "alpha", "ui", "Look at this", author="pm")
        conn.close()

    def test_get(self):
        d = self.get("/api/inbox?project=alpha")
        self.assertEqual(set(d) >= {"items", "unread", "needs_you",
                                    "last_seen"}, True)
        self.assertEqual((d["unread"], d["needs_you"]), (2, 1))
        self.assertEqual([i["key"] for i in d["items"]],
                         ["task:ui", "task:api"])
        self.assertEqual(self.get("/api/inbox?project=alpha&limit=1")
                         ["more"], True)
        self.error("GET", "/api/inbox", 400)
        self.error("GET", "/api/inbox?project=nope", 404)
        self.error("GET", "/api/inbox?project=alpha&unread=x", 400)
        self.error("GET", "/api/inbox?project=alpha&before=x", 400)

    def test_read_snooze_seen(self):
        r = self.post("/api/inbox/read", {"project": "alpha",
                                          "key": "task:api"})
        self.assertEqual(r, {"read": True, "keys": ["task:api"]})
        d = self.get("/api/inbox?project=alpha&unread=1")
        self.assertEqual([i["key"] for i in d["items"]], ["task:ui"])
        r = self.post("/api/inbox/read", {"project": "alpha", "all": True})
        self.assertEqual(r["keys"], ["task:ui"])
        self.post("/api/inbox/read", {"project": "alpha", "key": "task:ui",
                                      "read": False})
        self.assertEqual(self.get("/api/inbox?project=alpha")["unread"], 1)
        s = self.post("/api/inbox/snooze", {"project": "alpha",
                                            "key": "task:ui",
                                            "until_change": True})
        self.assertEqual(s["state"]["snoozed_until"], inbox_feed.UNTIL_CHANGE)
        d = self.get("/api/inbox?project=alpha")
        self.assertEqual(([i["key"] for i in d["items"]], d["snoozed"]),
                         (["task:api"], 1))
        self.post("/api/inbox/snooze", {"project": "alpha", "key": "task:ui",
                                        "until": None})
        self.post("/api/inbox/snooze", {"project": "alpha", "key": "task:ui",
                                        "until": "2099-01-01T00:00:00Z"})
        seen = self.post("/api/inbox/seen", {"project": "alpha"})
        self.assertGreater(seen["last_event_id"], 0)
        self.assertEqual(self.get("/api/inbox?project=alpha")["last_seen"],
                         seen["last_seen"])

    def test_write_errors(self):
        def bad(body, status=400):
            resp, data = self.request("POST", "/api/inbox/read", body=body)
            self.assertEqual(resp.status, status, data)
        bad({"key": "task:api"})
        bad({"project": "alpha"})
        bad({"project": "alpha", "key": "task:api", "read": "yes"})
        bad({"project": "alpha", "key": "task:api", "extra": 1})
        bad({"project": "alpha", "key": "task:nope"}, 404)
        bad({"project": "alpha", "key": "a b"})
        resp, _ = self.request("POST", "/api/inbox/snooze",
                               body={"project": "alpha", "key": "task:api"})
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/inbox/snooze", body={
            "project": "alpha", "key": "task:api", "until": "tomorrow"})
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/inbox/seen",
                               body={"project": "alpha"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)

    def test_inbox_page_is_served(self):
        resp, body = self.request("GET", "/inbox?project=alpha")
        self.assertEqual(resp.status, 200)
        self.assertIn(b"/modules.js", body)
        resp, _ = self.request("GET", "/inbox/")
        self.assertEqual(resp.status, 200)
        resp, _ = self.request("GET", "/inboxes")
        self.assertEqual(resp.status, 404)


class InboxCLITest(CLITestCase):
    A = ("-p", P)

    def setUp(self):
        super().setUp()
        self.ok(*self.A, "task", "add", "login", "Fix login")
        self.ok(*self.A, "task", "update", "login", "--owner", "you")
        self.ok(*self.A, "comment", "add", "login", "Which provider?")

    def test_list_read_snooze(self):
        out = self.ok(*self.A, "inbox")
        self.assertIn("1 unread, 1 need you", out)
        self.assertIn("Needs you:", out)
        self.assertIn("key: task:login", out)
        d = self.j(*self.A, "inbox", "--unread")
        self.assertEqual([i["key"] for i in d["items"]], ["task:login"])
        self.ok(*self.A, "inbox", "read", "task:login")
        self.assertEqual(self.j(*self.A, "inbox", "--unread")["items"], [])
        self.ok(*self.A, "inbox", "read", "--all", "--unread")
        self.assertEqual(self.j(*self.A, "inbox")["unread"], 1)
        out = self.ok(*self.A, "inbox", "snooze", "task:login", "--until",
                      "2h")
        self.assertIn("snoozed until 20", out)
        self.assertEqual(self.j(*self.A, "inbox")["items"], [])
        self.assertIn("(snoozed until", self.ok(*self.A, "inbox",
                                                "--snoozed"))
        self.ok(*self.A, "inbox", "snooze", "task:login", "--clear")
        self.ok(*self.A, "inbox", "snooze", "task:login", "--until-change")
        self.assertEqual(self.j(*self.A, "inbox")["snoozed"], 1)
        self.assertIn("inbox seen", self.ok(*self.A, "inbox", "seen"))

    def test_errors(self):
        self.pm_fail(*self.A, "inbox", "read")
        self.pm_fail(*self.A, "inbox", "read", "task:nope")
        self.pm_fail(*self.A, "inbox", "snooze", "task:login")
        self.pm_fail(*self.A, "inbox", "snooze", "task:login", "--until",
                     "soon")


class InboxBoardTest(unittest.TestCase):
    def test_modules_register(self):
        f = board_files.features()
        self.assertEqual(f["inbox"][0], "inbox.js")
        self.assertEqual(f["inbox-view"][0], "inbox-view.js")
        self.assertIn("renderOrder: 990", f["inbox"][2])
        # The title's count goes on after every view set its title.
        self.assertEqual(board_files.chain("render")[-1], "inbox")

    def test_page_route_is_discovered(self):
        self.assertIn("/inbox", board_assets.page_routes())
        self.assertTrue(server._is_page_route("/inbox"))
        self.assertFalse(server._is_page_route("/inbox.js"))
        route = board_files.read("route.js")
        self.assertIn("export function pageRoute", route)

    def test_shortcuts_css_and_text(self):
        page = board_files.page()
        for text in ("Open the Inbox", "Mark all read", "Snooze: 1 hour"):
            self.assertIn(text, page)
        css = board_files.css()
        self.assertIn("html.view-inbox main .wrap > :not(#inbox-view)", css)
        self.assertIn(".inbox-item[data-unread=\"true\"] .inbox-dot", css)
        view = board_files.read("inbox-view.js")
        self.assertNotIn("innerHTML", view)
        self.assertIn('"Unread: "', view)  # not colour alone
        for key in ('"Until it changes"', '"Until tomorrow morning"',
                    '"For 1 hour"'):
            self.assertIn(key, view)
        js = board_files.read("inbox.js")
        self.assertIn('pageRoute("inbox", "/inbox");', js)
        self.assertRegex(js, r'registerCommand\(\{ id: "go:inbox"')

    def test_sentences_match_the_feed(self):
        # The Python sentences reuse the Activity feed's wording.
        feed = board_files.read("feed.js")
        for frag in ('" commented on "', '" failed; auto-push is paused"',
                     '" closed: "', '"Moved "'):
            self.assertIn(frag, feed)
        req = board_files.read("requests.js")
        self.assertIn("The PM assistant asked you about request ", req)
        self.assertEqual(inbox_feed.duration(3725), "1h 2m")


if __name__ == "__main__":
    unittest.main()
