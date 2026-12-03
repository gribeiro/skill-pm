"""``pm kb import`` (pmtool/kb_import.py), the seed file
``docs/kb/seed/servicepm.json``, and an end-to-end run with a fake agent:
the worker's brief carries an entry, the worker records an attempt with a
prediction, the run finishes, the PM records the outcome, and the next
brief contains it (kb-docs-seed)."""

import inspect
import json
import os
import pathlib
import re
import sys

from pmtool import db, kb, kb_brief, kb_import, text_mask
from pmtool.plugins import state as state_mod
from tests.test_kb import KBTestCase, as_user
from tests.test_text_mask import planted
from tests.test_worker_runtime import WorkerCase

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEED = ROOT / "docs" / "kb" / "seed" / "servicepm.json"
SHA = "48173d58a3adc4b1b2c3d4e5f60718293a4b5c6d"


def doc(*entries, **top):
    d = {"format": "pm-kb-import", "version": 1, "entries": list(entries)}
    d.update(top)
    return d


def problem(slug="merge-lock", attempts=(), **extra):
    e = {"slug": slug, "title": "Merge lock times out",
         "summary": "A crashed merge leaves index.lock behind",
         "tags": ["git"], "links": ["flaky"], "attempts": list(attempts)}
    e.update(extra)
    return e


def attempt(key, change, outcome=None, **claims):
    a = dict({"key": key, "change": change, "predicted": "test_merge 20/20",
              "author": "worker", "task": "old-task", "commit": SHA,
              "date": "2026-11-20"}, **claims)
    if outcome:
        a["outcome"] = outcome
    return a


class ImportCase(KBTestCase):
    def write(self, d, name="kb.json"):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        return path

    def imp(self, d, *extra):
        return self.pj("kb", "import", self.write(d), *extra)

    def counts(self):
        return {t: self.conn.execute("SELECT COUNT(*) FROM %s" % t)
                .fetchone()[0] for t in ("kb_entries", "kb_attempts",
                                         "kb_outcomes", "kb_links",
                                         "kb_history", "events")}


class TestImport(ImportCase):
    BASE = doc(problem(attempts=[
        attempt("retry", "Retry the merge 3 times",
                {"status": "failed", "observed": "0 of 20",
                 "checked_by": "qa", "date": "2026-11-21"}),
        attempt("unlock", "Remove a stale lock",
                {"status": "worked", "observed": "20 of 20"})]),
        {"slug": "conventions", "kind": "page", "title": "How we work",
         "body": "Stdlib only.", "tags": ["convention"]})

    def test_dry_run_writes_nothing_and_says_what_it_would_add(self):
        before = self.counts()
        d = self.imp(self.BASE, "--dry-run")
        self.assertEqual(self.counts(), before)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["counts"]["entries"], 2)
        self.assertEqual(d["counts"]["attempts"], 2)
        self.assertEqual(d["counts"]["outcomes"], 2)
        self.assertEqual(d["counts"]["links"], 1)
        self.assertEqual([e["action"] for e in d["entries"]], ["add", "add"])
        out = self.pm("kb", "import", self.write(self.BASE), "--dry-run")
        self.assertIn("would add problem merge-lock: Merge lock times out "
                      "(links: flaky)", out)
        self.assertIn("attempt +1 [retry] Retry the merge 3 times (worker, "
                      "task old-task, commit 48173d5, 2026-11-20)", out)
        self.assertIn("outcome failed (imported; the file says recorded by "
                      "qa, 2026-11-21)", out)
        self.assertIn("outcome worked (imported; the file says recorded by "
                      "agent)", out)
        self.assertIn("Imported outcomes are claims here", out)
        self.assertIn("tasks named as provenance but not in project demo "
                      "(kept as the file's claims): old-task", out)
        self.assertIn("Summary: would add 2 entries (1 problem, 1 page), 2 "
                      "attempts, 2 outcomes, 1 link", out)
        self.assertIn("(nothing written)", out)

    def test_import_is_idempotent(self):
        d = self.imp(self.BASE)
        self.assertFalse(d["dry_run"])
        self.assertEqual([a["seq"] for a in d["entries"][0]["attempts"]],
                         [1, 2])
        after = self.counts()
        again = self.imp(self.BASE)
        self.assertEqual(self.counts(), after)
        self.assertEqual([e["action"] for e in again["entries"]],
                         ["unchanged", "unchanged"])
        self.assertEqual(again["counts"]["existing"], 2)
        self.assertEqual(self.imp(self.BASE, "--dry-run")["counts"]
                         ["attempts"], 0)

    def test_changed_file_appends_only_what_is_new(self):
        self.imp(doc(problem(attempts=[
            attempt("retry", "Retry the merge 3 times"),
            attempt("unlock", "Remove a stale lock",
                    {"status": "worked", "observed": "20 of 20"})])))
        # An attempt added by hand in between is kept and numbered first.
        self.pj("kb", "attempt", "merge-lock", "--change", "By hand")
        changed = doc(problem(
            title="A new title", attempts=[
                # Same key, edited text: the stored attempt stays as it is.
                attempt("retry", "Retry the merge 5 times",
                        {"status": "failed", "observed": "0 of 20"}),
                attempt("unlock", "Remove a stale lock",
                        {"status": "failed", "observed": "now fails"}),
                attempt("new-one", "Take the lock with a timeout")]))
        d = self.imp(changed)
        e = d["entries"][0]
        self.assertEqual(e["action"], "update")
        self.assertEqual([(a["key"], a["seq"]) for a in e["attempts"]],
                         [("new-one", 4)])
        self.assertEqual([(o["key"], o["seq"], o["status"])
                          for o in e["outcomes"]], [("retry", 1, "failed")])
        self.assertTrue(any("title differs" in n for n in e["notes"]))
        self.assertTrue(any("outcome worked here, failed in the file" in n
                            for n in e["notes"]))
        got = kb.get_entry(self.conn, "demo", "merge-lock")
        self.assertEqual(got["title"], "Merge lock times out")
        self.assertEqual([a["change"] for a in got["attempts"]],
                         ["Retry the merge 3 times", "Remove a stale lock",
                          "By hand", "Take the lock with a timeout"])
        self.assertEqual(got["attempts"][1]["outcome"]["status"], "worked")
        self.assertEqual(len(got["attempts"][1]["outcomes"]), 1)
        self.assertEqual(got["attempts"][0]["outcome"]["status"], "failed")
        # And once more: nothing.
        self.assertEqual(self.imp(changed)["entries"][0]["action"],
                         "unchanged")

    def test_attempt_without_key_is_keyed_by_its_text(self):
        a = {"change": "Retry the merge", "predicted": "20/20"}
        d = self.imp(doc(problem(attempts=[a])))
        key = d["entries"][0]["attempts"][0]["key"]
        self.assertEqual(key, kb_import.default_key("Retry the merge"))
        self.assertEqual(self.imp(doc(problem(attempts=[a])))["counts"]
                         ["attempts"], 0)
        # An attempt typed in by hand with the same text counts as present.
        self.pj("kb", "add", "other", "Other")
        self.pj("kb", "attempt", "other", "--change", "Same text")
        d = self.imp(doc(problem("other", links=[], attempts=[
            {"change": "Same text"}])))
        self.assertEqual(d["entries"][0]["action"], "unchanged")

    def test_provenance_is_the_files_claim_marked_imported(self):
        self.imp(self.BASE)
        e = kb.get_entry(self.conn, "demo", "merge-lock",
                         with_history=True)
        a1, a2 = e["attempts"]
        self.assertEqual(a1["provenance"], {
            "writer": "agent", "author": "worker", "host": "import",
            "task": "old-task", "run": None, "model": None, "commit": SHA})
        self.assertEqual(a1["created"], "2026-11-20")
        o1, o2 = a1["outcome"], a2["outcome"]
        self.assertEqual((o1["provenance"]["author"],
                          o1["provenance"]["host"], o1["created"]),
                         ("qa", "import", "2026-11-21"))
        # No checked_by: an agent's, not a reviewer's.
        self.assertEqual(o2["provenance"]["author"], "agent")
        # checked_by qa: the file says QA saw it, which pm can't know: a
        # claim here, shown as the file's statement; no author: an
        # agent's own claim (qa-bug-kb-import-heading-says-observed).
        self.assertEqual((o1["basis"], o2["basis"]), ("claimed", "claimed"))
        self.assertEqual((o1["observer"], o1["file_says"], o2["file_says"]),
                         (None, "observed by qa", "claimed"))
        self.assertEqual(kb.check_label(o1),
                         "the file says it was observed by qa")
        self.assertEqual(kb.check_label(o2), "the file says it was claimed")
        md = kb.entry_markdown(e)
        self.assertIn("worker (imported, task old-task, commit 48173d58a3ad),"
                      " 2026-11-20", md)
        self.assertIn("worked (the file says it was claimed; no observer "
                      "named)", md)
        self.assertIn("failed (the file says it was observed by qa)", md)
        self.assertIn("### 1. failed (imported, the file says observed by "
                      "qa): ", md)
        self.assertIn("### 2. worked (imported claim, not yet observed): ",
                      md)
        self.assertEqual(e["history"][0]["provenance"]["host"], "import")
        # Who ran it, the file and the key are in the events.
        ev = [d for k, d in self.events() if k == "kb_attempt"]
        self.assertEqual([d["import"]["key"] for d in ev],
                         ["retry", "unlock"])
        self.assertEqual(ev[0]["import"]["file"], "kb.json")
        self.assertEqual(ev[0]["import"]["by"]["host"], "claude-code")
        # An agent running the import as pm doesn't make the rows the PM's.
        self.imp(doc(problem("p2", attempts=[
            attempt("a", "x", {"status": "worked"})])), "--author", "pm")
        p2 = kb.get_entry(self.conn, "demo", "p2")
        self.assertEqual(p2["attempts"][0]["outcome"]["provenance"]
                         ["author"], "agent")
        ev = [d for k, d in self.events() if k == "kb_add"][-1]
        self.assertEqual(ev["import"]["by"]["author"], "pm")

    def test_run_claim_kept_only_when_the_project_has_it(self):
        from pmtool import runs
        runs.start_run(self.conn, "demo", "flaky", model="opus")
        d = self.imp(doc(problem(attempts=[
            attempt("a", "x", task="flaky", run=1),
            attempt("b", "y", task="flaky", run=7),
            attempt("c", "z", run=2)])))
        self.assertTrue(any("task flaky has no run #7" in n
                            for n in d["notes"]))
        self.assertTrue(any("run 2 of old-task can't be checked" in n
                            for n in d["notes"]))
        got = [a["provenance"]["run"] for a in
               kb.get_entry(self.conn, "demo", "merge-lock")["attempts"]]
        self.assertEqual(got, [1, None, None])

    def test_free_text_is_masked_even_when_the_user_runs_it(self):
        secrets = [planted(i) for i in range(6)]
        d = doc(problem(title="Leak " + secrets[0][0],
                        summary="diag " + secrets[1][0], attempts=[
                            attempt("a", "change " + secrets[2][0],
                                    {"status": "worked",
                                     "observed": "saw " + secrets[3][0]},
                                    rationale="why " + secrets[4][0],
                                    predicted="pred " + secrets[5][0])]))
        with as_user():
            self.imp(d)
        rows = json.dumps([self.rows(t) for t in (
            "kb_entries", "kb_attempts", "kb_outcomes", "kb_history",
            "events")])
        for _, mark in secrets:
            self.assertNotIn(mark, rows)
        self.assertIn("[masked]", rows)
        self.assertEqual({r["writer"] for r in self.rows("kb_attempts")},
                         {"agent"})

    def test_identifiers_are_checked_and_nothing_is_written(self):
        bad = [
            (doc(problem(tags=["ghp_PLANT01Xabcdefghijklmnopqrstuvwxyz0123"])),
             "tag"),
            (doc(problem(attempts=[attempt("a", "x", commit="nothex")])),
             "commit must be a commit hash"),
            (doc(problem(attempts=[attempt("a", "x", author="you")])),
             "author must be one of"),
            (doc(problem(attempts=[attempt("a", "x", {
                "status": "worked", "checked_by": "worker"})])),
             "checked_by must be one of: pm, lead, qa"),
            (doc(problem(attempts=[attempt("a", "x", date="yesterday")])),
             "date must be"),
            (doc(problem(attempts=[attempt("Not A Key", "x")])),
             "must be a slug"),
            (doc(problem(attempts=[attempt("a", "x"), attempt("a", "y")])),
             "appears twice"),
            (doc(problem(), problem()), "appears twice in the file"),
            (doc(problem(spike=True)), "unknown key spike"),
            (doc(problem(attempts=[attempt("a", "x", {
                "status": "fixed"})])), "status"),
            (doc(problem(attempts=[attempt("a", "x")], kind="page")),
             "a page has no attempts"),
            (dict(doc(problem()), version=2), "reads version 1"),
            (dict(doc(problem()), format="other"), "format"),
            (doc(problem(attempts=[attempt(
                "a", "x", model="sk-ant-api03-PLANT02XAbCdEfGhIjKlMnOp")])),
             "model"),
        ]
        before = self.counts()
        for d, words in bad:
            with self.subTest(words=words):
                err = self.pm_err("kb", "import", self.write(d))
                self.assertIn(words, err)
                self.assertNotIn("PLANT0", err)
        self.assertEqual(self.counts(), before)

    def test_removed_entry_is_not_recreated(self):
        self.imp(self.BASE)
        with as_user():
            self.pm("kb", "remove", "merge-lock")
        d = self.imp(doc(problem(attempts=[attempt("n", "new")])))
        self.assertEqual(d["entries"][0]["action"], "skip")
        self.assertEqual(d["counts"]["skipped"], 1)
        self.assertEqual(len(kb.get_entry(self.conn, "demo",
                                          "merge-lock")["attempts"]), 2)
        # Purged: the next import starts it again, from the file.
        with as_user():
            self.pm("kb", "remove", "merge-lock", "--purge")
        d = self.imp(self.BASE)
        self.assertEqual(d["entries"][0]["action"], "add")
        self.assertEqual(d["counts"]["attempts"], 2)

    def test_project_mismatch_off_and_bad_json(self):
        err = self.pm_err("kb", "import", self.write(dict(self.BASE,
                                                          project="other")))
        self.assertIn("is for project other, not demo", err)
        path = os.path.join(self.tmp, "broken.json")
        with open(path, "w") as f:
            f.write("{not json")
        self.assertIn("is not valid JSON", self.pm_err("kb", "import", path))
        self.assertIn("cannot read", self.pm_err("kb", "import",
                                                  path + ".missing"))
        state_mod.disable(self.conn, "kb", "demo")
        self.assertIn("knowledge base is off",
                      self.pm_err("kb", "import", self.write(self.BASE)))

    def test_apply_never_creates_the_project(self):
        # kb-import-apply-uses-ensure-project: the caller creates it with
        # Context.ensure_project, which keeps the plain-folder rule; apply
        # called for a project with no row writes nothing.
        planned = kb_import.plan(self.conn, "nosuch",
                                 kb_import.parse(self.BASE))
        before = self.counts()
        with self.assertRaisesRegex(ValueError, "unknown project 'nosuch'"):
            kb_import.apply(self.conn, "nosuch", planned, "f",
                            {"writer": "agent", "author": "pm",
                             "host": "script"})
        self.assertIsNone(db.get_project(self.conn, "nosuch"))
        self.assertEqual(self.counts(), before)
        # Through the CLI, -p still creates it (ensure_project), as before.
        d = self.j("-p", "fresh", "kb", "import", self.write(self.BASE))
        self.assertEqual(d["entries"][0]["action"], "add")
        self.assertIsNotNone(db.get_project(self.conn, "fresh"))

    def test_append_only_and_registered(self):
        src = inspect.getsource(kb_import)
        self.assertNotRegex(src, r"\b(UPDATE \w+ SET|DELETE FROM|INSERT INTO)\b")
        self.assertIn("pmtool.kb_import.apply", text_mask.WRITERS)
        self.assertIn("import", kb.HOSTS)
        with self.assertRaises(ValueError):
            kb_import.apply(self.conn, "demo", {"entries": []}, "f", {},
                            writer=text_mask.USER)
        # Only an imported row takes a date from outside.
        self.pj("kb", "add", "x", "X")
        with self.assertRaises(ValueError):
            kb.add_attempt(self.conn, "demo", "x", "c", writer="agent",
                           created="2020-01-01")


class TestSeed(ImportCase):
    """The seed file the PM imports into servicepm."""

    def load(self):
        with open(SEED, encoding="utf-8") as f:
            return json.load(f)

    def test_validates_and_imports_twice_cleanly(self):
        d = self.load()
        db.upsert_project(self.conn, "servicepm")
        parsed = kb_import.parse(d)
        self.assertEqual(parsed["project"], "servicepm")
        dry = self.j("-p", "servicepm", "kb", "import", str(SEED),
                     "--dry-run")
        self.assertTrue(dry["file"].endswith("servicepm.json"))
        self.assertEqual(dry["counts"]["skipped"], 0)
        n = dry["counts"]["entries"]
        self.assertGreaterEqual(n, 10)
        self.assertLessEqual(n, 20)
        self.j("-p", "servicepm", "kb", "import", str(SEED))
        again = self.j("-p", "servicepm", "kb", "import", str(SEED),
                       "--dry-run")
        self.assertEqual((again["counts"]["entries"],
                          again["counts"]["attempts"],
                          again["counts"]["outcomes"]), (0, 0, 0))

    def test_entries_are_honest_and_readable(self):
        d = self.load()
        sha = re.compile(r"^[0-9a-f]{40}$")
        for e in d["entries"]:
            with self.subTest(entry=e["slug"]):
                self.assertLess(len(e.get("body", "")), kb.MAX_TEXT)
                if e.get("kind") == "page":
                    self.assertIn("convention", e["tags"])
                    self.assertFalse(e.get("attempts"))
                    continue
                # A recurring problem: more than one attempt, each with a
                # stable key, a commit and a date, and an outcome that says
                # what was observed (unknown when the history doesn't).
                self.assertGreaterEqual(len(e["attempts"]), 2)
                # The diagnosis says what the evidence is.
                self.assertIn("Evidence", e["summary"])
                for a in e["attempts"]:
                    self.assertTrue(a["key"])
                    self.assertRegex(a["commit"], sha)
                    self.assertTrue(a["date"])
                    o = a["outcome"]
                    self.assertTrue(o["observed"].strip())
                    if o.get("checked_by"):
                        # A checked outcome cites the report it comes from.
                        self.assertRegex(o["observed"], r"docs/qa/")
                        self.assertRegex(o["commit"], sha)
        # No spike pages (kb-spike-results owns those).
        self.assertFalse([e for e in d["entries"]
                          if "spike" in e.get("tags", [])])

    def test_briefs_stay_within_the_limit(self):
        db.upsert_project(self.conn, "servicepm")
        db.add_task(self.conn, "servicepm", "mask-more",
                    "Close the masking gaps QA found", labels=["security"])
        self.j("-p", "servicepm", "kb", "import", str(SEED))
        b = kb_brief.build(self.conn, "servicepm", task="mask-more",
                           log=False)
        self.assertEqual(b["mode"], "selected")
        self.assertLessEqual(b["chars"], b["max_chars"])
        slugs = [e["slug"] for e in b["entries"]]
        self.assertIn("secret-over-masking", slugs)
        # The next masking entry is in the brief, or named in its
        # "Left out" line when it no longer fits (its imported outcomes'
        # headings say what the file says: a few characters more each).
        left = [e["slug"] for e in b["left_out"]]
        self.assertIn("secret-masking-forms-keep-slipping", slugs + left)
        self.assertIn("secret-masking-forms-keep-slipping", b["text"])
        for e in kb.list_entries(self.conn, "servicepm"):
            md = kb.entry_markdown(kb.get_entry(self.conn, "servicepm",
                                                e["slug"]))
            self.assertLess(len(md), 8000, e["slug"])


# ---------------------------------------------------------------- end to end

AGENT = r'''#!%(python)s
"""A fake worker agent: reads its brief, cites the entry it names, records
an attempt with a prediction (before checking), commits, and exits."""
import os, re, subprocess, sys
brief = open(sys.argv[1], encoding="utf-8").read()
slug = re.search(r"- `([a-z0-9-]+)` \(linked to this task\)", brief).group(1)
pm = [sys.executable, "-m", "pmtool", "-p", "demo"]
subprocess.run(pm + ["kb", "attempt", slug, "--change",
                     "Take the lock with a 5 s timeout",
                     "--rationale", "Attempt 1 failed: retrying alone never "
                     "releases the lock",
                     "--predicted", "test_merge_lock passes 20 of 20"],
               check=True)
with open("work.txt", "w") as f:
    f.write("done\n")
subprocess.run(["git", "add", "work.txt"], check=True)
subprocess.run(["git", "commit", "-q", "-m", "worker commit"], check=True)
print("cited " + slug, flush=True)
'''


class TestEndToEnd(WorkerCase):
    def setUp(self):
        super().setUp()
        from unittest import mock
        from pmtool.plugins import kernel as kernel_mod
        from tests.test_plugin_support import REAL_BUILTIN_DIR
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {"PYTHONPATH": str(ROOT)})
        env.start()
        self.addCleanup(env.stop)
        # Run as the user even when the suite runs inside an agent's or a
        # squad lead's session: an inherited PM_AGENT/PM_SQUAD makes
        # --author pm a lead's claim, which pm refuses.
        from tests.test_roadmap import MARKERS
        for var in MARKERS:
            os.environ.pop(var, None)
        agent = os.path.join(self.tmp, "bin", "fake-agent")
        with open(agent, "w") as f:
            f.write(AGENT % {"python": sys.executable})
        os.chmod(agent, 0o755)
        self.pm("model", "add", "agent", "--provider", "command",
                "--model-id", "fake-agent", "--runner", "command",
                "--option", "command=" + json.dumps([agent, "{brief_file}"]))
        path = os.path.join(self.tmp, "seed.json")
        with open(path, "w") as f:
            json.dump(doc(problem("merge-lock", links=["t1"], tags=["git"],
                                  attempts=[attempt(
                                      "retry", "Retry the merge 3 times",
                                      {"status": "failed",
                                       "observed": "0 of 20",
                                       "checked_by": "pm"})])), f)
        self.pm("kb", "import", path)

    def test_cite_predict_finish_record_and_brief_again(self):
        d = self.launch("--model", "agent")
        text = open(d["brief_file"], encoding="utf-8").read()
        self.assertIn("- `merge-lock` (linked to this task)", text)
        self.assertIn("### 1. failed (imported claim): Retry the merge 3 "
                      "times", text)
        self.wait_ended()
        conn = db.connect()
        self.addCleanup(conn.close)
        e = kb.get_entry(conn, "demo", "merge-lock")
        self.assertEqual(len(e["attempts"]), 2, self.pm("worker", "logs",
                                                        "t1"))
        a = e["attempts"][1]
        self.assertEqual(a["predicted"], "test_merge_lock passes 20 of 20")
        self.assertEqual((a["provenance"]["author"], a["provenance"]["task"],
                          a["provenance"]["run"],
                          a["provenance"]["model"]),
                         ("worker", "t1", 1, "fake-agent"))
        self.assertIsNone(a["outcome"])
        # The wrapper closed the run. Its attempt still needs an outcome.
        run, = self.pj("run", "list", "t1")["runs"]
        self.assertEqual(run["outcome"], "ok")
        reminder = kb_brief.reminder(conn, "demo", "t1", run=run["run"])
        self.assertEqual([(p["entry"], p["attempt"])
                          for p in reminder["pending"]],
                         [("merge-lock", 2)])
        # The PM reviews and records the outcome with the run's provenance.
        self.pj("kb", "outcome", "merge-lock", "2", "worked", "--author",
                "pm", "--task", "t1", "--run", "1", "--observed",
                "pm review: test_merge_lock 20 of 20")
        # The next task's brief carries the whole entry, outcome included.
        self.pm("task", "add", "t2", "Merge lock again",
                "--detail", "Merge lock times out after a crash")
        self.pm("kb", "link", "merge-lock", "t2")
        b = self.pj("kb", "brief", "--task", "t2")
        self.assertEqual(b["entries"][0]["slug"], "merge-lock")
        # The PM's review in the change's own task is a claim: the next
        # worker reads it as not yet the fix.
        self.assertIn("### 2. worked (claimed, not yet observed): Take the "
                      "lock with a 5 s timeout", b["text"])
        self.assertIn("- **Predicted:** test_merge_lock passes 20 of 20",
                      b["text"])
        self.assertIn("- **Outcome:** worked (claimed; no observer named). pm review: "
                      "test_merge_lock 20 of 20", b["text"])
        self.assertRegex(b["text"], r"pm \([a-z-]+, task t1 run 1\), "
                         r"\S+\)")
        self.assertIn("failed (the file says it was claimed)", b["text"])
        self.assertIn("### 1. failed (imported claim): Retry the merge 3 "
                      "times", b["text"])


# ---------------------------------------------------------------- board

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
import unittest  # noqa: E402


def _import_seed(conn):
    with open(SEED, encoding="utf-8") as f:
        parsed = kb_import.parse(json.load(f))
    planned = kb_import.plan(conn, "demo", parsed)
    kb_import.apply(conn, "demo", planned, "servicepm.json",
                    {"writer": "agent", "author": "pm", "host": "script"})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestImportedOnTheBoard(unittest.TestCase):
    """The board's entry view says an imported outcome is imported, and
    whether its file says who checked it."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=5, prepare=_import_seed)

    def test_imported_outcomes_are_labelled(self):
        from tests.test_kb_board import open_kb, scheme
        b = self.b
        for w, h in ((390, 844), (1440, 900)):
            for sch in ("light", "dark"):
                b.size(w, h)
                scheme(b, sch)
                open_kb(b, "entry=headless-lead-ends-turn")
                b.wait("document.querySelectorAll('.kb-attempt').length === 3")
                self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                origins = b.js("[...document.querySelectorAll('.kb-origin')].map(n => n.dataset.origin + ':' + n.textContent)")
                self.assertEqual(origins, ["claimed:The file says it was claimed",
                                           "claimed:The file says it was claimed",
                                           "claimed:The file says it was observed by qa"])
                # A claim (the file's words beside it), with Confirm and Refute.
                tag = b.js("document.querySelector('#kb-attempt-3 .kb-basis').textContent")
                self.assertEqual(tag, "Imported, the file says observed by qa")
                btns = b.js("[...document.querySelectorAll('#kb-attempt-3 .kb-attempt-actions button')].map(n => n.textContent)")
                self.assertEqual(btns, ["Confirm", "Refute"])
                prov = b.js("document.querySelector('#kb-attempt-3 .kb-attempt-prov').textContent.replace(/\\s+/g, ' ')")
                self.assertIn("a worker (imported from a file)", prov)
                self.assertIn("lead-foreground-workers", prov)
                b.js("document.getElementById('kb-attempt-3').scrollIntoView()")
                b.shot("kb-imported-%d-%s" % (w, sch))
