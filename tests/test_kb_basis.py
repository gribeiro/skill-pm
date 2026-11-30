"""Claimed and observed outcomes (task kb-outcome-claimed-until-observed;
pmtool/kb.py outcome_basis, docs/kb/design.md section 7, "Claimed and
observed").

An outcome written by the author of a change, or by whoever merged it,
from the change's own tests is a claim; it is observed when someone else
saw it afterwards. The basis is derived from the columns every outcome has
(no migration, nothing rewritten), shown everywhere an outcome is, and
confirmed or refuted with ``pm kb confirm``.
"""

import json
import os

from pmtool import db, kb, kb_brief, kb_import, qa, runs, text_mask
from tests.test_kb import KBTestCase, as_user, clean_env
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import REAL_BUILTIN_DIR
from pmtool.plugins import kernel as kernel_mod
from unittest import mock
import unittest

T0 = "2026-11-20T10:00:00Z"
T1 = "2026-11-20T10:05:00Z"
T2 = "2026-11-22T09:00:00Z"


def prov(author, task=None, run=None, host="claude-code", writer=None):
    return {"writer": writer or ("user" if author == "you" else "agent"),
            "author": author, "host": host, "task": task, "run": run,
            "model": None, "commit": None}


def attempt(by, outcomes, created=T0):
    """An attempt as kb.get_entry gives it: ``by`` its provenance,
    ``outcomes`` ``[(provenance, created)]``, oldest first."""
    return {"provenance": by, "created": created,
            "outcomes": [{"status": "worked", "provenance": p, "created": c}
                         for p, c in outcomes]}


def basis(a):
    return [kb.outcome_basis(a, i) for i in range(len(a["outcomes"]))]


class TheRule(unittest.TestCase):
    """The derivation rule, one row per author and timing case."""

    W = prov("worker", "fix-lock", 1)

    CASES = [
        # (case, attempt's provenance, [(outcome provenance, created)],
        #  expected (basis, observer) of the last outcome)
        ("with its attempt, in one command (pm kb attempt --outcome)",
         W, [(W, T0)], ("claimed", None)),
        ("QA's attempt and outcome in one command: still its own claim",
         prov("qa", "qa-s20"), [(prov("qa", "qa-s20"), T0)],
         ("claimed", None)),
        ("the run's own worker, later",
         W, [(prov("worker", "fix-lock", 1), T1)], ("claimed", None)),
        ("the PM at review or merge, in the change's task",
         W, [(prov("pm", "fix-lock", 1), T1)], ("claimed", None)),
        ("the PM's --correct at review, in the change's task",
         W, [(W, T0), (prov("pm", "fix-lock", 1), T1)], ("claimed", None)),
        ("a squad lead's review in the change's task",
         W, [(prov("lead", "fix-lock"), T1)], ("claimed", None)),
        ("the worker correcting itself",
         W, [(W, T0), (prov("worker", "fix-lock", 1), T1)],
         ("claimed", None)),
        ("the PM correcting its own claim, no task named",
         prov("pm", "fix-lock"), [(prov("pm", "fix-lock"), T0),
                                  (prov("pm"), T2)], ("claimed", None)),
        ("QA, first outcome",
         W, [(prov("qa", "qa-s20", 1), T2)], ("observed", "qa")),
        ("QA, correcting a claim",
         W, [(W, T0), (prov("qa", "qa-s20", 1), T2)], ("observed", "qa")),
        ("the user on the board",
         W, [(prov("you", host="board"), T2)], ("observed", "you")),
        ("the user at a terminal, correcting",
         W, [(W, T0), (prov("you", host="terminal"), T2)],
         ("observed", "you")),
        ("the user's own attempt and outcome on the board, one command",
         prov("you", host="board"), [(prov("you", host="board"), T0)],
         ("claimed", None)),
        ("the PM with --observed-by qa-s20 (the outcome names QA's task)",
         W, [(W, T0), (prov("pm", "qa-s20"), T2)],
         ("observed", "task qa-s20")),
        ("a later run of another task that used the change",
         W, [(prov("worker", "next-task", 2), T2)],
         ("observed", "task next-task run 2")),
        ("a lead confirming the PM's claim, no task named",
         W, [(prov("pm", "fix-lock"), T1), (prov("lead"), T2)],
         ("observed", "lead")),
        ("the PM confirming a worker's claim, no task named",
         W, [(W, T0), (prov("pm"), T2)], ("observed", "pm")),
        ("attempt with no task; the PM at merge names one",
         prov("worker"), [(prov("worker"), T0), (prov("pm", "fix-lock"), T1)],
         ("claimed", None)),
        # An import file is text anyone can write: what it says about who
        # saw an outcome is its statement (kb.stated_basis), and the
        # outcome is a claim here (qa-bug-kb-import-heading-says-observed).
        ("imported, dated by day only, the file says qa",
         prov("worker", host="import"), [(prov("qa", host="import"),
                                          "2026-11-21")],
         ("claimed", None)),
        ("imported, the file says another task saw it",
         prov("worker", "fix-lock", host="import"),
         [(prov("pm", "qa-s20", host="import"), T2)], ("claimed", None)),
        ("QA observing an imported claim here",
         prov("worker", host="import"), [(prov("qa", host="import"), T1),
                                         (prov("qa", "qa-s20", 1), T2)],
         ("observed", "qa")),
        ("imported, same full timestamp and author as its attempt",
         prov("pm", "t", host="import"), [(prov("pm", "t", host="import"),
                                           T0)], ("claimed", None)),
    ]

    def test_table(self):
        for case, by, outs, want in self.CASES:
            with self.subTest(case=case):
                a = attempt(by, outs)
                self.assertEqual(basis(a)[-1], want)

    def test_what_an_import_file_says(self):
        """kb.stated_basis reads an imported outcome's columns by the
        native rule: what its file says, shown as the file's statement."""
        a = attempt(prov("worker", host="import"),
                    [(prov("qa", host="import"), "2026-11-21")])
        self.assertEqual(kb.stated_basis(a, 0), ("observed", "qa"))
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        o = lab["outcome"]
        self.assertEqual((o["basis"], o["observer"], o["file_says"],
                          o["check"]),
                         ("claimed", None, "observed by qa",
                          "the file says it was observed by qa"))
        self.assertTrue(lab["awaiting"])
        self.assertEqual(lab["status_label"],
                         "worked (imported, the file says observed by qa)")
        a = attempt(prov("worker", host="import"),
                    [(prov("agent", host="import"), "2026-11-21")])
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        self.assertEqual(lab["status_label"],
                         "worked (imported claim, not yet observed)")
        a["outcomes"][0]["status"] = "failed"
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        self.assertEqual(lab["status_label"], "failed (imported claim)")
        # A native outcome never carries the file's words.
        a = attempt(self.W, [(prov("qa", "qa-s20"), T2)])
        o = kb._label(dict(a, outcome=a["outcomes"][-1]))["outcome"]
        self.assertNotIn("file_says", o)

    def test_words(self):
        a = attempt(self.W, [(self.W, T0)])
        kb._label(dict(a, outcome=a["outcomes"][-1]))
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        self.assertTrue(lab["awaiting"])
        self.assertEqual(lab["status_label"],
                         "worked (claimed, not yet observed)")
        self.assertEqual(lab["outcomes"][0]["check"], "claimed")
        a = attempt(self.W, [(self.W, T0), (prov("qa", "qa-s20"), T2)])
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        self.assertFalse(lab["awaiting"])
        self.assertEqual(lab["status_label"],
                         "worked (confirmed, observed by qa)")
        # A claimed failure doesn't wait on anyone.
        a = attempt(self.W, [(self.W, T0)])
        a["outcomes"][0]["status"] = "failed"
        lab = kb._label(dict(a, outcome=a["outcomes"][-1]))
        self.assertEqual((lab["awaiting"], lab["status_label"]),
                         (False, "failed (claimed)"))
        self.assertEqual(kb.counts_text({"worked": 2, "failed": 1},
                                        {"worked": 1}, 3),
                         "3 attempts: 2 worked (1 claimed), 1 failed")


class ExistingOutcomes(KBTestCase):
    """Outcomes written before the rule existed, as raw rows: read with the
    same rule, nothing rewritten."""

    # (author, host, attempt task, outcome task, same time as the attempt,
    #  later outcome by (author, task) or None), expected current basis.
    SEEDED = [
        ("pm", "claude-code", "fix-a", "fix-a", True, None, "claimed"),
        ("worker", "claude-code", "fix-b", "fix-b", True, None, "claimed"),
        ("worker", "claude-code", "fix-c", "fix-c", False, None, "claimed"),
        ("worker", "claude-code", "fix-d", "fix-d", True, ("pm", "fix-d"),
         "claimed"),
        ("pm", "claude-code", "fix-e", "fix-e", True, ("pm", "fix-e"),
         "claimed"),
        ("pm", "claude-code", "fix-f", "fix-f", True, ("pm", None),
         "claimed"),
        ("worker", "claude-code", "fix-g", "fix-g", True, ("qa", "qa-s18"),
         "observed"),
        ("pm", "claude-code", "fix-h", "fix-h", True,
         ("worker", "qa-s18"), "observed"),
        ("worker", "claude-code", "fix-i", "fix-i", True, ("lead", None),
         "observed"),
        ("worker", "claude-code", "fix-j", "fix-j", False, None, "claimed"),
        ("qa", "claude-code", "qa-s18", "qa-s18", False, None, "observed"),
        ("you", "board", None, None, False, None, "observed"),
    ]

    def seed(self):
        kb.add_entry(self.conn, "demo", "old", "Old entry",
                     prov={"writer": "agent", "author": "pm"},
                     writer="agent")
        eid = self.conn.execute("SELECT id FROM kb_entries WHERE slug ="
                                " 'old'").fetchone()[0]
        with self.conn:
            for seq, (author, host, atask, otask, same, later, _) in \
                    enumerate(self.SEEDED, 1):
                aid = self.conn.execute(
                    "INSERT INTO kb_attempts (entry_id, seq, change, writer,"
                    " author, host, task, created) VALUES (?, ?, ?, 'agent',"
                    " 'worker', 'claude-code', ?, ?)",
                    (eid, seq, "change %d" % seq, atask, T0)).lastrowid
                w = "user" if author == "you" else "agent"
                if same and author != "worker":
                    # Rule 0 needs the attempt's author: give it this one.
                    self.conn.execute("UPDATE kb_attempts SET author = ?"
                                      " WHERE id = ?", (author, aid))
                first = self.conn.execute(
                    "INSERT INTO kb_outcomes (attempt_id, status, observed,"
                    " writer, author, host, task, created) VALUES (?,"
                    " 'worked', 'Claimed at merge, to be observed by QA', ?,"
                    " ?, ?, ?, ?)", (aid, w, author, host, otask,
                                     T0 if same else T1)).lastrowid
                if later:
                    self.conn.execute(
                        "INSERT INTO kb_outcomes (attempt_id, status,"
                        " observed, corrects, writer, author, host, task,"
                        " created) VALUES (?, 'worked', 'seen', ?, 'agent',"
                        " ?, 'claude-code', ?, ?)",
                        (aid, first, later[0], later[1], T2))

    def test_seeded_set_reads_by_the_rule_and_nothing_changes(self):
        for t in ("fix-a", "fix-b", "fix-c", "fix-d", "fix-e", "fix-f",
                  "fix-g", "fix-h", "fix-i", "fix-j", "qa-s18"):
            db.add_task(self.conn, "demo", t, t)
        self.seed()
        before = (self.rows("kb_outcomes"), self.rows("kb_attempts"))
        changes = self.conn.total_changes
        e = kb.get_entry(self.conn, "demo", "old")
        got = [a["basis"] for a in e["attempts"]]
        self.assertEqual(got, [c[-1] for c in self.SEEDED])
        self.assertEqual((got.count("claimed"), got.count("observed")),
                         (7, 5))
        self.assertEqual(e["counts"]["claimed"], 7)
        self.assertEqual(e["claims"], {"worked": 7})
        # Lists, search and the claimed list read the same.
        row = kb.list_entries(self.conn, "demo")[0]
        self.assertEqual(row["counts"]["claimed"], 7)
        self.assertEqual(len(kb.claimed_outcomes(self.conn, "demo")), 7)
        self.assertEqual(kb.search(self.conn, "demo", "Old")[0]["claims"],
                         {"worked": 7})
        self.assertIn("12 attempts: 12 worked (7 claimed)",
                      self.pm("kb", "show", "old"))
        self.assertIn("(12 attempts: 12 worked (7 claimed))",
                      self.pm("kb", "list"))
        self.assertIn("(12 attempts: 12 worked (7 claimed))",
                      self.pm("kb", "search", "Old"))
        self.assertEqual((self.rows("kb_outcomes"), self.rows("kb_attempts")),
                         before)
        self.assertEqual(self.conn.total_changes, changes)


class Confirm(KBTestCase):
    """pm kb confirm: by the PM naming the observer, a lead, QA and the
    user; refused for another claim, before anything is written."""

    def setUp(self):
        super().setUp()
        for t in ("fix-lock", "qa-s20"):
            db.add_task(self.conn, "demo", t, t)
        runs.start_run(self.conn, "demo", "qa-s20")
        self.pm("kb", "add", "lock", "Merge lock")

    def claim(self, author="worker"):
        """A worker's attempt and its own outcome (one command)."""
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-lock"):
            return self.pj("kb", "attempt", "lock", "--change", "retry",
                           "--outcome", "worked", "--observed", "20/20",
                           "--author", author)["seq"]

    def confirm(self, n, *argv, **env):
        with clean_env(**env):
            return self.run_pm("-p", "demo", "kb", "confirm", "lock", str(n),
                               *argv)

    def outcomes(self, n):
        a = [x for x in kb.get_entry(self.conn, "demo", "lock")["attempts"]
             if x["seq"] == n][0]
        return a

    def test_pm_names_the_observer(self):
        n = self.claim()
        rc, out, err = self.confirm(n, "--observed", "qa: 20/20 on main",
                                    "--author", "pm", "--observed-by",
                                    "qa-s20#1", CLAUDECODE="1")
        self.assertEqual(rc, 0, err)
        self.assertIn("worked, observed by task qa-s20 run 1 (confirms "
                      "worked; the earlier outcome is kept)", out)
        a = self.outcomes(n)
        self.assertEqual([o["basis"] for o in a["outcomes"]],
                         ["claimed", "observed"])
        self.assertEqual(a["outcomes"][1]["provenance"]["task"], "qa-s20")
        self.assertFalse(a["awaiting"])
        ev = [d for k, d in self.events() if k == "kb_outcome"][-1]
        self.assertEqual((ev["basis"], ev["observer"]),
                         ("observed", "task qa-s20 run 1"))

    def test_pm_refutes(self):
        n = self.claim()
        rc, out, err = self.confirm(n, "--observed", "qa: fails at 390",
                                    "--status", "failed", "--author", "pm",
                                    "--observed-by", "qa-s20",
                                    CLAUDECODE="1")
        self.assertEqual(rc, 0, err)
        a = self.outcomes(n)
        self.assertEqual(a["status_label"],
                         "failed (corrected, observed by task qa-s20)")
        self.assertEqual(a["outcomes"][0]["status"], "worked")  # kept

    def test_lead_qa_and_user(self):
        for who, env, argv in (
                ("lead", {"PM_AGENT": "1"}, ("--author", "lead")),
                ("qa", {"CLAUDECODE": "1"}, ("--author", "qa"))):
            with self.subTest(who=who):
                n = self.claim()
                rc, out, err = self.confirm(n, "--observed", "seen", *argv,
                                            **env)
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.outcomes(n)["outcomes"][-1]["observer"],
                                 who)
        n = self.claim()
        with as_user():
            self.pm("kb", "confirm", "lock", str(n), "--observed",
                    "I ran it", "--status", "mixed")
        a = self.outcomes(n)
        self.assertEqual((a["outcome"]["status"], a["outcome"]["observer"]),
                         ("mixed", "you"))

    def test_refused_and_nothing_written(self):
        n = self.claim()
        before = (self.rows("kb_outcomes"), len(self.events()))
        # The worker on its own change: another claim.
        rc, _, err = self.confirm(n, "--observed", "still passes",
                                  PM_AGENT="1", PM_WORKER_TASK="fix-lock")
        self.assertEqual(rc, 2)
        self.assertIn("this would be another claim on attempt %d of lock" % n,
                      err)
        self.assertIn("the change's own task (fix-lock)", err)
        # The PM in the change's task, naming no observer.
        rc, _, err = self.confirm(n, "--observed", "x", "--author", "pm",
                                  "--task", "fix-lock", CLAUDECODE="1")
        self.assertEqual(rc, 2)
        self.assertIn("--observed-by TASK[#RUN]", err)
        # A worker may not name another task as its observer.
        rc, _, err = self.confirm(n, "--observed", "x", "--observed-by",
                                  "qa-s20", PM_AGENT="1",
                                  PM_WORKER_TASK="fix-lock")
        self.assertEqual(rc, 2)
        self.assertIn("--observed-by is for the PM, a squad lead, QA", err)
        # Nothing to confirm, nothing seen, no such observer.
        n2 = self.pj("kb", "attempt", "lock", "--change", "c")["seq"]
        rc, _, err = self.confirm(n2, "--observed", "x", "--author", "qa",
                                  CLAUDECODE="1")
        self.assertIn("has no outcome to confirm yet", err)
        rc, _, err = self.confirm(n, "--observed", " ", "--author", "qa",
                                  CLAUDECODE="1")
        self.assertIn("--observed is needed", err)
        rc, _, err = self.confirm(n, "--observed", "x", "--author", "pm",
                                  "--observed-by", "nope", CLAUDECODE="1")
        self.assertEqual(rc, 2)
        self.assertEqual(self.rows("kb_outcomes"), before[0])
        self.assertEqual(len([e for e in self.events()
                              if e[0] == "kb_outcome"]),
                         len([e for e in self.events()[:before[1]]
                              if e[0] == "kb_outcome"]))

    def test_outcome_takes_observed_by_too(self):
        n = self.claim()
        with clean_env(CLAUDECODE="1"):
            a = self.pj("kb", "outcome", "lock", str(n), "worked",
                        "--correct", "--author", "pm", "--observed-by",
                        "qa-s20", "--observed", "QA report row 4")
        self.assertEqual(a["outcome"]["basis"], "observed")
        rc, _, err = self.confirm(n, "--observed", "x", "--author", "pm",
                                  "--observed-by", "qa-s20", "--task",
                                  "fix-lock", CLAUDECODE="1")
        self.assertIn("leave out --task and --run", err)


class WhatWaits(KBTestCase):
    """pm kb list --claimed, pm status's knowledge, the merge reminder and
    QA's sprint brief."""

    def setUp(self):
        super().setUp()
        for t in ("fix-a", "fix-b", "other"):
            db.add_task(self.conn, "demo", t, t)
        self.pm("kb", "add", "lock", "Merge lock")
        self.pm("kb", "add", "sweep", "Slow sweep")
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-a"):
            self.pm("kb", "attempt", "lock", "--change", "a", "--outcome",
                    "worked", "--author", "worker")
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-b"):
            self.pm("kb", "attempt", "sweep", "--change", "b", "--outcome",
                    "mixed", "--author", "worker")
            self.pm("kb", "attempt", "sweep", "--change", "c", "--outcome",
                    "failed", "--author", "worker")
        t = db.get_task(self.conn, "demo", "fix-a")
        db.log_event(self.conn, "demo", "merge", t["id"],
                     {"merge_sha": "abc1234def5678"})

    def test_claimed_list_oldest_first_with_task_and_merge(self):
        d = self.pj("kb", "list", "--claimed")
        rows = d["claimed"]
        self.assertEqual([(r["entry"], r["attempt"], r["status"])
                          for r in rows], [("lock", 1, "worked"),
                                           ("sweep", 1, "mixed")])
        self.assertEqual(rows[0]["merge_sha"], "abc1234def5678")
        self.assertIsNone(rows[1]["merge_sha"])
        self.assertEqual(rows[0]["attempt_task"], "fix-a")
        out = self.pm("kb", "list", "--claimed")
        self.assertIn("2 claimed outcomes not yet observed, oldest first", out)
        self.assertIn("lock #1  worked  claimed by worker", out)
        self.assertIn("task fix-a  merged abc1234def56", out)
        self.assertIn("task fix-b  not merged", out)
        self.assertEqual([r["entry"] for r in self.pj(
            "kb", "list", "--claimed", "--task", "fix-b")["claimed"]],
            ["sweep"])
        err = self.pm_err("kb", "list", "--claimed", "--kind", "page")
        self.assertIn("--claimed lists outcomes", err)

    def test_status_counts_and_reminder(self):
        self.pm("kb", "attempt", "lock", "--change", "pending one",
                "--task", "fix-a")
        k = self.pj("status")["knowledge"]
        self.assertEqual((k["pending"], k["claimed"]), (1, 2))
        self.assertIn("1 attempt awaiting an outcome; 2 claimed outcomes not "
                      "yet observed (pm kb list --claimed)", self.pm("status"))
        r = kb_brief.reminder(self.conn, "demo", "fix-a")
        self.assertEqual(r["claim"], kb_brief.CLAIM_LINE)
        self.assertTrue(r["text"].endswith(kb_brief.CLAIM_LINE))
        self.assertIn("An outcome recorded now is a claim", r["text"])
        self.assertEqual(r["claim"].count("\n"), 0)

    def test_qa_brief_lists_the_delivered_tasks_claims(self):
        delivered = [{"slug": "fix-a", "title": "A", "done_definition": "d",
                      "merge_sha": "abc1234"},
                     {"slug": "fix-b", "title": "B", "done_definition": "d",
                      "merge_sha": None}]
        detail = qa.kb_section(self.conn, "demo", {"name": "Sprint 20"},
                               delivered, "QA of Sprint 20.", task="qa-s20")
        self.assertIn("## Claimed outcomes to confirm or refute", detail)
        self.assertIn("2 outcomes of the delivered tasks are claimed", detail)
        self.assertIn("- `lock` attempt 1: worked, claimed by worker on ",
                      detail)
        self.assertIn("for task fix-a (merged abc1234def56)", detail)
        self.assertIn("- `sweep` attempt 1: mixed", detail)
        self.assertNotIn("`sweep` attempt 2", detail)  # a claimed failure
        self.assertIn("pm kb confirm ENTRY N --observed", detail)
        # Outside the brief's fence, before it.
        self.assertLess(detail.index("Claimed outcomes to confirm"),
                        detail.index(kb_brief.HEADING))
        none = kb_brief.claims_section(self.conn, "demo", ["other"])
        self.assertEqual(none, "")


class ImportExport(KBTestCase):
    """pm kb export --format import, then pm kb import elsewhere: every
    outcome comes in as a claim with what the file says about who saw it
    (an observation made here says so, and is noted at import); nothing
    is upgraded, and importing it back where it came from changes
    nothing."""

    def test_round_trip(self):
        for t in ("fix-lock", "qa-s20"):
            db.add_task(self.conn, "demo", t, t)
        self.pm("kb", "add", "lock", "Merge lock", "--summary", "d",
                "--tag", "git", "--link", "fix-lock")
        self.pm("kb", "add", "page", "A page", "--kind", "page", "--body",
                "x" * 20000)
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-lock"):
            for c in ("one", "two", "three", "four"):
                self.pm("kb", "attempt", "lock", "--change", c, "--outcome",
                        "worked", "--author", "worker")
        with clean_env(CLAUDECODE="1"):
            self.pm("kb", "confirm", "lock", "2", "--observed", "qa",
                    "--author", "qa")
            self.pm("kb", "confirm", "lock", "3", "--observed", "relayed",
                    "--author", "pm", "--observed-by", "qa-s20")
        with as_user():
            self.pm("kb", "confirm", "lock", "4", "--observed", "mine",
                    "--status", "failed")
        src = kb.get_entry(self.conn, "demo", "lock")
        path = os.path.join(self.tmp, "export.json")
        self.pm("kb", "export", "--format", "import", "--out", path)
        doc = json.load(open(path, encoding="utf-8"))
        self.assertEqual((doc["format"], doc["version"]),
                         ("pm-kb-import", 1))
        lock = [e for e in doc["entries"] if e["slug"] == "lock"][0]
        self.assertEqual([[o["basis"] for o in a["outcomes"]]
                          for a in lock["attempts"]],
                         [["claimed"], ["claimed", "observed"],
                          ["claimed", "observed"], ["claimed", "observed"]])
        # Into another project with the same tasks.
        db.upsert_project(self.conn, "other")
        for t in ("fix-lock", "qa-s20"):
            db.add_task(self.conn, "other", t, t)
        doc["project"] = "other"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        d = self.j("-p", "other", "kb", "import", path)
        got = kb.get_entry(self.conn, "other", "lock")
        # Every imported outcome is a claim there: the file's statement,
        # never pm's knowledge (qa-bug-kb-import-heading-says-observed).
        # The observations made here come in as claims, and say so: the
        # file's words on each, a note for each at import.
        self.assertEqual([[o["basis"] for o in a["outcomes"]]
                          for a in got["attempts"]],
                         [["claimed"], ["claimed", "claimed"],
                          ["claimed", "claimed"], ["claimed", "claimed"]])
        # The user's observation comes in as an agent's (a file can't
        # speak for the user): another author's, so the file says it was
        # observed by an agent.
        self.assertEqual([[o.get("file_says") for o in a["outcomes"]]
                          for a in got["attempts"]],
                         [["claimed"], ["claimed", "observed by qa"],
                          ["claimed", "observed by task qa-s20"],
                          ["claimed", "observed by agent"]])
        self.assertEqual([a["status_label"] for a in got["attempts"]], [
            "worked (imported claim, not yet observed)",
            "worked (confirmed, imported, the file says observed by qa)",
            "worked (confirmed, imported, the file says observed by task "
            "qa-s20)",
            "failed (corrected, imported, the file says observed by "
            "agent)"])
        self.assertEqual(len(d["notes"]), 3, d["notes"])
        self.assertIn("the file says the outcome worked was observed; it "
                      "reads claimed here", d["notes"][0])
        # Exported from there, a claim stays a claim: a round trip never
        # upgrades one.
        again = kb_import.export(self.conn, "other")
        lock2 = [e for e in again["entries"] if e["slug"] == "lock"][0]
        self.assertEqual({o["basis"] for a in lock2["attempts"]
                          for o in a["outcomes"]}, {"claimed"})
        # Back into the project it came from: nothing is added, and the
        # observations made there stay observed.
        doc["project"] = "demo"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        back = self.pj("kb", "import", path)
        self.assertEqual((back["counts"]["attempts"],
                          back["counts"]["outcomes"]), (0, 0))
        self.assertEqual([[o["basis"] for o in a["outcomes"]] for a in
                          kb.get_entry(self.conn, "demo", "lock")
                          ["attempts"]],
                         [[o["basis"] for o in a["outcomes"]]
                          for a in src["attempts"]])
        doc["project"] = "other"
        # A file whose basis the columns don't carry says so.
        bad = {"format": "pm-kb-import", "version": 1, "entries": [{
            "slug": "x", "title": "X", "attempts": [{
                "change": "c", "author": "pm", "task": "fix-lock",
                "outcomes": [{"status": "worked", "author": "pm",
                              "task": "fix-lock", "basis": "observed"}]}]}]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(bad, f)
        d2 = self.j("-p", "other", "kb", "import", path, "--dry-run")
        self.assertIn("the file says the outcome worked was observed; it "
                      "reads claimed here", " ".join(d2["notes"]))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        self.assertEqual(len(kb.get_entry(self.conn, "other", "page")["body"]),
                         20000)
        # Importing it again adds nothing.
        d = self.j("-p", "other", "kb", "import", path)
        self.assertEqual(d["counts"]["outcomes"], 0)
        self.assertEqual(d["counts"]["attempts"], 0)

    def test_older_files_and_bad_keys(self):
        parsed = kb_import.parse({"format": "pm-kb-import", "version": 1,
                                  "entries": [{"slug": "e", "title": "E",
                                               "attempts": [{
                                                   "change": "c",
                                                   "outcome": {
                                                       "status": "worked",
                                                       "checked_by": "qa"}}]}]})
        o = parsed["entries"][0]["attempts"][0]["outcomes"]
        self.assertEqual(o[0]["claim"]["author"], "qa")
        for bad, msg in (({"outcome": {"status": "worked"},
                           "outcomes": []}, "outcome or outcomes"),
                         ({"outcomes": [{"status": "worked",
                                         "basis": "seen"}]}, "basis must be"),
                         ({"outcomes": [{"status": "worked", "author": "pm",
                                         "checked_by": "qa"}]},
                          "give one")):
            with self.subTest(msg=msg):
                with self.assertRaisesRegex(kb_import.ImportError_, msg):
                    kb_import.parse({"format": "pm-kb-import", "version": 1,
                                     "entries": [{"slug": "e", "title": "E",
                                                  "attempts": [dict(
                                                      {"change": "c"},
                                                      **bad)]}]})


class BoardConfirm(BoardPluginTestCase):
    """The user's Confirm or Refute on the Knowledge page is an
    observation (the outcome route, correct: true)."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        try:
            kb.add_entry(conn, "alpha", "lock", "Merge lock")
            kb.add_attempt(conn, "alpha", "lock", "retry", outcome="worked",
                           observed="20/20", writer=text_mask.AGENT,
                           prov={"writer": "agent", "author": "worker"})
        finally:
            conn.close()

    def test_confirm_and_refute_from_the_board(self):
        rows = self.json("GET", "/api/x/kb/alpha")["entries"]
        self.assertEqual((rows[0]["counts"]["claimed"], rows[0]["claims"]),
                         (1, {"worked": 1}))
        a = self.json("POST", "/api/x/kb/alpha/lock/attempts/1/outcome",
                      body={"status": "failed", "observed": "it hung",
                            "correct": True})
        self.assertEqual((a["outcome"]["basis"], a["outcome"]["observer"],
                          a["outcome"]["check"]),
                         ("observed", "you", "observed by you"))
        self.assertEqual(a["status_label"],
                         "failed (corrected, observed by you)")
        rows = self.json("GET", "/api/x/kb/alpha")["entries"]
        self.assertEqual(rows[0]["counts"]["claimed"], 0)


class ExpectedObserver(KBTestCase):
    """--observer: who a claim says will observe it, shown with the claim;
    a claim naming nobody stands out in pm kb list --claimed and QA's
    sprint brief. No enforcement."""

    def setUp(self):
        super().setUp()
        db.add_task(self.conn, "demo", "fix-a", "A")
        self.pm("kb", "add", "lock", "Merge lock")
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-a"):
            self.pm("kb", "attempt", "lock", "--change", "a", "--outcome",
                    "worked", "--author", "worker", "--observer",
                    "QA: qa-sprint-20")
            self.pm("kb", "attempt", "lock", "--change", "b", "--outcome",
                    "worked", "--author", "worker")
            self.pm("kb", "attempt", "lock", "--change", "c")
            self.pm("kb", "outcome", "lock", "3", "mixed", "--observer",
                    "real use: the first real pm home migrate --rollback")

    def test_shown_with_the_claim_and_missing_ones_stand_out(self):
        e = kb.get_entry(self.conn, "demo", "lock")
        self.assertEqual([a["outcome"]["expected_observer"]
                          for a in e["attempts"]],
                         ["QA: qa-sprint-20", None, "real use: the first real "
                          "pm home migrate --rollback"])
        md = self.pm("kb", "show", "lock")
        self.assertIn("worked (claimed; to be observed by: QA: qa-sprint-20)",
                      md)
        self.assertIn("worked (claimed; no observer named)", md)
        rows = self.pj("kb", "list", "--claimed")["claimed"]
        self.assertEqual([r["expected_observer"] is None for r in rows],
                         [False, True, False])
        out = self.pm("kb", "list", "--claimed")
        self.assertIn("1 names no observer", out)
        self.assertIn("lock #2  worked  claimed by worker", out)
        self.assertEqual(out.count("NO OBSERVER NAMED"), 1)
        sec = kb_brief.claims_section(self.conn, "demo", ["fix-a"])
        self.assertIn("1 of them names no observer", sec)
        self.assertEqual(sec.count("NO OBSERVER NAMED"), 1)
        # The observer's text is the author's: it stays in the entry.
        self.assertNotIn("qa-sprint-20", sec)
        self.assertIn("observer named (`pm kb show lock`)", sec)
        # It stays with the claim after an observation, which names none.
        with clean_env(CLAUDECODE="1"):
            self.pm("kb", "confirm", "lock", "1", "--observed", "ok",
                    "--author", "qa")
        md = self.pm("kb", "show", "lock")
        self.assertIn("worked (claimed; to be observed by: QA: qa-sprint-20)",
                      md)
        self.assertEqual(len(self.pj("kb", "list", "--claimed")["claimed"]),
                         2)

    def test_checked_masked_and_carried_by_export(self):
        err = self.pm_err("kb", "attempt", "lock", "--change", "d",
                          "--observer", "QA")
        self.assertIn("--observer goes with --outcome", err)
        err = self.pm_err("kb", "outcome", "lock", "2", "worked", "--correct",
                          "--observer", "x" * 201)
        self.assertIn("observer", err)
        doc = self.pj("kb", "export", "--format", "import")["document"]
        outs = [a["outcomes"][0] for a in doc["entries"][0]["attempts"]]
        self.assertEqual(outs[0]["expected_observer"], "QA: qa-sprint-20")
        self.assertNotIn("expected_observer", outs[1])


# ---------------------------------------------------------------- Chrome

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402


def _seed_claims(conn):
    from tests.test_kb_board import seed_kb
    seed_kb(conn)
    w = {"writer": "agent", "author": "worker", "host": "claude-code"}
    kb.add_entry(conn, "demo", "header-overflow", "The header overflows at "
                 "widths nobody measured", summary="Each change was measured "
                 "at a few widths.", tags=["board"], writer="agent", prov=w)
    kb.add_attempt(conn, "demo", "header-overflow", "Measure every width "
                   "from 320 to 1600 in the sweep.", outcome="worked",
                   observed="test_header_sweep passes.", writer="agent",
                   prov=w, expected_observer="QA: qa-sprint-20")
    kb.add_attempt(conn, "demo", "header-overflow", "Wrap the filters row.",
                   outcome="worked", observed="passes at 390.",
                   writer="agent", prov=w)
    kb.record_outcome(conn, "demo", "header-overflow", 2, "worked",
                      observed="QA's sweep at 390, 1024, 1440: no overflow.",
                      correct=True, writer="agent",
                      prov={"writer": "agent", "author": "qa",
                            "host": "claude-code"})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestClaimedOnThePage(unittest.TestCase):
    """The Knowledge page: a claimed status is an outlined, dashed badge
    with "Claimed" beside it, an observed one filled; the Claimed filter;
    Confirm and Refute from the keyboard, as the user's observation."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=10, prepare=_seed_claims)

    def entry(self):
        from tests.test_kb_board import open_kb, scheme
        if self.b.js("innerWidth") == 1440:
            scheme(self.b, "light")
        open_kb(self.b, "entry=header-overflow")
        self.b.wait("document.querySelectorAll('.kb-attempt').length === 2")

    def test_claimed_and_observed_look_different_everywhere(self):
        from tests.test_kb_board import scheme
        b = self.b
        for w, h in ((390, 844), (1024, 768), (1440, 900)):
            for sch in ("light", "dark"):
                with self.subTest(width=w, scheme=sch):
                    b.size(w, h)
                    scheme(b, sch)
                    self.entry()
                    self.assertLessEqual(b.js(
                        "document.documentElement.scrollWidth - innerWidth"),
                        0)
                    st = b.js("""(() => {
                      const c = document.querySelector('#kb-attempt-1 .kb-attempt-head .kb-status');
                      const o = document.querySelector('#kb-attempt-2 .kb-attempt-head .kb-status');
                      const cs = getComputedStyle(c), os = getComputedStyle(o);
                      return [c.dataset.basis, cs.borderTopStyle, cs.backgroundColor,
                              o.dataset.basis, os.borderTopStyle, os.backgroundColor,
                              document.querySelector('#kb-attempt-1 .kb-basis').textContent,
                              document.querySelector('#kb-attempt-2 .kb-basis').textContent,
                              getComputedStyle(document.getElementById('kb-attempt-1')).borderLeftStyle];
                    })()""")
                    self.assertEqual(st[0], "claimed")
                    self.assertEqual(st[1], "dashed")
                    self.assertEqual(st[2], "rgba(0, 0, 0, 0)")
                    self.assertEqual(st[3], "observed")
                    self.assertNotEqual(st[4], "dashed")
                    self.assertNotEqual(st[5], "rgba(0, 0, 0, 0)")
                    self.assertEqual(st[6], "Claimed, not yet observed")
                    self.assertEqual(st[7], "Observed by qa")
                    self.assertEqual(st[8], "dashed")
                    text = b.js("document.getElementById('kb-attempt-1')"
                                ".innerText")
                    self.assertIn("To be observed by QA: qa-sprint-20", text)
                    b.shot("kb-claimed-entry-%d-%s" % (w, sch))
                    from tests.test_kb_board import open_kb
                    open_kb(b)
                    self.assertLessEqual(b.js(
                        "document.documentElement.scrollWidth - innerWidth"),
                        0)
                    b.shot("kb-claimed-list-%d-%s" % (w, sch))

    def test_claimed_filter(self):
        from tests.test_kb_board import open_kb
        b = self.b
        b.size(1440, 900)
        from tests.test_kb_board import scheme
        scheme(b, "light")
        open_kb(b)
        self.assertTrue(b.js("!document.querySelector('.kb-claimed').hidden"))
        b.js("document.querySelector('.kb-claimed').focus()")
        b.key("Enter")
        b.wait("document.querySelector('.kb-claimed').getAttribute("
               "'aria-pressed') === 'true'")
        rows = b.js("[...document.querySelectorAll('.kb-row-title')]"
                    ".map(n => n.textContent)")
        # merge-lock-timeout (a PM claim, mixed) and header-overflow.
        self.assertEqual(len(rows), 2, rows)
        meta = b.js("document.querySelector('.kb-list').innerText")
        self.assertIn("2 worked (1 claimed)", meta)
        self.assertIn("1 mixed (claimed)", meta)
        b.shot("kb-claimed-filter-1440-light")
        b.key("Enter")
        b.wait("document.querySelector('.kb-claimed').getAttribute("
               "'aria-pressed') === 'false'")

    def test_confirm_and_refute_from_the_keyboard(self):
        b = self.b
        b.size(1440, 900)
        self.entry()
        # Keyboard order inside the claimed attempt: Confirm, then Refute.
        b.js("document.querySelector('[data-k=\"outcome:1\"]').focus()")
        self.assertEqual(b.js("document.activeElement.textContent"),
                         "Confirm")
        b.key("Tab")
        self.assertEqual(b.js("document.activeElement.textContent"),
                         "Refute")
        b.js("document.querySelector('[data-k=\"outcome:1\"]').focus()")
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog').open")
        self.assertEqual(b.js("document.getElementById('kb-dialog-h')"
                              ".textContent"), "Confirm attempt 1")
        self.assertEqual(b.js("document.activeElement.tagName"), "TEXTAREA")
        b.wait("getComputedStyle(document.getElementById('kb-dialog'))"
               ".opacity === '1'")
        b.shot("kb-confirm-dialog-1440-light")
        # Nothing typed: refused in the form.
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        self.assertIn("is needed", b.js("document.querySelector("
                                        "'#kb-dialog .field-error:not([hidden])')"
                                        ".textContent"))
        for ch in "Ran the sweep":
            b.key(ch)
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        b.wait("document.getElementById('kb-attempt-1') && document"
               ".getElementById('kb-attempt-1').dataset.basis === 'observed'")
        b.wait("document.activeElement.dataset.k === 'outcome:1'")
        self.assertEqual(b.js("document.activeElement.textContent"),
                         "Correct outcome")
        self.assertIn("Observed by you", b.js(
            "document.getElementById('kb-attempt-1').innerText"))
        conn = db.connect(b.db_path)
        self.addCleanup(conn.close)
        a = kb.get_entry(conn, "demo", "header-overflow")["attempts"][0]
        self.assertEqual((a["outcome"]["observer"], a["outcome"]["observed"],
                          len(a["outcomes"])), ("you", "Ran the sweep", 2))
        # Refute the other claim (merge-lock-timeout attempt 2, mixed).
        from tests.test_kb_board import open_kb
        open_kb(b, "entry=merge-lock-timeout")
        b.wait("!!document.querySelector('[data-k=\"refute:2\"]')")
        b.js("document.querySelector('[data-k=\"refute:2\"]').focus()")
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog').open")
        opts = b.js("[...document.querySelectorAll('#kb-dialog input[type=radio]')]"
                    ".map(n => n.value)")
        self.assertNotIn("mixed", opts)
        b.js("document.querySelector('#kb-dialog input[value=failed]').click();"
             "document.querySelector('#kb-dialog textarea').value = "
             "'CI hit the lock again on Tuesday.'")
        b.js("document.querySelector('#kb-dialog button.primary').click()")
        b.wait("document.getElementById('kb-attempt-2').dataset.status === 'failed'")
        self.assertIn("Failed (corrected)", b.js(
            "document.getElementById('kb-attempt-2').innerText"))
        b.shot("kb-refuted-1440-light")


if __name__ == "__main__":
    unittest.main()
