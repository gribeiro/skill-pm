"""The knowledge base starts from empty (kb-starts-from-empty, request 28:
a PM on another machine left a project's knowledge base empty for its whole
life). Three sub-tasks:

- kb-empty-brief-tells-how-to-record: ``pm kb brief`` with no entries (or
  none matching the task) still tells every reader how to record, and
  ``pm run finish`` / ``pm merge`` ask when a run recorded nothing
  (pmtool/kb_brief.py);
- kb-spike-page-while-in-review: ``pm kb spike`` saves a spike's page while
  it is in review, marked "In review, not merged yet", read from its
  branch; the merge replaces it and drops the mark; a dependent task's
  brief carries it (pmtool/kb_spike.py);
- kb-skill-review-step-records-knowledge: the PM skill's review step has a
  titled knowledge list with the "cause that will come back" question and
  the investigation case (skills/pm/SKILL.md).

And the parent's done definition, end to end in one test."""

import os
import re
from unittest import mock

from pmtool import db, kb, kb_brief, kb_spike, runs
from pmtool.plugins import state as state_mod
from tests.test_cli import git
from tests.kb_setup_helpers import drop_setup_page
from tests.test_kb import KBTestCase, as_user, clean_env
from tests.test_kb_spike import DETAIL, DOC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Base(KBTestCase):
    def setUp(self):
        super().setUp()
        db.add_task(self.conn, "demo", "widget", "Add a widget exporter",
                    detail="Export widgets as CSV. Done when test_export "
                    "passes.")

    def brief(self, role="worker", task="widget"):
        return self.pj("kb", "brief", "--task", task, "--for", role)


# ---------------------------------------------------------------- the brief

class TestEmptyBrief(Base):
    """The dead start: on main, an empty knowledge base gave ``text: ""``
    for every reader, the skill said to leave an empty brief out, so no
    worker was ever told to record anything."""

    def test_every_reader_is_told_how_to_record(self):
        runs.start_run(self.conn, "demo", "widget", model="opus")
        for role in ("worker", "lead", "pm", "qa"):
            b = self.brief(role)
            text = b["text"]
            self.assertEqual((b["mode"], b["entries"]), ("empty", []), role)
            self.assertTrue(text.startswith(kb_brief.HEADING + "\n"), role)
            self.assertIn(kb_brief.EMPTY_LINE, text)
            self.assertIn("pm kb add SLUG", text, role)
            self.assertIn("a cause that will come back", text, role)
            # No entries: no empty fence, no "0 of 0" index, no lines
            # about weighing entries that aren't there.
            self.assertNotIn("```", text, role)
            self.assertNotIn("0 of 0", text, role)
            self.assertNotIn("Weigh each attempt", text, role)
            self.assertEqual(b["chars"], len(text))
            # A few lines, not noise.
            self.assertLessEqual(len(text.splitlines()), 10, role)
            self.assertLessEqual(len(text), 2000, role)
        worker = self.brief("worker")["text"]
        for s in ("pm kb attempt ENTRY --change", "--predicted",
                  "written before you check it",
                  "pm kb outcome ENTRY N worked|failed|mixed|unknown",
                  "It is a claim until someone else observes it",
                  "--link widget --task widget --run 1 --author worker",
                  "not a one-off"):
            self.assertIn(s, worker)
        pm = self.brief("pm")["text"]
        for s in ("also one that recorded nothing",
                  "--kind page --summary", "ends in findings and no branch",
                  "--author pm"):
            self.assertIn(s, pm)
        # The request assistant records nothing: its brief stays empty.
        self.assertEqual(self.brief("assistant")["text"], "")
        # Not logged: it gives no entry.
        self.assertEqual(self.events("kb_brief"), [])

    def test_the_prompt_pm_builds_carries_it(self):
        text = kb_brief.for_prompt(self.conn, "demo", "worker", task="widget")
        self.assertIn(kb_brief.EMPTY_LINE, text)
        self.assertEqual(kb_brief.inject("Do it.", text).count(
            kb_brief.HEADING), 1)
        self.assertIn("nothing to brief", self.pm("kb", "brief"))

    def test_off_gives_nothing(self):
        with as_user():  # turning a plugin off is the user's
            self.ok("-p", "demo", "plugin", "disable", "kb", "--this-project")
        self.assertEqual(kb_brief.for_prompt(self.conn, "demo", "worker",
                                             task="widget"), "")
        self.assertIn("the knowledge base is off",
                      self.pm_err("kb", "brief", "--task", "widget"))
        runs.start_run(self.conn, "demo", "widget", model="opus")
        out = self.pj("run", "finish", "widget", "--outcome", "ok")
        self.assertIsNone(out["kb_reminder"])

    def test_entries_but_none_match(self):
        """What the PM didn't know: on main, a small base gave every entry
        (and the how-to); a big one gave "0 of N entries", an empty fence
        and the how-to. Now the second says none matches, with no fence."""
        self.pj("kb", "add", "board-flicker", "Board flickers on poll",
                "--summary", "the poll re-renders every card")
        b = self.brief()
        self.assertEqual(b["mode"], "all")
        self.assertIn("pm kb attempt ENTRY", b["text"])
        self.assertIn("Weigh each attempt", b["text"])
        with mock.patch.object(kb_brief, "SMALL_BASE_CHARS", 10):
            b = self.brief()
        self.assertEqual((b["mode"], b["entries"], b["unmatched"]),
                         ("selected", [], 1))
        self.assertIn("None of the 1 entry matches task widget.", b["text"])
        self.assertNotIn("```", b["text"])
        self.assertNotIn("0 of 1", b["text"])
        self.assertIn("Left out: 1 that doesn't match this task.", b["text"])
        self.assertIn("pm kb attempt ENTRY", b["text"])
        self.assertIn("pm kb add SLUG", b["text"])
        # Matching entries that are all over the size limit are not "none
        # matches": the left-out line names them.
        self.pj("kb", "add", "csv-big", "CSV export", "--summary",
                "y" * 3000, "--link", "widget")
        with mock.patch.object(kb_brief, "SMALL_BASE_CHARS", 10):
            b = self.pj("kb", "brief", "--task", "widget", "--max-chars",
                        "3000")
        self.assertEqual([x["slug"] for x in b["left_out"]], ["csv-big"])
        self.assertNotIn("None of", b["text"])
        self.assertIn("0 of 2 entries, chosen for task widget:", b["text"])


# ---------------------------------------------------------------- the question

class TestNothingRecorded(Base):
    def finish(self, slug="widget"):
        rc, out, err = self.run_pm("-p", "demo", "run", "finish", slug,
                                   "--outcome", "ok")
        self.assertEqual(rc, 0, err)
        return out

    def test_run_finish_asks_once_and_never_blocks(self):
        runs.start_run(self.conn, "demo", "widget", model="opus")
        out = self.finish()
        line = [x for x in out.splitlines() if "recorded nothing" in x]
        self.assertEqual(line, [
            "knowledge base: run #1 of widget recorded nothing. Did it find "
            "a cause that will come back? If so: pm kb add SLUG \"<title>\" "
            "--summary \"<the diagnosis>\" --link widget --task widget --run "
            "1 --author pm (findings with no fix are an entry too; a "
            "write-up: --kind page --body @FILE)"])
        self.assertEqual(runs.list_runs(self.conn, "demo",
                                        "widget")[0]["outcome"], "ok")
        runs.start_run(self.conn, "demo", "widget", model="opus")
        d = self.pj("run", "finish", "widget", "--outcome", "failed")
        self.assertEqual(d["kb_reminder"]["nothing_recorded"], True)
        self.assertEqual(d["kb_reminder"]["pending"], [])
        self.assertIn("Did it find a cause that will come back?",
                      d["kb_reminder"]["question"])

    def test_not_asked_when_the_run_recorded_something(self):
        # An entry added for the task and run.
        runs.start_run(self.conn, "demo", "widget", model="opus")
        self.pj("kb", "add", "csv-quoting", "CSV quoting breaks on commas",
                "--summary", "the writer doesn't quote", "--task", "widget",
                "--run", "1")
        self.assertNotIn("recorded nothing", self.finish())
        # An attempt with its outcome, recorded without --run (a worker
        # that left it out): it counts for the run it was made in.
        runs.start_run(self.conn, "demo", "widget", model="opus")
        self.pj("kb", "attempt", "csv-quoting", "--change", "quote all",
                "--task", "widget", "--outcome", "worked")
        self.assertIsNone(self.pj("run", "finish", "widget", "--outcome",
                                  "ok")["kb_reminder"])
        # The next run recorded nothing: asked again. (Timestamps are to
        # the second: move the run-less attempt out of run 3's second.)
        with self.conn:
            for table in ("kb_attempts", "kb_outcomes", "kb_history"):
                self.conn.execute("UPDATE %s SET created = '2000-01-01T00:00"
                                  ":00Z' WHERE run IS NULL" % table)
        runs.start_run(self.conn, "demo", "widget", model="opus")
        self.assertIn("run #3 of widget recorded nothing", self.finish())
        # The attempt with no outcome: the old reminder, unchanged.
        runs.start_run(self.conn, "demo", "widget", model="opus")
        self.pj("kb", "attempt", "csv-quoting", "--change", "escape",
                "--task", "widget", "--run", "4")
        out = self.finish()
        self.assertIn("warning: knowledge base: 1 attempt recorded for "
                      "widget has no outcome yet", out)
        self.assertNotIn("recorded nothing", out)

    def test_not_asked_for_a_spike(self):
        db.add_task(self.conn, "demo", "sp", "A spike", labels=["spike"])
        runs.start_run(self.conn, "demo", "sp", model="opus")
        self.assertNotIn("recorded nothing", self.finish("sp"))

    def test_merge_asks_unless_run_finish_did(self):
        repo = self.make_repo("demo")
        P = ("-p", "demo", "--repo", repo)
        self.ok(*P, "project", "set", "--base", "main")
        for slug in ("widget", "flaky"):
            git(repo, "checkout", "-q", "-b", "pm/" + slug)
            with open(os.path.join(repo, slug + ".txt"), "w") as f:
                f.write("x\n")
            git(repo, "add", slug + ".txt")
            git(repo, "commit", "-q", "-m", slug)
            git(repo, "checkout", "-q", "main")
            self.ok(*P, "task", "move", slug, "review", "--branch",
                    "pm/" + slug)
            runs.start_run(self.conn, "demo", slug, model="opus")
        # The merge closes the open run: it asks.
        rc, out, err = self.run_pm(*P, "merge", "widget", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn("knowledge base: task widget recorded nothing. Did it "
                      "find a cause that will come back?", out)
        self.assertEqual(db.get_task(self.conn, "demo", "widget")["status"],
                         "done")
        # pm run finish asked already: the merge doesn't ask again.
        self.finish("flaky")
        d = self.j(*P, "merge", "flaky", "--no-tests")
        self.assertIsNone(d["kb_reminder"])
        self.assertEqual(db.get_task(self.conn, "demo", "flaky")["status"],
                         "done")


# ---------------------------------------------------------------- spikes

class SpikeBase(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--base", "main")
        # An empty knowledge base: without pm's setup page.
        drop_setup_page(self.conn)

    def spike(self, slug="att", doc=DOC, move=True):
        self.ok(*self.P, "task", "add", slug, "Attachments", "--template",
                "spike", "--detail", DETAIL)
        git(self.repo, "checkout", "-q", "-b", "pm/" + slug)
        if doc is not None:
            os.makedirs(os.path.join(self.repo, "docs", "spikes"),
                        exist_ok=True)
            with open(os.path.join(self.repo, "docs/spikes/att.md"),
                      "w") as f:
                f.write(doc)
            git(self.repo, "add", "docs/spikes/att.md")
        else:
            with open(os.path.join(self.repo, "x.txt"), "w") as f:
                f.write("x\n")
            git(self.repo, "add", "x.txt")
        git(self.repo, "commit", "-q", "-m", "spike " + slug)
        git(self.repo, "checkout", "-q", "main")
        if move:
            return self.j(*self.P, "task", "move", slug, "review",
                          "--branch", "pm/" + slug)

    def pages(self):
        return [r["slug"] for r in self.conn.execute(
            "SELECT slug FROM kb_entries WHERE project = 'demo' AND kind = "
            "'page' ORDER BY id")]


class TestSpikeInReview(SpikeBase):
    def test_by_hand_from_the_branch_marked_then_merged(self):
        # auto_merge on (the default): the move doesn't save; by hand does.
        self.assertNotIn("kb_spike", self.spike())
        # The main checkout has another file at that path: never read.
        os.makedirs(os.path.join(self.repo, "docs", "spikes"))
        with open(os.path.join(self.repo, "docs/spikes/att.md"), "w") as f:
            f.write("Decision: the checkout's copy, never saved.\n")
        rc, out, err = self.run_pm(*self.P, "kb", "spike", "att")
        self.assertEqual(rc, 0, err)
        self.assertIn("as page att (marked \"In review, not merged yet\"",
                      out)
        e = kb.get_entry(self.conn, "demo", "att")
        self.assertEqual(kb_spike.mark_of(e), kb_spike.REVIEW_MARK)
        self.assertTrue(e["summary"].startswith(
            "In review, not merged yet (saved "))
        self.assertIn("by pm from branch `pm/att` at ", e["summary"])
        self.assertIn("Decision: store attachments as files", e["summary"])
        self.assertNotIn("checkout's copy", e["body"])
        shown = self.pm("kb", "show", "att")
        self.assertIn("In review, not merged yet", shown)
        # Saved again with nothing new: unchanged, mark and date kept.
        self.assertIn("is up to date", self.pm(*self.P[2:], "kb", "spike",
                                               "att"))
        # The merge replaces it: one page, the same one, no mark.
        os.remove(os.path.join(self.repo, "docs/spikes/att.md"))
        d = self.j(*self.P, "merge", "att", "--no-tests")
        self.assertEqual(d["kb_spike"]["action"], "update")
        self.assertIn("no longer marked", d["kb_spike"]["text"])
        e = kb.get_entry(self.conn, "demo", "att")
        self.assertIsNone(kb_spike.mark_of(e))
        self.assertTrue(e["summary"].startswith("Decision: store"))
        self.assertEqual(self.pages(), ["att"])
        self.assertEqual(kb_spike.owner(self.conn, "demo", "att"), "att")

    def test_from_a_file_in_review(self):
        self.spike()
        path = os.path.join(self.tmp, "write-up.md")
        with open(path, "w") as f:
            f.write("# Spike\n\nDecision: keep files.\n")
        d = self.j(*self.P, "kb", "spike", "att", "--from", path)
        r = d["results"][0]
        self.assertEqual((r["action"], r["in_review"]), ("add", True))
        e = kb.get_entry(self.conn, "demo", "att")
        self.assertIn("given by hand", e["summary"])
        self.assertTrue(e["body"].startswith(
            "> **In review, not merged yet.** Saved "))

    def test_auto_merge_off_the_move_saves_it(self):
        self.ok(*self.P, "project", "set", "--no-auto-merge")
        t = self.spike()
        self.assertEqual((t["kb_spike"]["action"], t["kb_spike"]["in_review"]),
                         ("add", True))
        self.assertEqual(kb_spike.mark_of(kb.get_entry(
            self.conn, "demo", "att")), kb_spike.REVIEW_MARK)

    def test_board_move_to_review_saves_it_with_auto_merge_off(self):
        self.spike(move=False)
        t = db.update_task(self.conn, "demo", "att", status="review",
                           branch="pm/att")
        # auto_merge on: the merge will save it.
        self.assertIsNone(kb_spike.after_board_move(self.conn, "demo", t,
                                                    "backlog", self.repo))
        self.ok(*self.P, "project", "set", "--no-auto-merge")
        res = kb_spike.after_board_move(self.conn, "demo", t, "backlog",
                                        self.repo)
        self.assertEqual((res["action"], res["in_review"]), ("add", True))
        # From done back to review: nothing (it was merged).
        self.assertIsNone(kb_spike.after_board_move(self.conn, "demo", t,
                                                    "done", self.repo))

    def test_refusals_say_what_to_do(self):
        # Not a spike.
        err = self.pm_err("kb", "spike", "widget")
        self.assertIn("is not a spike task", err)
        self.assertIn("pm kb add SLUG TITLE --kind page", err)
        # A spike in backlog or in progress.
        self.spike(move=False)
        for status in ("backlog", "in_progress"):
            self.ok(*self.P, "task", "move", "att", status)
            err = self.pm_err("kb", "spike", "att")
            self.assertIn("isn't finished (status %s)" % status, err)
            self.assertIn("pm task move att review", err)
        # In review, its write-up not on its branch.
        self.ok(*self.P, "task", "add", "nodoc", "No doc", "--template",
                "spike", "--detail", DETAIL)
        git(self.repo, "branch", "pm/nodoc", "main")
        self.ok(*self.P, "task", "move", "nodoc", "review", "--branch",
                "pm/nodoc")
        _, err = self.pm_fail(*self.P, "kb", "spike", "nodoc")
        self.assertIn("is in review, but its deliverable docs/spikes/att.md "
                      "isn't on pm/nodoc: commit it on pm/nodoc", err)
        self.assertIn("--from docs/spikes/att.md", err)
        # --all still takes done spikes only.
        self.assertIn("no finished spike tasks",
                      self.pm(*self.P[2:], "kb", "spike", "--all"))

    def test_a_worker_cannot_publish_it_as_checked(self):
        self.spike()
        env = clean_env(PM_AGENT="worker", PM_WORKER_TASK="att")
        with env:
            _, err = self.pm_fail(*self.P, "kb", "spike", "att", "--author",
                                  "pm")
        self.assertIn("a worker never reviews work", err)
        self.assertEqual(self.pages(), [])

    def test_dropped_spike_keeps_its_page_marked(self):
        self.spike()
        self.ok(*self.P, "kb", "spike", "att")
        out = self.pm("task", "drop", "att", "--yes")
        self.assertIn("kept page att of the dropped spike att", out)
        e = kb.get_entry(self.conn, "demo", "att")
        self.assertIsNone(e["removed"])
        self.assertEqual(kb_spike.mark_of(e), kb_spike.DROPPED_MARK)
        self.assertTrue(e["summary"].startswith(
            "From a spike that was not merged (task att was dropped on "))
        self.assertIn("Decision: store attachments", e["summary"])

    def test_dependent_brief_carries_the_page(self):
        self.spike()
        self.ok(*self.P, "kb", "spike", "att")
        db.add_task(self.conn, "demo", "build-att", "Build the uploads",
                    detail="Upload widgets.", depends_on=["att"])
        # Past the small-base rule: chosen because it depends on the spike.
        self.pj("kb", "add", "other", "Other", "--summary", "unrelated")
        with mock.patch.object(kb_brief, "SMALL_BASE_CHARS", 10):
            b = self.brief(task="build-att")
        self.assertEqual([(e["slug"], e["reason"]) for e in b["entries"]],
                         [("att", "dep")])
        self.assertIn("- `att` (a spike this task depends on)", b["text"])
        self.assertIn("In review, not merged yet", b["text"])


# ---------------------------------------------------------------- the skill

class TestSkillReviewStep(KBTestCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
                  encoding="utf-8") as f:
            self.skill = f.read()
        i = self.skill.index("## 4. Review")
        self.review = self.skill[i:self.skill.index("## 5. ", i)]

    def test_review_has_a_titled_knowledge_list(self):
        self.assertIn("- Did this run find a cause that will come back? If "
                      "so, `pm kb add`", self.review)
        m = re.search(r"\*\*Knowledge base\*\*[^\n]*\n\n((?:\d+\. [^\n]+\n)+)",
                      self.review)
        self.assertTrue(m, "no numbered Knowledge base list")
        steps = m.group(1)
        for s in ("pm kb outcome", "--observer", "pm kb list --claimed",
                  "pm kb confirm", "did this run find a cause that will "
                  "come back?", "even when the run recorded no attempts",
                  "pm kb add", "--kind page", "no branch",
                  "not only in the task's notes or your report"):
            self.assertIn(s, steps)

    def test_empty_brief_is_pasted_and_older_copies_named(self):
        i = self.skill.index("the knowledge base's brief:")
        line = self.skill[i:self.skill.index("\n", i)]
        self.assertNotIn("leave it out", line.split("off")[0])
        self.assertIn("how to record", line)
        self.assertIn("starts with an empty knowledge base", self.skill)
        # An older copy is told by the skill's version line now
        # (kb-starter-entry-on-setup; tests/test_kb_setup.py).
        self.assertIn("This text is written for pm ", self.skill)

    def test_spike_in_review_is_described(self):
        self.assertIn("pm kb spike <slug>", self.review)
        self.assertIn("In review, not merged yet", self.review)


# ---------------------------------------------------------------- end to end

class TestEndToEnd(SpikeBase):
    """The parent's done definition: an empty knowledge base, auto_merge
    off; a spike reaches review and its page is saved and marked; a
    dependent task's worker brief carries the page and how to record; that
    worker's run records nothing and is asked; an investigation with no
    branch records a page; the spike merges and its page loses the
    mark."""

    def test_from_empty_to_a_merged_spike(self):
        self.ok(*self.P, "project", "set", "--no-auto-merge")
        self.assertEqual(self.pj("status")["knowledge"]["entries"], 0)
        # The spike reaches review: its page is saved, marked.
        t = self.spike()
        self.assertIn("marked \"In review, not merged yet\"",
                      t["kb_spike"]["text"])
        # A task stacked on it: its worker's brief has the page and the
        # how-to-record section.
        self.ok(*self.P, "task", "add", "build-att", "Build the uploads",
                "--detail", "Upload files. Done when test_upload passes.",
                "--dep", "att")
        runs.start_run(self.conn, "demo", "build-att", model="opus")
        b = self.brief(task="build-att")
        self.assertEqual(b["entries"][0]["slug"], "att")
        self.assertIn("In review, not merged yet", b["text"])
        self.assertIn("Decision: store attachments", b["text"])
        self.assertIn("pm kb attempt ENTRY", b["text"])
        self.assertIn("--task build-att --run 1 --author worker", b["text"])
        # Its run records nothing: asked, not blocked.
        rc, out, err = self.run_pm(*self.P, "run", "finish", "build-att",
                                   "--outcome", "ok")
        self.assertEqual(rc, 0, err)
        self.assertIn("run #1 of build-att recorded nothing. Did it find a "
                      "cause that will come back?", out)
        # An investigation: no branch, no merge; its findings become a page.
        self.ok(*self.P, "task", "add", "audit-uploads", "Audit the uploads",
                "--detail", "Read-only. Done when findings are written.")
        runs.start_run(self.conn, "demo", "audit-uploads", model="opus")
        findings = os.path.join(self.tmp, "findings.md")
        with open(findings, "w") as f:
            f.write("# Uploads audit\n\nNo size limit on uploads.\n")
        self.ok(*self.P, "kb", "add", "uploads-audit", "Uploads audit",
                "--kind", "page", "--summary", "No size limit on uploads",
                "--body", "@" + findings, "--link", "audit-uploads",
                "--task", "audit-uploads", "--author", "pm")
        d = self.j(*self.P, "run", "finish", "audit-uploads", "--outcome",
                   "ok")
        self.assertIsNone(d["kb_reminder"])
        self.assertFalse(db.get_task(self.conn, "demo",
                                     "audit-uploads")["branch"])
        # The user merges the spike: one page, no longer marked.
        with as_user():
            d = self.j(*self.P, "merge", "att", "--no-tests")
        self.assertEqual(d["kb_spike"]["action"], "update")
        e = kb.get_entry(self.conn, "demo", "att")
        self.assertIsNone(kb_spike.mark_of(e))
        self.assertNotIn("In review", e["summary"])
        self.assertEqual(self.pages(), ["att", "uploads-audit"])
        self.assertEqual(self.pj("status")["knowledge"]["entries"], 2)
