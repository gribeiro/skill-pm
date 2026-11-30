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


def merge(conn, slug, **data):
    d = {"into": "main", "merge_sha": "abcdef123",
         "tests": {"returncode": 0}}
    d.update(data)
    return db.log_event(conn, P, "merge", db.task_id(P, slug), d)


class SectionsTest(FeedTestCase):
    """Which section each kind lands in, and what is left out."""

    def sec(self, key, **kw):
        return self.items(**kw)[key]["section"]

    def test_plain_task_add_is_not_an_item(self):
        self.assertEqual(self.items(), {})

    def test_waiting_on_you(self):
        db.update_task(self.conn, P, "login", status="review", owner="you")
        db.update_task(self.conn, P, "docs", owner="you")
        it = self.items()
        i = it["task:login"]
        self.assertEqual((i["section"], i["kind"], i["title"], i["summary"]),
                         ("waiting", "review", "Ready for your review: "
                          "Fix login", "Moved Fix login backlog → review; "
                          "owner pm → you"))
        self.assertEqual(i["since"], i["time"])
        self.assertEqual((it["task:docs"]["kind"], it["task:docs"]["title"]),
                         ("sent_to_you", "Sent to you: Write docs"))
        # It goes away by itself once the task no longer needs you, read
        # or not.
        db.update_task(self.conn, P, "docs", owner="worker")
        self.assertNotIn("task:docs", self.items())
        self.assertEqual(inbox_feed.inbox(self.conn, P)["waiting"], 1)

    def test_one_item_per_task_with_why(self):
        db.update_task(self.conn, P, "login", status="review")
        comments.add_comment(self.conn, P, "login", "Look", author="pm")
        db.update_task(self.conn, P, "login", status="blocked",
                       owner="worker", notes="Which provider?")
        i = self.items()["task:login"]
        self.assertEqual((i["section"], i["title"], i["summary"]),
                         ("waiting", "Blocked: Fix login",
                          "Blocked: Which provider?"))
        db.update_task(self.conn, P, "docs", status="blocked", owner="pm")
        self.assertNotIn("task:docs", self.items())  # waits on the PM

    def test_problems_and_their_resolution(self):
        runs.start_run(self.conn, P, "login", model="opus")
        runs.finish_run(self.conn, P, "login", "failed",
                        verdict="tests fail")
        db.add_task(self.conn, P, "qa-bug", "Logo overlaps",
                    labels=["qa", "bug"])
        db.log_event(self.conn, P, "squad_exit", None,
                     {"squad": "web", "stop_reason": "budget"})
        db.log_event(self.conn, P, "squad_exit", None,
                     {"squad": "core", "stop_reason": "end_turn"})
        it = self.items()
        self.assertEqual(it["task:login"]["title"], "Run failed: Fix login")
        self.assertEqual(it["task:qa-bug"]["title"],
                         "QA bug filed: Logo overlaps")
        self.assertEqual(it["task:qa-bug"]["summary"],
                         "P1, backlog, owner pm")
        self.assertEqual(it["squad:web"]["title"], "Squad web needs a resume")
        self.assertNotIn("squad:core", it)
        for k in ("task:login", "task:qa-bug", "squad:web"):
            self.assertEqual(it[k]["section"], "problems")
        # Resolved: a run that went fine, the bug fixed, the squad resumed.
        runs.start_run(self.conn, P, "login", model="opus")
        runs.finish_run(self.conn, P, "login", "ok")
        db.update_task(self.conn, P, "qa-bug", status="done")
        db.log_event(self.conn, P, "squad_resume", None, {"squad": "web"})
        it = self.items()
        for k in ("task:login", "task:qa-bug", "squad:web"):
            self.assertNotIn(k, it)
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual(out["summary"]["counts"]["resolved"], 3)
        self.assertIn("3 problems resolved", out["summary"]["text"])

    def test_failed_run_then_merged_is_resolved(self):
        runs.start_run(self.conn, P, "login", model="opus")
        runs.finish_run(self.conn, P, "login", "abandoned")
        self.assertEqual(self.items()["task:login"]["kind"], "run_failed")
        merge(self.conn, "login")
        it = self.items()
        self.assertNotIn("task:login", it)
        self.assertEqual(it["nosprint:merged"]["members"][0]["task"],
                         "login")

    def test_plugin_veto_until_the_merge(self):
        db.log_event(self.conn, P, "plugin_veto", self.tid("login"),
                     {"plugin": "guard", "action": "merge",
                      "reason": "no ticket"})
        i = self.items()["task:login"]
        self.assertEqual((i["section"], i["summary"]),
                         ("problems", "Plugin guard refused the merge of "
                          "Fix login: no ticket"))
        merge(self.conn, "login")
        self.assertNotIn("task:login", self.items())

    def test_push_paused_then_failed_then_resolved(self):
        db.log_event(self.conn, P, "push_failed", None,
                     {"branch": "main", "remote": "origin",
                      "error": "denied"})
        i = self.items()["push"]
        self.assertEqual((i["section"], i["title"]),
                         ("waiting", "Push failed: auto-push is paused"))
        db.log_event(self.conn, P, "push_resumed", None, {})
        i = self.items()["push"]
        self.assertEqual((i["section"], i["title"]),
                         ("problems", "Push failed"))
        db.log_event(self.conn, P, "push", None, {"branch": "main"})
        self.assertNotIn("push", self.items())

    def test_results_and_summary_kinds(self):
        db.add_sprint(self.conn, P, "S1")
        db.start_sprint(self.conn, P, "S1")
        db.update_task(self.conn, P, "login", sprint="S1", status="done")
        merge(self.conn, "login")
        db.close_sprint(self.conn, P, "S1")
        db.add_task(self.conn, P, "qa-run", "QA the board", labels=["qa"])
        merge(self.conn, "qa-run")
        comments.add_comment(self.conn, P, "docs", "Split it.", author="pm")
        comments.add_comment(self.conn, P, "docs", "Done.", author="worker")
        db.update_task(self.conn, P, "docs", status="review")
        db.update_task(self.conn, P, "docs", status="in_progress")
        db.log_event(self.conn, P, "project_rename", None,
                     {"from": "old", "to": P})
        it = self.items()
        r = it["sprint:S1:merged"]
        self.assertEqual((r["section"], r["kind"], r["title"], r["count"]),
                         ("results", "rollup", "S1: 1 task merged", 1))
        self.assertTrue(r["summary"].startswith("S1 closed: 1 done"))
        self.assertEqual(it["task:qa-run"]["title"],
                         "QA report ready: QA the board")
        self.assertEqual(it["task:qa-run"]["section"], "results")
        # Sprint started, comments, sent back and the rename are no items.
        self.assertEqual(sorted(it), ["sprint:S1:merged", "task:qa-run"])
        s = inbox_feed.inbox(self.conn, P)["summary"]
        for k, n in (("comment_pm", 1), ("comment_worker", 1),
                     ("sent_back", 1), ("project_renamed", 1),
                     ("sprint_started", 1)):
            self.assertEqual(s["counts"][k], n, k)
        self.assertTrue(s["text"].startswith(
            "1 comment from the PM, 1 comment from a worker, 1 task sent "
            "back after review, 1 sprint started, 1 project rename and "))
        self.assertTrue(s["text"].endswith(" in the last 7 days."))
        self.assertEqual(s["title"], "%d other updates" % s["total"])

    def test_requests(self):
        r = requests_store.add_request(self.conn, P, "Add dark screenshots")
        self.assertEqual(self.items(), {})  # your own request
        assistant.record_questions(self.conn, P, r["id"], {"questions": [{
            "header": "Where", "question": "Which section?",
            "options": [{"label": "A", "description": "a"},
                        {"label": "B", "description": "b"}]}]})
        key = "request:%d" % r["id"]
        i = self.items()[key]
        self.assertEqual((i["section"], i["title"]),
                         ("waiting", "The assistant asked you: Add dark "
                          "screenshots"))
        self.assertEqual(i["summary"],
                         "The PM assistant asked you about request %d"
                         % r["id"])
        requests_store.add_message(self.conn, P, r["id"], "Section A")
        self.assertEqual(self.items()[key]["section"], "results")
        requests_store.update_request(self.conn, P, r["id"],
                                      status="declined")
        i = self.items()[key]
        self.assertEqual((i["title"], i["section"]),
                         ("Closed by the PM: Add dark screenshots",
                          "results"))

    def test_deleted_task_drops_its_item(self):
        db.update_task(self.conn, P, "login", status="review")
        db.delete_task(self.conn, P, "login")
        self.assertEqual(self.items(), {})


class RollupTest(FeedTestCase):
    def setUp(self):
        super().setUp()
        for name in ("S1", "S2", "S3", "S4"):
            db.add_sprint(self.conn, P, name)
        for slug, sprint in (("a1", "S1"), ("b1", "S2"), ("b2", "S2"),
                             ("c1", "S3"), ("d1", "S4"), ("d2", "S4"),
                             ("d3", "S4")):
            db.add_task(self.conn, P, slug, "Task " + slug, sprint=sprint)
        db.add_task(self.conn, P, "loose", "No sprint task")

    def test_one_rollup_per_sprint(self):
        for slug in ("d1", "d2", "loose"):
            merge(self.conn, slug)
        merge(self.conn, "d3", warnings=["slow"])
        it = self.items()
        r = it["sprint:S4:merged"]
        self.assertEqual((r["title"], r["count"], r["unread"]),
                         ("S4: 3 tasks merged, 1 with warnings", 3, True))
        self.assertEqual([m["task"] for m in r["members"]],
                         ["d3", "d2", "d1"])
        self.assertEqual([m["warnings"] for m in r["members"]],
                         [True, False, False])
        self.assertEqual(it["nosprint:merged"]["title"],
                         "No sprint: 1 task merged")
        # Merged tasks live only in their roll-up.
        self.assertFalse([k for k in it if k.startswith("task:")])
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["unread"], out["waiting"]), (2, 0))
        self.assertEqual([s["id"] for s in out["sections"]], ["results"])

    def test_sprint_names_with_spaces(self):
        db.add_sprint(self.conn, P, "Sprint 9")
        db.update_task(self.conn, P, "a1", sprint="Sprint 9")
        merge(self.conn, "a1")
        self.assertEqual(inbox_feed.rollup_key("Sprint 9"),
                         "sprint:Sprint_9:merged")
        inbox_feed.set_read(self.conn, P, "sprint:Sprint_9:merged")
        self.assertFalse(self.items()["sprint:Sprint_9:merged"]["unread"])

    def test_new_merge_makes_a_read_rollup_unread(self):
        merge(self.conn, "d1")
        inbox_feed.set_read(self.conn, P, "sprint:S4:merged")
        r = self.items()["sprint:S4:merged"]
        self.assertEqual((r["unread"], r["new_count"]), (False, 0))
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            merge(self.conn, "d2")
            merge(self.conn, "d3")
        r = self.items(now="2099-01-01T00:00:01Z")["sprint:S4:merged"]
        self.assertEqual((r["unread"], r["new_count"], r["count"]),
                         (True, 2, 3))
        self.assertEqual([m["unread"] for m in r["members"]],
                         [True, True, False])
        # Unread clears the members too; read again reads them all.
        inbox_feed.set_read(self.conn, P, "sprint:S4:merged", read=False)
        r = self.items(now="2099-01-01T00:00:01Z")["sprint:S4:merged"]
        self.assertTrue(all(m["unread"] for m in r["members"]))
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:05Z"):
            inbox_feed.set_read(self.conn, P, "sprint:S4:merged")
        self.assertFalse(self.items(now="2099-01-01T00:00:06Z")
                         ["sprint:S4:merged"]["unread"])

    def test_old_task_keys_still_count_as_read(self):
        merge(self.conn, "d1")
        merge(self.conn, "d2")
        # Read before roll-ups existed, under the task's own key.
        from pmtool import inbox as store
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            store.mark_read(self.conn, P, "task:d1")
            store.mark_read(self.conn, P, "task:d2")
        self.assertFalse(self.items(now="2099-01-01T00:00:01Z")
                         ["sprint:S4:merged"]["unread"])

    def test_snooze_until_a_new_merge(self):
        merge(self.conn, "d1")
        inbox_feed.snooze(self.conn, P, "sprint:S4:merged",
                          until_change=True)
        self.assertTrue(self.items()["sprint:S4:merged"]["snoozed"])
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            merge(self.conn, "d2")
        self.assertFalse(self.items(now="2099-01-01T00:00:01Z")
                         ["sprint:S4:merged"]["snoozed"])

    def test_closed_sprints_age_out(self):
        for slug, sprint in (("a1", "S1"), ("b1", "S2"), ("b2", "S2"),
                             ("c1", "S3"), ("d1", "S4")):
            merge(self.conn, slug)
        for name in ("S1", "S2", "S3"):
            db.start_sprint(self.conn, P, name)
            for t in db.list_tasks(self.conn, P):
                if t["sprint"] == name:
                    db.update_task(self.conn, P, t["slug"], status="done")
            db.close_sprint(self.conn, P, name)
        it = self.items()
        self.assertIn("sprint:S2:merged", it)
        self.assertIn("sprint:S3:merged", it)
        self.assertIn("sprint:S4:merged", it)
        self.assertNotIn("sprint:S1:merged", it)
        e = it[inbox_feed.EARLIER]
        self.assertEqual((e["title"], e["summary"], e["unread"]),
                         ("Earlier sprints: 1 task merged", "S1", False))
        self.assertNotIn(inbox_feed.EARLIER, inbox_feed.read_all(self.conn, P))


class StateTest(FeedTestCase):
    def setUp(self):
        super().setUp()
        db.update_task(self.conn, P, "login", status="review", owner="you")
        db.add_task(self.conn, P, "bug", "A bug", labels=["qa", "bug"])

    def test_read_until_a_newer_event(self):
        inbox_feed.set_read(self.conn, P, "task:bug")
        self.assertFalse(self.items()["task:bug"]["unread"])
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            runs.start_run(self.conn, P, "bug", model="opus")
            runs.finish_run(self.conn, P, "bug", "failed")
        self.assertTrue(self.items()["task:bug"]["unread"])
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:05Z"):
            inbox_feed.set_read(self.conn, P, "task:bug")
        self.assertFalse(self.items(now="2099-01-01T00:00:06Z")
                         ["task:bug"]["unread"])
        inbox_feed.set_read(self.conn, P, "task:bug", read=False)
        self.assertTrue(self.items()["task:bug"]["unread"])

    def test_counts_and_read_all_keep_what_waits(self):
        comments.add_comment(self.conn, P, "bug", "Hi", author="pm")
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["waiting"], out["needs_you"], out["unread"],
                          out["new"]), (1, 1, 2, 2))
        self.assertEqual([(s["id"], s["count"]) for s in out["sections"]],
                         [("waiting", 1), ("problems", 1)])
        # The comment is only in the summary line.
        self.assertEqual(out["summary"]["counts"]["comment_pm"], 1)
        self.assertEqual(inbox_feed.read_all(self.conn, P), ["task:bug"])
        out = inbox_feed.inbox(self.conn, P)
        self.assertEqual((out["unread"], out["waiting"], len(out["items"])),
                         (1, 1, 2))
        self.assertEqual([i["key"] for i in inbox_feed.inbox(
            self.conn, P, unread=True)["items"]], ["task:login"])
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
        self.assertEqual([i["key"] for i in out["items"]], ["task:bug"])
        self.assertEqual((out["snoozed"], out["waiting"]), (1, 0))
        self.assertEqual([i["key"] for i in inbox_feed.inbox(
            self.conn, P, snoozed=True)["items"]], ["task:login"])
        self.assertFalse(self.items(now="2099-01-01T00:00:01Z")
                         ["task:login"]["snoozed"])
        inbox_feed.snooze(self.conn, P, "task:login", until=None)
        self.assertFalse(self.items()["task:login"]["snoozed"])

    def test_snooze_until_change(self):
        inbox_feed.snooze(self.conn, P, "task:login", until_change=True)
        self.assertTrue(self.items()["task:login"]["snoozed"])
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
        self.assertEqual(out["items"][0]["key"], "task:login")  # section 1
        rest = inbox_feed.inbox(self.conn, P,
                                before=out["items"][0]["event_id"])
        self.assertEqual([i["key"] for i in rest["items"]], ["task:bug"])


class InboxAPITest(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.update_task(conn, "alpha", "api", status="review", owner="you")
        comments.add_comment(conn, "alpha", "ui", "Look at this", author="pm")
        db.add_task(conn, "alpha", "bug", "A bug", labels=["qa", "bug"])
        conn.close()

    def test_get(self):
        d = self.get("/api/inbox?project=alpha")
        self.assertTrue(set(d) >= {"items", "sections", "summary", "waiting",
                                   "unread", "needs_you", "last_seen"})
        self.assertEqual((d["waiting"], d["unread"]), (1, 2))
        self.assertEqual([i["key"] for i in d["items"]],
                         ["task:api", "task:bug"])
        self.assertEqual([(s["id"], s["title"]) for s in d["sections"]],
                         [("waiting", "Waiting on you"),
                          ("problems", "Failures and QA bugs")])
        self.assertEqual(d["summary"]["counts"].get("comment_pm"), 1)
        self.assertEqual(self.get("/api/inbox?project=alpha&limit=1")
                         ["more"], True)
        self.error("GET", "/api/inbox", 400)
        self.error("GET", "/api/inbox?project=nope", 404)
        self.error("GET", "/api/inbox?project=alpha&unread=x", 400)
        self.error("GET", "/api/inbox?project=alpha&before=x", 400)

    def test_read_snooze_seen(self):
        r = self.post("/api/inbox/read", {"project": "alpha",
                                          "key": "task:bug"})
        self.assertEqual(r, {"read": True, "keys": ["task:bug"]})
        d = self.get("/api/inbox?project=alpha&unread=1")
        self.assertEqual([i["key"] for i in d["items"]], ["task:api"])
        self.post("/api/inbox/read", {"project": "alpha", "key": "task:bug",
                                      "read": False})
        r = self.post("/api/inbox/read", {"project": "alpha", "all": True})
        self.assertEqual(r["keys"], ["task:bug"])  # not what waits on you
        s = self.post("/api/inbox/snooze", {"project": "alpha",
                                            "key": "task:api",
                                            "until_change": True})
        self.assertEqual(s["state"]["snoozed_until"], inbox_feed.UNTIL_CHANGE)
        d = self.get("/api/inbox?project=alpha")
        self.assertEqual(([i["key"] for i in d["items"]], d["snoozed"],
                          d["waiting"]), (["task:bug"], 1, 0))
        self.post("/api/inbox/snooze", {"project": "alpha", "key": "task:api",
                                        "until": None})
        self.post("/api/inbox/snooze", {"project": "alpha", "key": "task:api",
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
        self.ok(*self.A, "task", "add", "bug", "A bug", "--label", "qa",
                "--label", "bug")

    def test_list_read_snooze(self):
        out = self.ok(*self.A, "inbox")
        self.assertIn("1 waiting on you, 2 unread", out)
        self.assertIn("Waiting on you (1):", out)
        self.assertIn("Failures and QA bugs (1):", out)
        self.assertIn("key: task:login", out)
        self.assertRegex(out, r"\n\d+ other updates?: ")
        d = self.j(*self.A, "inbox", "--unread")
        self.assertEqual([i["key"] for i in d["items"]],
                         ["task:login", "task:bug"])
        self.assertEqual(d["waiting"], 1)
        self.assertEqual(d["sections"][0]["items"][0]["section"], "waiting")
        self.ok(*self.A, "inbox", "read", "--all")
        self.assertEqual([i["key"] for i in self.j(
            *self.A, "inbox", "--unread")["items"]], ["task:login"])
        self.ok(*self.A, "inbox", "read", "--all", "--unread")
        self.assertEqual(self.j(*self.A, "inbox")["unread"], 2)
        out = self.ok(*self.A, "inbox", "snooze", "task:login", "--until",
                      "2h")
        self.assertIn("snoozed until 20", out)
        out = self.ok(*self.A, "inbox")
        self.assertIn("Nothing is waiting on you.", out)
        self.assertIn("(snoozed until", self.ok(*self.A, "inbox",
                                                "--snoozed"))
        self.ok(*self.A, "inbox", "snooze", "task:login", "--clear")
        self.ok(*self.A, "inbox", "snooze", "task:login", "--until-change")
        self.assertEqual(self.j(*self.A, "inbox")["snoozed"], 1)
        self.assertIn("inbox seen", self.ok(*self.A, "inbox", "seen"))

    def test_rollup_members(self):
        self.ok(*self.A, "task", "add", "m1", "Merged one")
        conn = db.connect()
        merge(conn, "m1")
        conn.close()
        out = self.ok(*self.A, "inbox", "--tasks")
        self.assertIn("No sprint: 1 task merged", out)
        self.assertIn("      m1 Merged one", out)
        self.assertNotIn("m1 Merged one", self.ok(*self.A, "inbox"))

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
        self.assertIn('.inbox-item[data-unread="true"] > .inbox-line '
                      '.inbox-dot', css)
        view = board_files.read("inbox-view.js")
        rows = board_files.read("inbox-rows.js")
        for src in (view, rows):
            self.assertNotIn("innerHTML", src)
        self.assertIn('"Unread: "', rows)  # not colour alone
        for key in ('"Until it changes"', '"Until tomorrow morning"',
                    '"For 1 hour"'):
            self.assertIn(key, view)
        js = board_files.read("inbox.js")
        self.assertIn('pageRoute("inbox", "/inbox");', js)
        self.assertRegex(js, r'registerCommand\(\{ id: "go:inbox"')

    def test_sections_rollups_and_summary_on_the_page(self):
        f = board_files.features()
        self.assertEqual(f["inbox-rows"][0], "inbox-rows.js")
        view = board_files.read("inbox-view.js")
        for text in ('"Waiting on you"', '"Failures and QA bugs"',
                     '"Results"', '"Nothing is waiting on you."'):
            self.assertIn(text, view)
        rows = board_files.read("inbox-rows.js")
        self.assertIn('" other update"', rows)
        self.assertIn('"Open the Activity feed"', rows)
        self.assertIn('setAttribute("aria-expanded"', rows)
        self.assertIn('" new"', rows)
        js = board_files.read("inbox.js")
        # The badge and the tab title count only what waits on you.
        self.assertIn("var n = data.waiting;", js)
        self.assertIn('(data.waiting ? "(" + data.waiting + ") " : "")', js)
        self.assertIn('i.section !== "waiting"', js)  # mark all read
        css = board_files.css()
        self.assertIn('.inbox-row[aria-expanded="true"] .inbox-chev', css)
        self.assertRegex(css, r"prefers-reduced-motion: reduce\) \{ "
                         r"\.inbox-chev \{ transition: none")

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
