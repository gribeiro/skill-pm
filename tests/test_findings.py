"""Insights findings (``pmtool/findings.py``): each kind of finding on
seeded data, the nothing-to-say case, the too-little-history notes, the
windows, ``pm insights`` and ``GET /api/insights/findings`` agreeing, and
a fixed number of statements at two sizes (as tests/test_batch_reads.py
does)."""

import collections
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from pmtool import (cli, db, findings, findings_followup, kb,
                    requests_store, squads)
from tests.test_server import ServerTestCase

BASE = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
# The trail each kind draws (evidence.trail.kind).
TRAILS = {"bug_area": "bugs", "came_back": "attempts",
          "flaky_test": "sightings", "sent_back": "runs",
          "rework_rate": "tasks", "stuck_task": "wait",
          "stuck_request": "wait", "lead_stopped": "stops",
          "sprint_time": "amount", "sprint_money": "amount",
          "squad_time": "amount", "squad_money": "amount"}


def texts(data):
    return [n["text"] for n in data["notes"]]


def ts(hours):
    """A fixed timestamp ``hours`` after BASE (fractions allowed)."""
    return (BASE + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def day(d):
    return ts(24 * d)


class Fixture:
    """A project whose rows and events have fixed times."""

    def __init__(self, conn, project="p"):
        self.conn, self.project = conn, project
        db.upsert_project(conn, project)

    def sprint(self, name, start, end=None):
        """A sprint from day ``start`` to day ``end`` (None: active)."""
        db.add_sprint(self.conn, self.project, name)
        with self.conn:
            self.conn.execute(
                "UPDATE sprints SET status = ?, started = ?, closed = ?"
                " WHERE project = ? AND name = ?",
                ("active" if end is None else "closed", day(start),
                 None if end is None else day(end), self.project, name))

    def ev(self, task, kind, data, at):
        tid = db.task_id(self.project, task) if task else None
        with self.conn:
            self.conn.execute(
                "INSERT INTO events (ts, project, task_id, kind, data) VALUES"
                " (?, ?, ?, ?, ?)", (ts(at), self.project, tid, kind,
                                     json.dumps(data)))

    def task(self, slug, created, moves=(), runs=(), sprint=None,
             labels=(), squad=None, owner="pm", priority="P1",
             title=None, parent=None):
        """moves: [(hour, to)], from the status before; runs: [(start,
        finish, outcome, verdict)] in hours (finish None: open)."""
        db.add_task(self.conn, self.project, slug, title or slug.title(),
                    priority=priority, labels=list(labels), owner=owner)
        tid = db.task_id(self.project, slug)
        status = moves[-1][1] if moves else "backlog"
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE task_id = ?", (tid,))
            self.conn.execute(
                "UPDATE tasks SET sprint = ?, squad = ?, created = ?,"
                " updated = ?, status = ?, parent = ? WHERE id = ?",
                (sprint, squad, ts(created), ts(created), status,
                 db.task_id(self.project, parent) if parent else None, tid))
        frm = "backlog"
        for at, to in moves:
            self.ev(slug, "status", {"from": frm, "to": to}, at)
            frm = to
        for n, (start, finish, outcome, verdict) in enumerate(runs, 1):
            self.ev(slug, "run_start", {"run": n, "model": "opus"}, start)
            if finish is not None:
                self.ev(slug, "run_finish", {
                    "run": n, "outcome": outcome, "verdict": verdict,
                    "seconds": int((finish - start) * 3600)}, finish)

    def squad(self, name, status="idle"):
        squads.add_squad(self.conn, self.project, name)
        with self.conn:
            self.conn.execute("UPDATE squads SET status = ? WHERE project = ?"
                              " AND name = ?", (status, self.project, name))

    def triage(self, title, detail, created, status="new", task=None,
               labels=("flaky", "test")):
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO triage (project, title, detail, source, labels,"
                " status, task_id, created, updated) VALUES (?, ?, ?, 'pm',"
                " ?, ?, ?, ?, ?)",
                (self.project, title, detail, json.dumps(list(labels)),
                 status, db.task_id(self.project, task) if task else None,
                 ts(created), ts(created)))
        return cur.lastrowid

    def request(self, body, created, messages=(), status="answered",
                cost=None):
        """messages: [(hour, author)]."""
        with self.conn:
            rid = self.conn.execute(
                "INSERT INTO requests (project, body, status, cost_usd,"
                " created, updated) VALUES (?, ?, ?, ?, ?, ?)",
                (self.project, body, status, cost, ts(created),
                 ts(created))).lastrowid
            for at, author in messages:
                self.conn.execute(
                    "INSERT INTO request_messages (request_id, author, body,"
                    " created) VALUES (?, ?, 'ok', ?)", (rid, author, ts(at)))
        return rid

    def kb_entry(self, slug, title, attempts, tasks=()):
        """attempts: [(day, change, outcome or None, task)]; an outcome
        is a status (the PM's, at the attempt's time: a claim) or
        ``(status, author)``."""
        kb.add_entry(self.conn, self.project, slug, title,
                     summary="diagnosis", tasks=tasks, writer="agent",
                     prov={"author": "pm", "writer": "agent"})
        e = self.conn.execute("SELECT id FROM kb_entries WHERE project = ?"
                              " AND slug = ?", (self.project, slug)
                              ).fetchone()[0]
        with self.conn:
            for seq, (d, change, outcome, task) in enumerate(attempts, 1):
                aid = self.conn.execute(
                    "INSERT INTO kb_attempts (entry_id, seq, change, writer,"
                    " author, host, task, created) VALUES (?, ?, ?, 'agent',"
                    " 'pm', 'claude-code', ?, ?)",
                    (e, seq, change, task, day(d))).lastrowid
                if outcome:
                    status, author = outcome if isinstance(
                        outcome, tuple) else (outcome, "pm")
                    self.conn.execute(
                        "INSERT INTO kb_outcomes (attempt_id, status,"
                        " observed, writer, author, host, created) VALUES"
                        " (?, ?, 'seen', 'agent', ?, 'claude-code', ?)",
                        (aid, status, author, day(d)))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        env = mock.patch.dict(os.environ, {"PM_DB": os.path.join(tmp, "pm.db"),
                                           "PM_HOME": tmp})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("PM_NO_PLUGINS", None)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        self.f = Fixture(self.conn)

    def run_findings(self, window="all", now=None):
        return findings.findings(self.conn, "p", window=window,
                                 now=now or day(40))

    def kinds(self, data, kind):
        return [f for f in data["findings"] if f["kind"] == kind]

    def check_shape(self, data):
        qs = [q["id"] for q in data["questions"]]
        self.assertEqual(qs, [q for q, _ in findings.QUESTIONS if q in qs])
        flat = [f for q in data["questions"] for f in q["findings"]]
        self.assertEqual(flat, data["findings"])
        for i, f in enumerate(flat, 1):
            self.assertEqual(f["rank"], i)
            self.assertIn(f["severity"], findings.SEVERITY)
            self.assertEqual(set(f["evidence"]), {
                "tasks", "kb", "triage", "requests", "squads", "sprints",
                "counts", "trail"})
            self.assertIn(f["kind"], findings_followup.KINDS)
            self.assertIn(f["evidence"]["trail"]["kind"], TRAILS[f["kind"]])
            self.assertIn("followup", f)
            self.assertIn(f["action"]["kind"], ("file_task", "ask_pm"))
            self.assertTrue(f["sentence"][0].isupper(), f["sentence"])
            self.assertTrue(f["sentence"].endswith("."), f["sentence"])
            self.assertNotIn("  ", f["sentence"])
            # The two halves, joined as the page will join them.
            self.assertEqual(f["sentence"], f["claim"] + (
                "; " + f["detail"] if f["detail"] else "."))
            self.assertFalse(f["claim"].endswith((".", ";")), f["claim"])
            self.assertTrue(not f["detail"] or f["detail"].endswith("."))
        for n in data["notes"]:
            self.assertEqual(set(n), {"question", "text"})
            self.assertIn(n["question"], dict(findings.QUESTIONS))

    def normal_history(self, sprints=6):
        """Closed sprints S1..Sn (one day each), each with 6 tasks of one
        run, an hour in progress and an hour in review, and a squad lead
        costing $2."""
        self.f.squad("ui")
        for i in range(1, sprints + 1):
            name = "S%d" % i
            self.f.sprint(name, i, i + 1)
            h = 24 * i
            for k in range(6):
                self.f.task("s%d-t%d" % (i, k), h, sprint=name,
                            moves=[(h + 1, "in_progress"), (h + 2, "review"),
                                   (h + 3, "done")],
                            runs=[(h + 1, h + 2 + 0.1 * k, "ok", "fine")])
            self.f.ev(None, "squad_exit", {"squad": "ui", "session":
                                           "u%d" % i, "cost_usd": 2.0 + i / 10,
                                           "stop_reason": None}, h + 5)


class TestNothingToSay(Case):
    def test_quiet_project(self):
        self.normal_history()
        d = self.run_findings()
        self.assertEqual(d["findings"], [], [f["sentence"]
                                             for f in d["findings"]])
        self.assertEqual(d["questions"], [])
        text = findings.fmt_text(d)
        self.assertIn("Nothing stands out in all sprints.", text)

    def test_empty_project(self):
        d = self.run_findings(window="3")
        self.assertEqual(d["findings"], [])
        self.assertEqual(d["window"]["label"],
                         "all time")
        self.assertEqual(d["window"]["sprints"], [])

    def test_unknown_project_and_bad_window(self):
        with self.assertRaises(KeyError):
            findings.findings(self.conn, "ghost")
        for bad in ("0", "-1", "week", "2.5"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                findings.parse_window(bad)
        self.assertEqual(findings.parse_window(" 04 "), "4")
        self.assertEqual(findings.parse_window(None), "3")


class TestWhatGoesWrong(Case):
    def test_bugs_by_area(self):
        self.f.task("masking", 0, moves=[(1, "done")], labels=["security"])
        bugs = [("b1", ["qa", "bug", "security"], "P0", None, "backlog"),
                ("b2", ["qa", "bug", "security"], "P1", None, "done"),
                ("b3", ["qa", "bug", "security"], "P1", None, "in_progress"),
                ("b4", ["qa", "bug", "ui"], "P2", None, "backlog"),
                ("b5", ["qa", "bug"], "P1", "masking", "backlog"),
                ("b6", ["qa", "bug"], "P1", "masking", "done"),
                ("b7", ["qa", "bug"], "P1", None, "backlog")]
        for i, (slug, labels, prio, parent, status) in enumerate(bugs):
            self.f.task(slug, 2 + i, labels=labels, priority=prio,
                        parent=parent,
                        moves=[(3 + i, status)] if status != "backlog"
                        else ())
        d = self.run_findings()
        self.check_shape(d)
        areas = self.kinds(d, "bug_area")
        self.assertEqual(len(areas), 2, [f["sentence"] for f in areas])
        sec, par = areas
        self.assertEqual(sec["sentence"],
                         "QA found 3 bugs labelled security so far; "
                         "2 are still open: b1 and b3.")
        self.assertEqual(sec["severity"], "high")  # an open P0
        # Open first (the P0, then by priority), then the fixed ones.
        self.assertEqual(sec["evidence"]["tasks"], ["b1", "b3", "b2"])
        self.assertEqual(sec["evidence"]["counts"],
                         {"bugs": 3, "open": 2, "p0": 1})
        self.assertEqual(sec["action"]["kind"], "file_task")
        self.assertEqual(sec["action"]["labels"], ["security"])
        self.assertIn("one cause", sec["action"]["title"])
        self.assertEqual(par["sentence"],
                         "QA found 2 bugs under the task masking so far; "
                         "1 is still open: b5.")
        self.assertEqual(d["notes"][0], {
            "question": "wrong", "text": "1 QA bug has no label, parent "
            "task or related task to group it by area."})

    def test_same_bugs_under_two_labels_are_one_finding(self):
        for i, slug in enumerate(("b1", "b2")):
            self.f.task(slug, i, labels=["qa", "bug", "board", "header"],
                        moves=[(i + 1, "done")])
        d = self.run_findings()
        (f,) = self.kinds(d, "bug_area")
        self.assertEqual(f["sentence"], "QA found 2 bugs labelled board and "
                         "header so far; all are fixed.")
        self.assertEqual(f["severity"], "low")
        self.assertIn("Add tests", f["action"]["title"])

    def test_problems_that_came_back(self):
        self.f.task("mask-1", 0)
        self.f.kb_entry("secret-masking", "Secret masking keeps slipping", [
            (1, "Mask URL passwords", "worked", "mask-1"),
            (3, "Mask quoted values", "failed", None),
            (5, "Rewrite the scanner per field", "failed", None)],
            tasks=["mask-1"])
        self.f.kb_entry("twice-fixed", "Slow sweep", [
            (1, "Fewer widths", "worked", None),
            (2, "Two at a time", "worked", None)])
        self.f.kb_entry("one-mixed", "One mixed", [(1, "x", "mixed", None)])
        self.f.kb_entry("pending", "Pending", [(1, "x", None, None)])
        # QA saw the latest fix hold: it ranks low.
        self.f.kb_entry("often", "Keeps coming back", [
            (1, "a", "worked", None), (2, "b", "worked", None),
            (3, "c", ("worked", "qa"), None)])
        # Only the PM's own claim at merge: not settled, it doesn't.
        self.f.kb_entry("often-claimed", "Keeps coming back too", [
            (1, "a", "worked", None), (2, "b", "worked", None),
            (3, "c", "worked", None)])
        d = self.run_findings()
        self.check_shape(d)
        back = {f["evidence"]["kb"][0]: f for f in self.kinds(d, "came_back")}
        self.assertEqual(set(back), {"secret-masking", "often",
                                     "often-claimed"})
        c = back["often-claimed"]
        self.assertEqual(c["severity"], "medium")
        self.assertIn("3 worked (claimed)", c["sentence"])
        self.assertIn("is claimed to work, not yet observed", c["sentence"])
        self.assertIn("pm kb confirm often-claimed 3", c["action"]["question"])
        self.assertEqual(c["evidence"]["counts"]["claimed"], 3)
        self.assertEqual([i["basis"] for i in c["evidence"]["trail"]["items"]],
                         ["claimed"] * 3)
        self.assertEqual(back["often"]["evidence"]["trail"]["items"][-1]
                         ["basis"], "observed")
        self.assertIn("3 worked (2 claimed)", back["often"]["sentence"])
        # Ranked: the unsettled claim above the observed fix.
        ranks = {f["evidence"]["kb"][0]: f["rank"]
                 for f in self.kinds(d, "came_back")}
        self.assertLess(ranks["often-claimed"], ranks["often"])
        f = back["secret-masking"]
        self.assertEqual(f["sentence"],
                         "The problem “Secret masking keeps slipping” has "
                         "needed "
                         "3 attempts (2 failed, 1 worked (claimed)); the "
                         "latest, on 7 "
                         "Mar, failed: “Rewrite the scanner per "
                         "field”.")
        self.assertEqual(f["severity"], "high")
        self.assertEqual(f["evidence"]["tasks"], ["mask-1"])
        self.assertEqual(f["action"]["kind"], "file_task")
        self.assertIn("pm kb show secret-masking", f["action"]["detail"])
        self.assertEqual(back["often"]["severity"], "low")
        self.assertEqual(back["often"]["action"]["kind"], "ask_pm")
        # The window: nothing about "often" happened in the last sprint.
        self.f.sprint("S9", 4)
        d = self.run_findings(window="sprint")
        self.assertEqual([f["evidence"]["kb"] for f in
                          self.kinds(d, "came_back")], [["secret-masking"]])

    def test_knowledge_base_off(self):
        self.f.kb_entry("e", "E", [(1, "a", "failed", None)])
        with mock.patch.object(kb, "enabled", return_value=False):
            d = self.run_findings()
        self.assertEqual(self.kinds(d, "came_back"), [])
        self.assertIn("The knowledge base is off", d["notes"][-1]["text"])

    def test_flaky_tests(self):
        t = findings.FLAKY_PREFIX
        self.f.triage(t + "tests.a.T.test_once", "x\nSeen 1 time, last at "
                      "%s (pm merge a)." % ts(5), 5)
        self.f.triage(t + "tests.b.T.test_often", "x\nSeen 3 times, last at "
                      "%s (pm merge b)." % ts(50), 10)
        self.f.triage(t + "tests.c.T.test_declined", "Seen 4 times, last at "
                      "%s (m)." % ts(50), 10, status="declined")
        # Filed as a task, which the PM noted a second sighting on.
        self.f.task("flaky-d", 20, title=t + "tests.d.T.test_tasked",
                    labels=["flaky"])
        from pmtool import comments
        comments.add_comment(self.conn, "p", "flaky-d", t + "tests.d.T."
                             "test_tasked\nSeen 2 times, last at %s (m)."
                             % ts(60), author="pm")
        # Fixed by a task, then seen again in a new triage item.
        self.f.task("flaky-e", 20, title=t + "tests.e.T.test_back",
                    moves=[(30, "done")])
        self.f.triage(t + "tests.e.T.test_back", "Seen 1 time, last at %s "
                      "(m)." % ts(70), 70)
        d = self.run_findings()
        self.check_shape(d)
        got = {f["id"]: f for f in self.kinds(d, "flaky_test")}
        self.assertEqual(set(got), {"flaky_test:tests.b.T.test_often",
                                    "flaky_test:tests.d.T.test_tasked",
                                    "flaky_test:tests.e.T.test_back"})
        often = got["flaky_test:tests.b.T.test_often"]
        self.assertEqual(often["sentence"],
                         "The test tests.b.T.test_often has flaked 3 times, "
                         "last on 4 Mar; it is in triage, not a task yet.")
        self.assertEqual(often["action"]["title"],
                         "Fix flaky test tests.b.T.test_often")
        tasked = got["flaky_test:tests.d.T.test_tasked"]
        self.assertIn("its task flaky-d is still open", tasked["sentence"])
        self.assertEqual(tasked["evidence"]["counts"]["seen"], 2)
        self.assertEqual(tasked["action"]["kind"], "ask_pm")
        back = got["flaky_test:tests.e.T.test_back"]
        self.assertEqual(back["severity"], "high")
        self.assertTrue(back["sentence"].startswith(
            "The test tests.e.T.test_back flaked again after flaky-e fixed "
            "it on 3 Mar"), back["sentence"])

    def test_tasks_sent_back(self):
        self.f.task("twice", 0, moves=[(1, "in_progress")],
                    runs=[(1, 2, "failed", "Tests fail at 390 px"),
                          (3, 4, "failed", "original verdict"),
                          (5, None, None, None)])
        self.f.task("once", 0, runs=[(1, 2, "failed", "no"), (3, 4, "ok", "")])
        self.f.task("done-3", 0, moves=[(9, "done")],
                    runs=[(1, 2, "ok", "earlier review passed"),
                          (3, 4, "failed", ""), (5, 6, "ok", "")])
        self.f.task("abandoned", 0,
                    runs=[(1, 2, "abandoned", "stopped by the PM"),
                          (3, 4, "ok", "review passed"), (5, 6, "ok", "")])
        self.f.ev("twice", "run_verdict",
                  {"run": 2, "verdict": "README rows missing"}, 6)
        d = self.run_findings()
        self.check_shape(d)
        got = {f["evidence"]["tasks"][0]: f for f in self.kinds(d,
                                                                "sent_back")}
        self.assertEqual(set(got), {"twice", "done-3", "abandoned"})
        self.assertEqual(got["abandoned"]["detail"],
                         "no reason for sending it back was written down.")
        self.assertEqual(got["twice"]["sentence"],
                         "The task twice needed 3 worker runs (2 failed); "
                         "the last reason it was sent back: “README rows "
                         "missing”.")
        self.assertEqual(got["twice"]["severity"], "medium")
        self.assertEqual(got["done-3"]["severity"], "low")
        self.assertIn("no reason for sending it back was written down",
                      got["done-3"]["sentence"])

    def test_rework_rate_stands_out(self):
        self.normal_history()
        self.f.sprint("S7", 7)
        for k in range(6):
            h = 24 * 7 + k
            self.f.task("now-%d" % k, h, sprint="S7",
                        runs=[(h, h + 0.5, "failed", "x"),
                              (h + 1, h + 1.5, "ok", "")]
                        if k < 4 else [(h, h + 0.5, "ok", "")])
        d = self.run_findings(window="sprint", now=day(7.9))
        self.check_shape(d)
        (f,) = self.kinds(d, "rework_rate")
        self.assertEqual(f["sentence"],
                         "In Sprint S7, 4 of 6 tasks had a failed or abandoned "
                         "run, against almost none in a usual "
                         "sprint; they were now-0, now-1, now-2 and now-3.")
        self.assertEqual(f["evidence"]["counts"]["history"], 6)

    def test_rerecorded_runs_do_not_raise_an_alarm(self):
        self.normal_history()
        self.f.sprint("Screenshots", 7)
        slugs = ["shots-store-api", "themes-original"]
        slugs.extend("shot-%d" % k for k in range(2, 10))
        for k, slug in enumerate(slugs):
            h = 24 * 7 + k
            rs = [(h, h + 0.1, "ok", "review passed")]
            if k < 4:
                rs.append((h + 0.2, h + 0.3, "ok", "recorded again"))
            if k < 2:
                rs.append((h + 0.4, h + 0.5, "ok", "batch merge"))
            self.f.task(slug, h, sprint="Screenshots", runs=rs)
        self.f.task("needs-fix", 178, sprint="Screenshots",
                    runs=[(178, 179, "failed", "tests failed"),
                          (180, 181, "ok", "review passed"),
                          (182, 183, "ok", "batch merge")])
        d = self.run_findings(window="sprint", now=day(7.9))
        self.assertEqual(self.kinds(d, "rework_rate"), [])
        self.assertEqual([f["evidence"]["tasks"] for f in
                          self.kinds(d, "sent_back")], [["needs-fix"]])


class TestWhereWorkGetsStuck(Case):
    def test_stuck_tasks_by_who(self):
        self.normal_history()
        self.f.sprint("S7", 7)
        h = 24 * 7
        self.f.task("needs-you", h, sprint="S7", owner="you",
                    moves=[(h + 1, "in_progress"), (h + 2, "review")])
        self.f.task("squad-slow", h, sprint="S7", squad="ui",
                    moves=[(h + 1, "in_progress")])
        self.f.task("fresh", h, sprint="S7",
                    moves=[(h + 47.5, "in_progress")])
        d = self.run_findings(window="sprint", now=day(9))
        self.check_shape(d)
        got = {f["id"]: f for f in self.kinds(d, "stuck_task")}
        self.assertEqual(set(got), {"stuck_task:you:review",
                                    "stuck_task:squad:ui:in_progress"})
        you = got["stuck_task:you:review"]
        self.assertEqual(you["sentence"],
                         "The task needs-you has been in review for 46 hours, "
                         "waiting "
                         "on you; a task usually spends about 1 hour in "
                         "review.")
        self.assertEqual(you["severity"], "high")
        self.assertEqual(you["action"]["question"],
                         "What do you need from me to move needs-you along?")
        sq = got["stuck_task:squad:ui:in_progress"]
        self.assertIn("waiting on the ui squad", sq["sentence"])
        self.assertEqual(sq["evidence"]["squads"], ["ui"])

    def test_too_little_history_says_nothing(self):
        self.f.sprint("S1", 0)
        self.f.task("old", 0, owner="you", moves=[(1, "review")])
        d = self.run_findings(now=day(30))
        self.assertEqual(d["findings"], [])
        self.assertIn("Too little history to say how long a task usually "
                      "stays in review: fewer than 5 finished stretches.",
                      texts(d))

    def test_requests_waiting_on_the_pm(self):
        for i in range(6):
            self.f.request("old %d" % i, i, [(i + 0.1, "assistant"),
                                             (i + 0.3, "pm")])
        self.f.request("Please add a dark mode to the export page", 100,
                       [(100.1, "assistant")])
        self.f.request("Fresh one", 149.9)   # waiting, but only just
        self.f.request("Assistant has it", 50, status="working")
        d = self.run_findings(now=ts(150))
        self.check_shape(d)
        (f,) = self.kinds(d, "stuck_request")
        self.assertEqual(f["sentence"],
                         "Request #7 (“Please add a dark mode to the "
                         "export page”) has waited 2 days for the PM; "
                         "the PM usually replies within 12 minutes.")
        self.assertEqual(f["evidence"]["requests"], [7])
        self.assertEqual(f["severity"], "high")

    def test_requests_with_too_little_history(self):
        self.f.request("lonely", 0)
        d = self.run_findings(now=ts(100))
        self.assertEqual(d["findings"], [])
        self.assertTrue(any("request has waited too long" in n
                            for n in texts(d)), d["notes"])

    def test_leads_that_stopped_early(self):
        self.f.sprint("S1", 0)
        self.f.squad("ui")
        self.f.squad("qa", status="stopped")
        self.f.squad("api", status="running")
        for at in (5, 30):
            self.f.ev(None, "squad_exit", {"squad": "ui", "session": "s",
                                           "stop_reason": "ended_early"}, at)
        self.f.ev(None, "squad_exit", {"squad": "qa", "session": "q",
                                       "stop_reason": "max_turns"}, 40)
        self.f.ev(None, "squad_exit", {"squad": "api", "session": "a",
                                       "stop_reason": "budget"}, 40)
        self.f.ev(None, "squad_exit", {"squad": "api", "session": "a",
                                       "stop_reason": None}, 41)
        self.f.task("qa-work", 1, squad="qa", moves=[(2, "in_progress")])
        self.f.task("api-work", 1, squad="api", moves=[(2, "in_progress")])
        d = self.run_findings(window="sprint")
        self.check_shape(d)
        got = {f["evidence"]["squads"][0]: f
               for f in self.kinds(d, "lead_stopped")}
        self.assertEqual(set(got), {"ui", "qa"})
        self.assertEqual(got["qa"]["sentence"],
                         "The qa squad's lead hit the turn cap once in Sprint "
                         "S1; 1 task is in progress with no lead running now: "
                         "qa-work.")
        self.assertEqual(got["qa"]["severity"], "high")
        self.assertEqual(got["ui"]["sentence"],
                         "The ui squad's lead ended early twice in Sprint "
                         "S1.")
        self.assertEqual(got["ui"]["action"]["kind"], "file_task")


class TestWhatItCost(Case):
    def test_sprint_time_and_money(self):
        self.normal_history()
        self.f.sprint("S7", 7)
        h = 24 * 7
        for k, hours in enumerate((9, 6, 1)):
            self.f.task("big-%d" % k, h, sprint="S7",
                        runs=[(h + 0.5, h + 0.5 + hours, "ok", "")])
        self.f.ev(None, "squad_exit", {"squad": "ui", "session": "x",
                                       "cost_usd": 30.0}, h + 20)
        self.f.request("costly", h + 1, cost=4.0)
        d = self.run_findings(window="sprint", now=day(8))
        self.check_shape(d)
        (t,) = self.kinds(d, "sprint_time")
        self.assertEqual(t["sentence"],
                         "Sprint S7 has used 16 hours of worker time so far, "
                         "against about 7 hours in a usual sprint; big-0, "
                         "big-1 and big-2 took 16 hours of it.")
        self.assertEqual(t["evidence"]["tasks"], ["big-0", "big-1", "big-2"])
        (m,) = self.kinds(d, "sprint_money")
        self.assertEqual(m["sentence"],
                         "Sprint S7 has cost $34 so far, against about $2.35 "
                         "in a usual sprint; the ui squad's lead took $30 of "
                         "it.")
        # The sprint said it: no squad finding repeating the same money.
        self.assertEqual(self.kinds(d, "squad_money"), [])
        self.assertEqual(d["questions"][-1]["title"], "What it cost")

    def test_squad_time_stands_out_alone(self):
        self.normal_history()
        for i in range(1, 7):   # the squad's own usual: 1 hour a sprint
            h = 24 * i + 6
            self.f.task("ui-%d" % i, h, sprint="S%d" % i, squad="ui",
                        runs=[(h, h + 1, "ok", "")])
        self.f.sprint("S7", 7)
        h = 24 * 7
        for k in range(6):
            self.f.task("n-%d" % k, h, sprint="S7",
                        runs=[(h + 1, h + 2, "ok", "")])
        self.f.task("ui-big", h, sprint="S7", squad="ui",
                    runs=[(h + 1, h + 4, "ok", "")])
        d = self.run_findings(window="sprint", now=day(8))
        self.assertEqual(self.kinds(d, "sprint_time"), [])
        (f,) = self.kinds(d, "squad_time")
        self.assertEqual(f["sentence"],
                         "The ui squad has used 3 hours of worker time in "
                         "Sprint S7 so far, against about 1 hour in its "
                         "usual sprint.")
        self.assertEqual(f["evidence"]["tasks"], ["ui-big"])

    def test_too_little_history_to_compare_cost(self):
        self.f.sprint("S1", 0, 1)
        self.f.sprint("S2", 1)
        self.f.task("huge", 30, sprint="S2", runs=[(30, 80, "ok", "")])
        d = self.run_findings(window="sprint", now=day(4))
        self.assertEqual(d["findings"], [])
        self.assertIn({"question": "cost", "text": "Too little history to "
                       "compare worker time and money in Sprint S2: fewer "
                       "than 5 sprints before it recorded any worker time "
                       "or cost."}, d["notes"])


class TestWindows(Case):
    def test_labels_and_sprints(self):
        for i in range(1, 6):
            self.f.sprint("S%d" % i, i, i + 1)
        self.f.sprint("Sprint 6", 6)
        db.add_sprint(self.conn, "p", "Later")   # planned: never counted
        sprints = db.list_sprints(self.conn, "p")
        w = findings.pick_window(sprints, "3")
        self.assertEqual(w["sprints"], ["S4", "S5", "Sprint 6"])
        self.assertEqual(w["since"], day(4))
        self.assertEqual(w["label"],
                         "the last 3 sprints (Sprint S4 to Sprint 6)")
        w = findings.pick_window(sprints, "sprint")
        self.assertEqual((w["sprints"], w["label"]),
                         (["Sprint 6"], "Sprint 6"))
        w = findings.pick_window(sprints, "all")
        self.assertEqual((len(w["sprints"]), w["since"], w["label"]),
                         (6, None, "all sprints"))
        self.assertEqual(findings.pick_window(sprints, "40")["since"],
                         day(1))

    def test_bugs_outside_the_window_are_left_out(self):
        self.f.sprint("S1", 0, 5)
        self.f.sprint("S2", 5)
        for i in range(2):
            self.f.task("old-%d" % i, 24 + i, labels=["qa", "bug", "x"])
            self.f.task("new-%d" % i, 130 + i, labels=["qa", "bug", "y"])
        d = self.run_findings(window="sprint")
        self.assertEqual([f["evidence"]["tasks"] for f in
                          self.kinds(d, "bug_area")], [["new-1", "new-0"]])
        self.assertEqual(len(self.kinds(self.run_findings(), "bug_area")), 2)

    def test_at_most_five_per_question(self):
        for i in range(8):
            for k in range(2):
                self.f.task("b%d-%d" % (i, k), i, labels=["qa", "bug",
                                                          "area%d" % i])
        d = self.run_findings()
        self.assertEqual(len(d["findings"]), findings.MAX_PER_QUESTION)
        self.assertEqual(d["more"], {"wrong": 3})
        every = findings.findings(self.conn, "p", window="all", now=day(40),
                                  cap=None)
        self.check_shape(every)
        self.assertEqual(len(every["findings"]), 8)
        self.assertEqual(every["more"], {})
        # The capped list is the start of the uncapped one, in its order.
        self.assertEqual([f["id"] for f in d["findings"]],
                         [f["id"] for f in every["findings"]][:5])


def shaped_like_servicepm(f):
    """Knowledge base problems shaped like this project's: six that came
    back with a failed latest attempt (high), then the recurring "merge
    conflicts on shared lists", whose attempts all worked (low), so it
    ranks seventh and the cap of five cuts it."""
    for i in range(6):
        f.kb_entry("failing-%d" % i, "Failing problem %d" % i, [
            (1, "first try", "worked", None),
            (2 + i, "second try", "failed", None)])
    f.kb_entry("merge-conflicts-shared-lists",
               "Merge conflicts on shared lists", [
                   (1, "fragments in changes/", "worked", None),
                   (2, "README rows in sorted position", "worked", None),
                   (3, "plugin registry instead of cli.PLUGINS", "worked",
                    None),
                   (4, "one CSS file per feature", "worked", None)])
    return "came_back:merge-conflicts-shared-lists"


class TestUncapped(Case):
    def test_all_has_what_the_cap_cuts(self):
        target = shaped_like_servicepm(self.f)
        capped = self.run_findings()
        every = findings.findings(self.conn, "p", window="all", now=day(40),
                                  cap=None)
        for d in (capped, every):
            self.check_shape(d)
        ids = [f["id"] for f in every["findings"]]
        self.assertEqual(len(ids), 7)
        self.assertGreaterEqual(ids.index(target) + 1, 6)
        self.assertNotIn(target, [f["id"] for f in capped["findings"]])
        self.assertEqual(capped["more"], {"wrong": 2})
        self.assertEqual(every["more"], {})
        self.assertEqual([f["id"] for f in capped["findings"]], ids[:5])
        # Same shapes: the first five are the same findings, rank included.
        self.assertEqual(capped["findings"], every["findings"][:5])
        self.assertEqual(set(capped), set(every))
        self.assertIn("2 more not shown: pm insights --all lists them.",
                      findings.fmt_text(capped))
        self.assertNotIn("more not shown", findings.fmt_text(every))
        self.assertIn("Merge conflicts on shared lists",
                      findings.fmt_text(every))
        self.assertNotIn("Merge conflicts on shared lists",
                         findings.fmt_text(capped))

    def test_nothing_cut_means_no_more(self):
        self.f.kb_entry("e", "E", [(1, "a", "failed", None)])
        d = self.run_findings()
        self.assertEqual(len(d["findings"]), 1)
        self.assertEqual(d["more"], {})


class TestWords(unittest.TestCase):
    def test_duration(self):
        for secs, want in ((5, "1 minute"), (90, "2 minutes"),
                           (3599, "1 hour"), (3600, "1 hour"),
                           (47 * 3600, "47 hours"), (3 * 86400, "3 days")):
            self.assertEqual(findings.duration(secs), want)

    def test_fence(self):
        self.assertIsNone(findings.stands_out(100, [1, 1, 1, 1]))
        self.assertIsNotNone(findings.stands_out(100, [1, 1, 2, 1, 2]))
        self.assertIsNone(findings.stands_out(2.5, [1, 1, 2, 1, 2]))
        self.assertIsNone(findings.stands_out(0, [1, 1, 2, 1, 2]))


class TestCliAndApiAgree(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        f = Fixture(conn, "alpha")
        f.sprint("S1", 0)
        for i in range(3):
            f.task("bug-%d" % i, i, labels=["qa", "bug", "export"])
        clock = mock.patch.object(findings, "_clock", return_value=day(2))
        clock.start()
        self.addCleanup(clock.stop)

    def test_same_payload(self):
        api = self.get("/api/insights/findings?project=alpha")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--project", "alpha", "insights",
                                       "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), api)
        self.assertEqual(api["window"]["kind"], "3")
        self.assertEqual([f["kind"] for f in api["findings"]], ["bug_area"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["--project", "alpha", "insights", "--window", "all"])
        text = out.getvalue()
        self.assertIn("Insights for alpha, all sprints", text)
        self.assertIn("What keeps going wrong\n1. QA found 3 bugs labelled "
                      "export", text)
        self.assertIn("   tasks: bug-2, bug-1, bug-0", text)
        self.assertIn("   -> File a task: Look for one cause", text)
        self.assertEqual(self.get("/api/insights/findings?project=alpha"
                                  "&window=all"), json.loads(json.dumps(
                                      findings.findings(db.connect(),
                                                        "alpha", "all"))))

    def test_errors(self):
        for q, status in (("", 400), ("?project=ghost", 404),
                          ("?project=alpha&window=week", 400),
                          ("?project=alpha&window=0", 400)):
            with self.subTest(q=q):
                self.assertIn("error", self.get("/api/insights/findings" + q,
                                                status=status))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["--project", "alpha", "insights",
                                       "--window", "week"]), 2)
        self.assertIn("window must be sprint, all or a number", err.getvalue())

    def test_all_agrees_in_text_json_and_api(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        target = shaped_like_servicepm(Fixture(conn, "alpha"))

        def run(*extra):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["--project", "alpha", "insights",
                                           "--window", "all"]
                                          + list(extra)), 0)
            return out.getvalue()

        capped = json.loads(run("--json"))
        every = json.loads(run("--all", "--json"))
        self.assertEqual(capped, self.get(
            "/api/insights/findings?project=alpha&window=all"))
        self.assertEqual(capped, self.get(
            "/api/insights/findings?project=alpha&window=all&all=0"))
        self.assertEqual(every, self.get(
            "/api/insights/findings?project=alpha&window=all&all=1"))
        # setUp's export bugs make an eighth finding under "wrong".
        self.assertEqual(capped["more"], {"wrong": 3})
        self.assertEqual(every["more"], {})
        self.assertIn(target, [f["id"] for f in every["findings"]])
        self.assertNotIn(target, [f["id"] for f in capped["findings"]])
        # The text says what the JSON says, finding for finding.
        for data, text in ((capped, run()), (every, run("--all"))):
            for f in data["findings"]:
                self.assertIn("%d. %s" % (f["rank"], f["sentence"]), text)
            self.assertEqual(len(re.findall(r"^\d+\. ", text, re.M)),
                             len(data["findings"]))
            self.assertEqual("more not shown" in text, bool(data["more"]))
        self.assertIn("3 more not shown: pm insights --all lists them.",
                      run())
        self.assertIn("error", self.get(
            "/api/insights/findings?project=alpha&all=yes", status=400))

    def test_old_insights_route_is_gone(self):
        # GET /api/insights went with the old Insights page
        # (insights-page-2); pm stats --by keeps its numbers.
        self.assertIn("error", self.get("/api/insights?project=alpha",
                                        status=404))


# 24: the knowledge base's outcomes are read twice more (kb.light_attempts:
# who saw each outcome), still the same number at any size.
STATEMENTS = 24
_LIT = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b")


class TestFixedStatements(Case):
    def project(self, name, n):
        f = Fixture(self.conn, name)
        f.squad("ui")
        for s in range(1, 7):
            f.sprint("S%d" % s, s, s + 1 if s < 6 else None)
        for i in range(n):
            h = 24 + i * (120 / n)
            sprint = "S%d" % (1 + int(h // 24) - 1 if h < 144 else 6)
            f.task("t%03d" % i, h, sprint=sprint,
                   squad="ui" if i % 2 else None,
                   labels=["qa", "bug", "a%d" % (i % 3)] if i % 4 == 0
                   else (), owner="you" if i % 7 == 0 else "pm",
                   moves=[(h + 1, "in_progress"), (h + 2, "review")]
                   + ([(h + 3, "done")] if i % 3 else []),
                   runs=[(h + 1, h + 2, "failed", "no"),
                         (h + 2, h + 3, "failed", "again"),
                         (h + 3, h + 4, "ok", "")] if i % 5 == 0
                   else [(h + 1, h + 2, "ok", "")])
            if i % 6 == 0:
                f.triage(findings.FLAKY_PREFIX + "t%d" % i, "Seen 3 times, "
                         "last at %s (m)." % ts(h), h)
                f.request("r%d" % i, h, [(h + 0.2, "assistant"),
                                         (h + 0.4, "pm")])
            if i % 9 == 0:
                f.ev(None, "squad_exit", {"squad": "ui", "session": str(i),
                                          "cost_usd": 1.0,
                                          "stop_reason": "ended_early"}, h)
        for i in range(max(1, n // 10)):
            f.kb_entry("e%d" % i, "Entry %d" % i, [
                (1, "a", "failed", None), (2, "b", "mixed", None)])
            # Follow-ups: tasks filed from findings and requests asking
            # about them, one in two answered.
            insight = "bug_area:label:a%d" % (i % 3)
            db.add_task(self.conn, name, "fu%03d" % i, "Follow-up",
                        log_extra={"insight": insight})
            rid = requests_store.add_request(self.conn, name, "Why?",
                                             insight="came_back:e%d" % i)["id"]
            if i % 2:
                requests_store.add_message(self.conn, name, rid, "Because.",
                                           author="pm")
                requests_store.update_request(self.conn, name, rid,
                                              reply="Because.")

    def statements(self, name, cap=findings.MAX_PER_QUESTION):
        seen = []
        self.conn.set_trace_callback(seen.append)
        try:
            out = findings.findings(self.conn, name, window="all",
                                    now=day(8), cap=cap)
        finally:
            self.conn.set_trace_callback(None)
        return out, seen

    def test_fixed_number_of_statements(self):
        self.project("small", 20)
        self.project("big", 120)
        small, s_seen = self.statements("small")
        big, b_seen = self.statements("big")
        top = collections.Counter(" ".join(_LIT.sub("?", s).split())
                                  for s in b_seen).most_common(2)
        self.assertEqual(len(s_seen), len(b_seen), top)
        # 20 for the findings, 2 for the follow-ups (findings_followup):
        # a change here is a change to docs/insights.md "Staying fast".
        self.assertEqual(len(b_seen), STATEMENTS, top)
        for d in (small, big):
            got = {f["followup"]["kind"] for f in d["findings"]
                   if f["followup"]}
            self.assertEqual(got, {"task", "request"}, d["findings"])
        # Without the cap: the same statements, word for word (the cap
        # is applied after the reads), and more findings from them.
        for name, capped, seen in (("small", small, s_seen),
                                   ("big", big, b_seen)):
            every, e_seen = self.statements(name, cap=None)
            self.assertEqual(e_seen, seen)
            self.assertEqual(len(every["findings"]),
                             len(capped["findings"])
                             + sum(capped["more"].values()))
        self.assertTrue(big["more"], big["findings"])
        # Both sizes have something to say in every question.
        for d in (small, big):
            self.assertEqual([q["id"] for q in d["questions"]],
                             ["wrong", "stuck"], [f["sentence"] for f in
                                                  d["findings"]])


if __name__ == "__main__":
    unittest.main()
