"""What the Insights page needs from the findings beyond the sentence
(``pmtool/findings_followup.py`` and ``pmtool/findings.py``): the
follow-up of a finding (a task filed from it, a request asking the PM about
it, and the PM's reply) from ``pm task add --insight``, ``pm request add
--insight``, ``POST /api/tasks`` and ``POST /api/requests``; each kind's
``evidence.trail``; ``evidence.tasks`` most relevant first; and the "too
little history" note for time and money, on seeded data."""

import contextlib
import io
import json

from pmtool import cli, db, findings, findings_followup, requests_store
from tests.test_findings import Case, Fixture, day, texts, ts
from tests.test_server import ServerTestCase

REAL_LOOKING_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def pm(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class FollowupCase(Case):
    """Two QA bugs labelled export: one ``bug_area`` finding."""

    ID = "bug_area:label:export"

    def setUp(self):
        super().setUp()
        for i in range(2):
            self.f.task("bug-%d" % i, i, labels=["qa", "bug", "export"])

    def finding(self):
        d = self.run_findings()
        self.check_shape(d)
        (f,) = [f for f in d["findings"] if f["id"] == self.ID]
        return f, d


class TestFollowupTask(FollowupCase):
    def test_nothing_done_yet(self):
        f, _ = self.finding()
        self.assertIsNone(f["followup"])

    def test_task_filed_then_done(self):
        rc, out, err = pm("--project", "p", "task", "add", "find-cause",
                          "Look for one cause", "--insight", self.ID)
        self.assertEqual(rc, 0, err)
        f, d = self.finding()
        fu = f["followup"]
        self.assertEqual(set(fu), {"kind", "slug", "status", "created",
                                   "done"})
        self.assertEqual((fu["kind"], fu["slug"], fu["status"], fu["done"]),
                         ("task", "find-cause", "backlog", None))
        self.assertTrue(fu["created"])
        self.assertIn("   filed: find-cause, backlog\n",
                      findings.fmt_text(d) + "\n")
        # Not other findings' follow-up.
        self.assertTrue(all(g["followup"] is None for g in d["findings"]
                            if g["id"] != self.ID))
        # The task's source is untouched: the key is its own.
        ev = self.conn.execute(
            "SELECT data FROM events WHERE kind = 'task_add' AND task_id ="
            " ?", (db.task_id("p", "find-cause"),)).fetchone()[0]
        self.assertEqual(json.loads(ev)["insight"], self.ID)
        self.assertNotIn("source", json.loads(ev))
        self.assertEqual(pm("--project", "p", "task", "move", "find-cause",
                            "done")[0], 0)
        fu = self.finding()[0]["followup"]
        self.assertEqual(fu["status"], "done")
        self.assertTrue(fu["done"])
        self.assertIn("   filed: find-cause, done on ",
                      findings.fmt_text(self.run_findings()))

    def test_newest_wins_and_a_deleted_task_drops_out(self):
        pm("--project", "p", "task", "add", "first", "First",
           "--insight", self.ID)
        pm("--project", "p", "task", "add", "second", "Second",
           "--insight", self.ID)
        self.assertEqual(self.finding()[0]["followup"]["slug"], "second")
        db.delete_task(self.conn, "p", "second")
        self.assertEqual(self.finding()[0]["followup"]["slug"], "first")
        db.delete_task(self.conn, "p", "first")
        self.assertIsNone(self.finding()[0]["followup"])

    def test_bad_insight_refused(self):
        for bad in ("", "nope", "bogus_kind:x", "came_back:", "came_back:a\nb",
                    "came_back:" + "x" * 400):
            with self.subTest(bad=bad):
                rc, _, err = pm("--project", "p", "task", "add", "t-bad",
                                "Bad", "--insight", bad)
                self.assertNotEqual(rc, 0)
                self.assertIn("insight", err)
        self.assertIsNone(db.get_task(self.conn, "p", "t-bad"))
        self.assertEqual(findings_followup.check_id(" %s " % self.ID),
                         self.ID)


class TestFollowupRequest(FollowupCase):
    def ask(self):
        return requests_store.add_request(self.conn, "p", "Why export?",
                                          insight=self.ID)["id"]

    def test_waiting_then_answered(self):
        rid = self.ask()
        fu = self.finding()[0]["followup"]
        self.assertEqual(fu, {"kind": "request", "id": rid,
                              "status": "waiting", "created": fu["created"],
                              "replied": None, "reply": None})
        self.assertIn("   asked: request #%d, waiting for a reply" % rid,
                      findings.fmt_text(self.run_findings()))
        # The assistant working on it is still waiting, from your side.
        requests_store.update_request(self.conn, "p", rid, status="working")
        self.assertEqual(self.finding()[0]["followup"]["status"], "waiting")
        long = "It is one cause: the export writer. " * 20
        rc, _, err = pm("--project", "p", "request", "reply", str(rid), long)
        self.assertEqual(rc, 0, err)
        requests_store.update_request(self.conn, "p", rid, status="answered")
        fu = self.finding()[0]["followup"]
        self.assertEqual(fu["status"], "answered")
        self.assertTrue(fu["replied"])
        self.assertEqual(len(fu["reply"]), findings_followup.REPLY_CHARS)
        self.assertTrue(fu["reply"].startswith("It is one cause"))
        self.assertTrue(fu["reply"].endswith("…"))
        self.assertIn("   asked: request #%d, answered on " % rid,
                      findings.fmt_text(self.run_findings()))

    def test_reply_is_masked_on_read(self):
        rid = self.ask()
        requests_store.add_message(self.conn, "p", rid, "ok", author="pm")
        with self.conn:   # stored as typed (the user's own text, say)
            self.conn.execute("UPDATE requests SET reply = ? WHERE id = ?",
                              ("Use token %s here" % REAL_LOOKING_TOKEN,
                               rid))
        fu = self.finding()[0]["followup"]
        self.assertEqual(fu["status"], "answered")
        self.assertNotIn(REAL_LOOKING_TOKEN, fu["reply"])
        self.assertIn("[masked]", fu["reply"])

    def test_closed_without_reply_and_newest_of_both_kinds(self):
        pm("--project", "p", "task", "add", "filed", "Filed",
           "--insight", self.ID)
        rid = self.ask()
        self.assertEqual(self.finding()[0]["followup"]["kind"], "request")
        rc, _, err = pm("--project", "p", "request", "close", str(rid),
                        "--status", "declined")
        self.assertEqual(rc, 0, err)
        fu = self.finding()[0]["followup"]
        self.assertEqual((fu["status"], fu["reply"]), ("closed", None))
        requests_store.delete_request(self.conn, "p", rid)
        self.assertEqual(self.finding()[0]["followup"]["slug"], "filed")

    def test_cli_request_add(self):
        rc, out, err = pm("--project", "p", "request", "add", "Why?",
                          "--no-assistant", "--insight", self.ID)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.finding()[0]["followup"]["kind"], "request")
        rc, _, err = pm("--project", "p", "request", "add", "Why?",
                        "--no-assistant", "--insight", "nope")
        self.assertNotEqual(rc, 0)
        self.assertEqual(len(requests_store.list_requests(self.conn, "p")),
                         1)


class TestFollowupFromTheBoard(ServerTestCase):
    ID = "bug_area:label:export"

    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        f = Fixture(conn, "alpha")
        for i in range(2):
            f.task("bug-%d" % i, i, labels=["qa", "bug", "export"])

    def refused(self, path, body):
        resp, data = self.request("POST", path, body=body)
        self.assertEqual(resp.status, 400, data)
        out = json.loads(data)
        self.assertEqual(out["field"], "insight")
        self.assertIn("insight", out["error"])

    def found(self):
        d = self.get("/api/insights/findings?project=alpha&window=all")
        return [f for f in d["findings"] if f["id"] == self.ID][0]

    def test_task_from_the_board(self):
        t = self.post("/api/tasks", {"project": "alpha", "title": "One "
                                     "cause", "insight": self.ID},
                      status=201)
        fu = self.found()["followup"]
        self.assertEqual((fu["kind"], fu["slug"]), ("task", t["slug"]))
        conn = db.connect()
        self.addCleanup(conn.close)
        data = json.loads(conn.execute(
            "SELECT data FROM events WHERE kind = 'task_add' AND task_id ="
            " ?", (t["id"],)).fetchone()[0])
        # The board's own source stays (the Inbox leaves out your own
        # actions by it).
        self.assertEqual((data["source"], data["insight"]),
                         ("local-board", self.ID))
        self.refused("/api/tasks", {"project": "alpha", "title": "x",
                                    "insight": "nope"})

    def test_request_from_the_board(self):
        v = self.post("/api/requests", {"project": "alpha", "body": "Why?",
                                        "assistant": False,
                                        "insight": self.ID}, status=201)
        fu = self.found()["followup"]
        self.assertEqual((fu["kind"], fu["id"], fu["status"]),
                         ("request", v["request"]["id"], "waiting"))
        for bad in ("nope", 7):
            with self.subTest(bad=bad):
                self.refused("/api/requests", {
                    "project": "alpha", "body": "Why?", "assistant": False,
                    "insight": bad})


class TestTrails(Case):
    def one(self, kind, **kw):
        d = self.run_findings(**kw)
        self.check_shape(d)
        (f,) = self.kinds(d, kind)
        return f

    def test_came_back_attempts_in_order(self):
        for s in ("t1", "t2", "t3", "linked"):
            self.f.task(s, 0)
        self.f.kb_entry("e", "Keeps slipping", [
            (1, "a", "worked", "t1"), (3, "b", "failed", "t2"),
            (5, "c", None, None), (6, "d", "mixed", "t3")],
            tasks=["linked"])
        f = self.one("came_back")
        self.assertEqual([(i["seq"], i["outcome"], i["task"])
                          for i in f["evidence"]["trail"]["items"]],
                         [(1, "worked", "t1"), (2, "failed", "t2"),
                          (3, "pending", None), (4, "mixed", "t3")])
        self.assertEqual(f["evidence"]["trail"]["items"][1]["at"], day(3))
        self.assertIsNone(f["evidence"]["trail"]["items"][2]["outcome_at"])
        # The newest attempt's task first, the linked ones last.
        self.assertEqual(f["evidence"]["tasks"], ["t3", "t2", "t1", "linked"])
        self.assertEqual(f["claim"], "The problem “Keeps slipping” has "
                         "needed 4 attempts (1 failed, 1 mixed, 1 worked "
                     "(claimed))")

    def test_flaky_sightings_and_the_fix(self):
        t = findings.FLAKY_PREFIX + "tests.e.T.test_back"
        self.f.triage(t, "Seen 2 times, last at %s (m)." % ts(10), 5)
        self.f.task("fix-e", 20, title=t, moves=[(30, "done")])
        self.f.triage(t, "Seen 1 time, last at %s (m)." % ts(70), 70)
        f = self.one("flaky_test")
        tr = f["evidence"]["trail"]
        self.assertEqual(tr["kind"], "sightings")
        self.assertEqual(tr["items"], [ts(5), ts(10), ts(20), ts(70)])
        self.assertEqual(tr["seen"], f["evidence"]["counts"]["seen"])
        self.assertEqual(tr["fixed"], {"at": ts(30), "task": "fix-e"})
        self.assertEqual((tr["from"], tr["to"]), (ts(5), day(40)))
        self.assertEqual(f["evidence"]["tasks"], ["fix-e"])
        self.assertEqual(f["detail"], "it has flaked 4 times in all, last "
                         "on 5 Mar.")

    def test_bugs_in_filing_order(self):
        for i, (st, prio) in enumerate((("done", "P1"), ("backlog", "P2"),
                                        ("backlog", "P0"))):
            self.f.task("b%d" % i, i, labels=["qa", "bug", "x"],
                        priority=prio,
                        moves=[(i + 1, st)] if st != "backlog" else ())
        f = self.one("bug_area")
        self.assertEqual([(i["slug"], i["open"], i["priority"])
                          for i in f["evidence"]["trail"]["items"]],
                         [("b0", False, "P1"), ("b1", True, "P2"),
                          ("b2", True, "P0")])
        self.assertEqual(f["evidence"]["trail"]["items"][0]["done"], ts(1))
        self.assertEqual(f["evidence"]["tasks"], ["b2", "b1", "b0"])

    def test_runs_stops_and_rework(self):
        self.f.task("twice", 0, moves=[(1, "in_progress")],
                    runs=[(1, 2, "failed", "x"), (3, 4, "abandoned", ""),
                          (5, None, None, None)])
        f = self.one("sent_back")
        self.assertEqual([(r["run"], r["outcome"]) for r in
                          f["evidence"]["trail"]["items"]],
                         [(1, "failed"), (2, "abandoned"), (3, "running")])
        self.f.squad("ui")
        for at, why in ((5, "ended_early"), (30, "max_turns")):
            self.f.ev(None, "squad_exit", {"squad": "ui", "session": "s",
                                           "stop_reason": why}, at)
        f = self.one("lead_stopped")
        self.assertEqual(f["evidence"]["trail"], {"kind": "stops", "items": [
            {"at": ts(5), "reason": "ended_early"},
            {"at": ts(30), "reason": "max_turns"}]})
        self.assertEqual(f["detail"], "")
        self.assertEqual(f["sentence"], f["claim"] + ".")

    def test_rework_trail(self):
        self.normal_history()
        self.f.sprint("S7", 7)
        for k in range(6):
            h = 24 * 7 + k
            self.f.task("now-%d" % k, h, sprint="S7",
                        runs=[(h, h + 0.5, "failed", "x"),
                              (h + 1, h + 1.5, "ok", "")]
                        if k < 4 else [(h, h + 0.5, "ok", "")])
        f = self.one("rework_rate", window="sprint", now=day(7.9))
        items = f["evidence"]["trail"]["items"]
        self.assertEqual([i["slug"] for i in items],
                         ["now-%d" % k for k in range(6)])
        self.assertEqual([i["reworked"] for i in items], [True] * 4
                         + [False] * 2)

    def test_waits_and_amounts(self):
        self.normal_history()
        self.f.sprint("S7", 7)
        h = 24 * 7
        self.f.task("needs-you", h, sprint="S7", owner="you",
                    moves=[(h + 1, "in_progress"), (h + 2, "review")])
        for k, hours in enumerate((9, 6, 1)):
            self.f.task("big-%d" % k, h, sprint="S7",
                        runs=[(h + 0.5, h + 0.5 + hours, "ok", "")])
        d = self.run_findings(window="sprint", now=day(9))
        self.check_shape(d)
        (st,) = self.kinds(d, "stuck_task")
        self.assertEqual(st["evidence"]["trail"], {
            "kind": "wait", "now": st["evidence"]["counts"]["longest"],
            "usual": st["evidence"]["counts"]["usual"], "on": "you"})
        (t,) = self.kinds(d, "sprint_time")
        self.assertEqual(t["evidence"]["trail"], {
            "kind": "amount", "now": t["evidence"]["counts"]["value"],
            "usual": t["evidence"]["counts"]["usual"], "unit": "seconds"})


class TestTooLittleHistoryNote(Case):
    """18 sprints, worker time in each, a cost only from Sprint 14 on: the
    note the PM saw on real data with ``--window all``."""

    def setUp(self):
        super().setUp()
        self.f.squad("ui")
        for i in range(1, 19):
            name = "Sprint %d" % i
            self.f.sprint(name, i, i + 1 if i < 18 else None)
            h = 24 * i
            for k in range(3):
                self.f.task("s%d-t%d" % (i, k), h, sprint=name,
                            runs=[(h + 1, h + 2 + 0.1 * k, "ok", "")])
            if i >= 14:
                self.f.ev(None, "squad_exit", {
                    "squad": "ui", "session": "u%d" % i, "cost_usd": 2.0,
                    "stop_reason": None}, h + 5)

    def notes(self, window):
        return [n for n in texts(self.run_findings(window=window,
                                                   now=day(18.5)))
                if n.startswith("Too little history to compare")]

    def test_says_which_sprints_and_why(self):
        self.assertEqual(self.notes("all"), [
            "Too little history to compare worker time in Sprint 1 to "
            "Sprint 5: fewer than 5 sprints before each of them recorded "
            "any worker time.",
            "Too little history to compare money in Sprint 1 to Sprint 18: "
            "fewer than 5 sprints before each of them recorded a cost."])
        self.assertEqual(self.notes("3"), [
            "Too little history to compare money in Sprint 16 to Sprint 18: "
            "fewer than 5 sprints before each of them recorded a cost."])
        self.assertEqual(self.notes("sprint"), [
            "Too little history to compare money in Sprint 18: fewer than 5 "
            "sprints before it recorded a cost."])

    def test_enough_history_says_nothing(self):
        self.f.ev(None, "squad_exit", {"squad": "ui", "session": "x",
                                       "cost_usd": 2.0,
                                       "stop_reason": None}, 24 * 13 + 5)
        self.assertEqual(self.notes("sprint"), [])
        self.assertEqual(self.notes("3"), [
            "Too little history to compare money in Sprint 16 to Sprint 17: "
            "fewer than 5 sprints before each of them recorded a cost."])


class TestKindsAgree(Case):
    def test_every_kind_can_be_followed(self):
        src = open(findings.__file__, encoding="utf-8").read()
        import re
        kinds = {k for k in re.findall(r'finding\(\s*"(\w+)"', src)
                 if not k.endswith("_")}
        kinds |= {p + s for p in ("sprint_", "squad_")
                  for s in ("time", "money")}
        self.assertEqual(kinds, set(findings_followup.KINDS))
