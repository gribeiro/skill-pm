"""Spike results in the knowledge base (kb-spike-results): a finished
spike task's write-up becomes its knowledge base page (pmtool/kb_spike.py,
pm merge, pm task move ... done, pm kb spike), long pages and their brief
form (pmtool/kb.py, pmtool/kb_brief.py), the spike template and pm task
lint. Design: docs/kb/design.md section 12."""

import json
import os
import time

from pmtool import db, kb, kb_brief, kb_spike, runs, text_mask
from tests.test_cli import git
from tests.kb_setup_helpers import drop_setup_page
from tests.test_kb import KBTestCase, as_user
from tests.test_text_mask import planted

DOC = """# Spike: attachments

**Decision: store attachments as files next to the DB.** Look again if
users share one board between machines.

## Why

Files are simple.

## Options compared

| Option | Effort |
|---|---|
| files | small |
"""

DETAIL = """## Question

Can we store attachments without a migration?

## Deliverable

Deliverable: docs/spikes/att.md

## Done when

- The doc exists."""


class SpikeCase(KBTestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--base", "main")
        # Only the spike pages these tests make (pm's setup page aside).
        drop_setup_page(self.conn)

    def spike(self, slug="att", detail=DETAIL, doc=DOC, path="docs/spikes/att.md",
              review=True):
        """A spike task from the template with its doc on pm/<slug>."""
        self.ok(*self.P, "task", "add", slug, "Attachments", "--template",
                "spike", "--detail", detail)
        git(self.repo, "checkout", "-q", "-b", "pm/" + slug)
        if doc is not None:
            full = os.path.join(self.repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(doc)
            git(self.repo, "add", path)
        else:
            with open(os.path.join(self.repo, slug + ".txt"), "w") as f:
                f.write("x\n")
            git(self.repo, "add", slug + ".txt")
        git(self.repo, "commit", "-q", "-m", "spike " + slug)
        git(self.repo, "checkout", "-q", "main")
        if review:
            self.ok(*self.P, "task", "move", slug, "review", "--branch",
                    "pm/" + slug)

    def merge(self, slug="att"):
        return self.j(*self.P, "merge", slug, "--no-tests")

    def entry(self, slug="att"):
        return kb.get_entry(self.conn, "demo", slug, with_history=True)


class TestParsing(SpikeCase):
    def test_deliverable_and_decision(self):
        d = kb_spike.deliverable
        self.assertEqual(d(DETAIL), "docs/spikes/att.md")
        self.assertEqual(d("- **Deliverable:** `docs/x.md`, short"),
                         "docs/x.md")
        # The section fallback takes a path that starts a line, never one
        # mentioned in the middle of a sentence.
        self.assertIsNone(d("## Deliverable\n\nA short doc at docs/y.md with"
                            " options.\n\n## Done when\n\n- x"))
        for line, want in (("- docs/y.md: the write-up", "docs/y.md"),
                           ("1. `docs/spikes/z.md`", "docs/spikes/z.md"),
                           ("> **docs/q.md**", "docs/q.md"),
                           ("docs/r.md, with the options", "docs/r.md")):
            self.assertEqual(d("## Deliverables\n\nWrite it up.\n" + line +
                               "\n\n## Done when\n\n- docs/no.md"), want)
        self.assertIsNone(d("## Deliverable\n\nWrite it up.\n\n## Done "
                            "when\n\n- docs/no.md"))
        self.assertIsNone(d("Deliverable: [[docs/spikes/NAME.md]]"))
        self.assertIsNone(d("Deliverable: ../../etc/x.md"))
        self.assertIsNone(d("Deliverable: /abs/x.md"))
        self.assertIsNone(d(""))
        self.assertEqual(kb_spike.decision(DOC), (
            "Decision: store attachments as files next to the DB. Look "
            "again if users share one board between machines."))
        self.assertEqual(kb_spike.decision("# T\n\n## Decision\n\nKeep it."
                                           "\n"), "Keep it.")
        self.assertEqual(kb_spike.decision("Recommendation: do B."),
                         "Recommendation: do B.")
        self.assertIsNone(kb_spike.decision("# T\n\nNo answer here.\n"))
        self.assertIsNone(kb_spike.decision("```\nDecision: in code\n```"))

    def test_template_and_lint(self):
        t = self.j(*self.P, "task", "add", "raw", "Raw", "--template",
                   "spike")
        self.assertEqual(t["labels"], ["spike"])
        for h in ("## Question", "## Options", "## How to decide",
                  "## Time box", "## Deliverable", "## Done when"):
            self.assertIn(h, t["detail"])
        self.assertIn("Deliverable: [[", t["detail"])
        self.assertIn("pm kb", t["detail"])
        rc, out, _ = self.run_pm(*self.P, "task", "lint", "raw")
        self.assertEqual(rc, 1)
        self.assertIn("a spike needs a 'Deliverable: path/to/doc.md' line",
                      out)
        self.ok(*self.P, "task", "add", "good", "Good", "--template",
                "spike", "--detail", DETAIL)
        self.assertEqual(self.j(*self.P, "task", "lint", "good")["tasks"][0]
                         ["problems"], [])
        # Not a spike: no deliverable needed.
        self.ok(*self.P, "task", "add", "plain", "Plain", "--detail",
                "Do it. Done when it works.")
        self.assertEqual(self.j(*self.P, "task", "lint", "plain")["tasks"][0]
                         ["problems"], [])
        # Only the Deliverable line missing: the summary says that, not "a
        # done definition or blanks".
        self.ok(*self.P, "task", "add", "nodel", "No deliverable", "--label",
                "spike", "--detail", "Answer it.\n\n## Done when\n\n- written")
        rc, out, _ = self.run_pm(*self.P, "task", "lint", "nodel", "plain")
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[-1],
                         "1 of 2 tasks needs a 'Deliverable: path/to/doc.md' "
                         "line (pm task update SLUG --detail ...)")
        rc, out, _ = self.run_pm(*self.P, "task", "lint", "nodel", "raw")
        self.assertEqual(out.splitlines()[-1],
                         "2 of 2 tasks need a done definition or blanks filled"
                         " in or a 'Deliverable: path/to/doc.md' line (pm task"
                         " update SLUG --detail ...)")


class TestMerge(SpikeCase):
    def test_merge_saves_the_page(self):
        self.spike()
        runs.start_run(self.conn, "demo", "att", model="opus")
        d = self.merge()
        r = d["kb_spike"]
        self.assertEqual((r["action"], r["entry"], r["warn"]),
                         ("add", "att", False))
        e = self.entry()
        self.assertEqual((e["kind"], e["tags"], e["tasks"], e["title"]),
                         ("page", ["spike"], ["att"], "Spike: Attachments"))
        self.assertTrue(e["summary"].startswith("Decision: store"))
        self.assertTrue(e["body"].startswith(DOC.strip()))
        self.assertIn("Source: `docs/spikes/att.md` at commit %s, from spike "
                      "task att." % d["merge_sha"][:12], e["body"])
        p = e["created_by"]
        self.assertEqual((p["author"], p["task"], p["run"], p["commit"]),
                         ("pm", "att", 1, d["merge_sha"]))
        text = self.ok(*self.P, "kb", "list", "--tag", "spike")
        self.assertIn("Spike: Attachments", text)
        self.assertIn("## Options compared", self.ok(*self.P, "kb", "show",
                                                     "att"))
        # In the Activity feed's terms: one kb_add (after the setUp's
        # removal of pm's setup page).
        kinds = [k for k, _ in self.events()
                 if k not in ("kb_read", "kb_brief")]
        self.assertEqual(kinds[kinds.index("kb_purge") + 1:], ["kb_add"])

    def test_merge_text_says_so(self):
        self.spike()
        rc, out, err = self.run_pm(*self.P, "merge", "att", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn("knowledge base: saved spike att's write-up "
                      "(docs/spikes/att.md at ", out)
        self.assertIn("pm kb show att", out)

    def test_not_a_spike_has_no_key(self):
        self.ok(*self.P, "task", "add", "feat", "Feature", "--detail",
                "Done when x.")
        git(self.repo, "checkout", "-q", "-b", "pm/feat")
        with open(os.path.join(self.repo, "f.txt"), "w") as f:
            f.write("f\n")
        git(self.repo, "add", "f.txt")
        git(self.repo, "commit", "-q", "-m", "f")
        git(self.repo, "checkout", "-q", "main")
        self.ok(*self.P, "task", "move", "feat", "review", "--branch",
                "pm/feat")
        self.assertNotIn("kb_spike", self.merge("feat"))
        self.assertEqual(kb.list_entries(self.conn, "demo"), [])

    def test_no_doc_or_no_decision_warns_and_merges(self):
        self.spike(doc=None)
        d = self.merge()
        self.assertEqual(db.get_task(self.conn, "demo", "att")["status"],
                         "done")
        r = d["kb_spike"]
        self.assertTrue(r["warn"])
        self.assertIn("its deliverable docs/spikes/att.md isn't in", r["text"])
        self.assertIn("pm kb spike att --from docs/spikes/att.md --decision",
                      r["text"])
        self.spike("nod", doc="# Spike\n\nWe looked around.\n",
                   path="docs/spikes/att.md")
        rc, out, err = self.run_pm(*self.P, "merge", "nod", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: knowledge base: spike nod has no page yet: "
                      "docs/spikes/att.md has no 'Decision:' line", out)
        self.assertEqual(kb.list_entries(self.conn, "demo"), [])
        # No deliverable line at all.
        self.spike("nodl", detail="Look into it. Done when written.")
        r = self.merge("nodl")["kb_spike"]
        self.assertIn("names no deliverable", r["text"])

    def test_finished_twice_updates_the_page(self):
        self.spike()
        self.merge()
        # Re-run: the doc changes on a new branch, merged again.
        self.ok(*self.P, "task", "move", "att", "in_progress")
        git(self.repo, "checkout", "-q", "-b", "pm/att")
        with open(os.path.join(self.repo, "docs/spikes/att.md"), "w") as f:
            f.write(DOC.replace("as files next to the DB",
                                "in the DB as blobs"))
        git(self.repo, "commit", "-qam", "rework")
        git(self.repo, "checkout", "-q", "main")
        self.ok(*self.P, "task", "move", "att", "review", "--branch",
                "pm/att")
        r = self.merge()["kb_spike"]
        self.assertEqual((r["action"], r["changed"]), ("update",
                                                       ["summary", "body"]))
        e = self.entry()
        self.assertIn("in the DB as blobs", e["summary"])
        self.assertEqual(len(kb.list_entries(self.conn, "demo")), 1)
        edit = [h for h in e["history"] if h["action"] == "edit"]
        self.assertEqual(len(edit), 1)
        self.assertIn("as files next to the DB", edit[0]["before"]["summary"])
        # The same write-up again (another commit): nothing written.
        before = len(e["history"])
        r = self.j(*self.P, "kb", "spike", "att")["results"][0]
        self.assertEqual(r["action"], "unchanged")
        self.assertEqual(len(self.entry()["history"]), before)

    def test_merge_train(self):
        self.spike("s1")
        self.spike("s2")
        d = self.j(*self.P, "merge", "s1", "s2", "--no-tests")
        by = {m["slug"]: m for m in d["merged"]}
        self.assertEqual(by["s1"]["kb_spike"]["action"], "add")
        self.assertEqual(by["s2"]["kb_spike"]["action"], "add")
        self.assertEqual(sorted(e["slug"] for e in kb.list_entries(
            self.conn, "demo", tag="spike")), ["s1", "s2"])


class TestMoveAndBackfill(SpikeCase):
    def test_move_to_done_reads_the_branch(self):
        self.spike()
        out = self.j(*self.P, "task", "move", "att", "done")
        self.assertEqual(out["status"], "done")
        r = out["kb_spike"]
        self.assertEqual(r["action"], "add")
        self.assertEqual(r["commit"], git(self.repo, "rev-parse", "pm/att"))
        text = self.ok(*self.P, "task", "move", "att", "done")
        self.assertNotIn("knowledge base", text)  # already done: no rerun

    def test_by_hand_dry_run_and_decision(self):
        self.ok(*self.P, "task", "add", "old-spike", "Spike: the old one",
                "--detail", "Done when written.")
        # Only a finished spike takes a page (qa-bug-kb-spike-any-task-
        # absolute-path): refused before it has the label and is done.
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "old-spike")
        self.assertEqual(rc, 2)
        self.assertIn("old-spike is not a spike task", err)
        self.ok(*self.P, "task", "update", "old-spike", "--add-label", "spike")
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "old-spike")
        self.assertIn("spike old-spike isn't finished (status backlog)", err)
        self.ok(*self.P, "task", "move", "old-spike", "done")
        path = os.path.join(self.repo, "docs", "old.md")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("# Old\n\nNo decision line here.\n\n## Findings\n\nx\n")
        git(self.repo, "add", "docs/old.md")
        git(self.repo, "commit", "-q", "-m", "old")
        sha = git(self.repo, "rev-parse", "HEAD")
        rc, out, _ = self.run_pm(*self.P, "kb", "spike", "old-spike",
                                 "--from", path)
        self.assertEqual(rc, 1)
        self.assertIn("has no 'Decision:' line", out)
        d = self.j(*self.P, "kb", "spike", "old-spike", "--from", path,
                   "--decision", "Decision: keep it.", "--dry-run")
        r = d["results"][0]
        self.assertEqual((r["action"], r["path"], r["commit"], r["dry_run"]),
                         ("add", "docs/old.md", sha, True))
        self.assertIn("would add page old-spike", self.ok(
            *self.P, "kb", "spike", "old-spike", "--from", path,
            "--decision", "Decision: keep it.", "--dry-run"))
        self.assertEqual(kb.list_entries(self.conn, "demo"), [])
        self.ok(*self.P, "kb", "spike", "old-spike", "--from", path,
                "--decision", "Decision: keep it.")
        e = self.entry("old-spike")
        self.assertEqual((e["summary"], e["created_by"]["commit"]),
                         ("Decision: keep it.", sha))
        # Its page counts as saved (no deliverable line to update it from).
        r = self.j(*self.P, "kb", "spike", "--all")["results"]
        self.assertEqual([(x["task"], x["action"], x["warn"]) for x in r],
                         [("old-spike", "unchanged", False)])

    def test_updates_a_page_added_by_hand(self):
        self.spike()
        self.ok(*self.P, "task", "move", "att", "done", "--note", "x")
        # (that move already saved it; start again from a hand-made page)
        with as_user():
            self.ok(*self.P, "kb", "remove", "att")
            self.ok(*self.P, "kb", "remove", "att", "--purge")
        self.pm("kb", "add", "att", "Spike: Attachments", "--kind", "page",
                "--summary", "Decision: files.", "--body", "Short version.",
                "--tag", "db", "--tag", "spike", "--link", "att")
        d = self.j(*self.P, "kb", "spike", "att", "--dry-run")
        self.assertEqual(d["results"][0]["changed"], ["summary", "body"])
        self.ok(*self.P, "kb", "spike", "att")
        e = self.entry()
        self.assertEqual(e["tags"], ["db", "spike"])
        self.assertTrue(e["body"].startswith("# Spike: attachments"))
        self.assertEqual([h["before"].get("body") for h in e["history"]
                          if h["action"] == "edit"], ["Short version."])

    def test_removed_and_purged_pages_are_not_recreated(self):
        self.spike()
        self.ok(*self.P, "task", "move", "att", "done")
        with as_user():
            self.ok(*self.P, "kb", "remove", "att")
        rc, out, _ = self.run_pm(*self.P, "kb", "spike", "--all")
        self.assertEqual(rc, 1)
        self.assertIn("was removed", out)
        self.assertIn("pm kb restore att", out)
        self.assertTrue(self.entry()["removed"])
        with as_user():
            self.ok(*self.P, "kb", "remove", "att", "--purge")
        rc, out, _ = self.run_pm(*self.P, "kb", "spike", "att")
        self.assertIn("deleted for good", out)
        self.assertEqual(kb.list_entries(self.conn, "demo", removed=True), [])
        self.ok(*self.P, "kb", "spike", "att", "--force")
        self.assertEqual(self.entry()["tags"], ["spike"])

    def test_slug_taken_by_another_entry(self):
        self.pm("kb", "add", "att", "A problem", "--summary", "x")
        self.spike()
        r = self.merge()["kb_spike"]
        self.assertTrue(r["warn"])
        self.assertIn("--entry att-result", r["text"])
        self.assertEqual(r["action"], "refused")
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "att")
        self.assertEqual(rc, 2)
        self.assertIn("the entry att is a problem, not a page", err)
        self.ok(*self.P, "kb", "spike", "att", "--entry", "att-result")
        self.assertEqual(self.entry("att-result")["tasks"], ["att"])

    def test_knowledge_base_off(self):
        with as_user():  # turning a plugin off is the user's
            self.ok("-p", "demo", "plugin", "disable", "kb", "--this-project")
        self.spike()
        self.assertNotIn("kb_spike", self.merge())


# An older spike's detail, as on the real board's db-postgres-spike: no
# Deliverable line, and the Deliverable section names another spike's doc
# in passing. Its page was saved by hand from the write-up and linked.
OLD_DETAIL = """## Question

Is SQLite good enough, or should we migrate to Postgres?

## Deliverable

A written recommendation committed on the branch, in the same shape as
the attachments spike's write-up (docs/spikes/attachments.md): the
decision first, then why, the options and the follow-up tasks.

## Done when

- The recommendation is merged."""


class TestBackfilledSpike(SpikeCase):
    def backfilled(self, detail):
        self.ok(*self.P, "task", "add", "db-postgres-spike", "Spike: Postgres?",
                "--label", "spike", "--detail", detail)
        self.ok(*self.P, "task", "move", "db-postgres-spike", "done")
        path = os.path.join(self.tmp, "db-spike.md")
        with open(path, "w") as f:
            f.write(DOC)
        self.ok(*self.P, "kb", "spike", "db-postgres-spike", "--from", path)
        e = self.entry("db-postgres-spike")
        self.assertIn("spike", e["tags"])

    def test_prose_mention_is_not_the_deliverable(self):
        self.assertIsNone(kb_spike.deliverable(OLD_DETAIL))
        self.backfilled(OLD_DETAIL)
        rc, out, _ = self.run_pm(*self.P, "kb", "spike", "--all")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("warning", out)
        self.assertNotIn("attachments.md", out)
        self.assertIn("spike db-postgres-spike has its page db-postgres-spike",
                      out)

    def test_linked_page_counts_when_the_deliverable_is_not_in_main(self):
        self.backfilled("Deliverable: docs/db-spike.md\n\nDone when merged.")
        rc, out, _ = self.run_pm(*self.P, "kb", "spike", "--all")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("warning", out)
        self.assertIn("its deliverable docs/db-spike.md isn't in main", out)
        r = self.j(*self.P, "kb", "spike", "--all")["results"][0]
        self.assertEqual((r["action"], r["warn"], r["entry"]),
                         ("unchanged", False, "db-postgres-spike"))


TECH_DOC = """# Spike: the stack

**Decision: keep the stack.** Look again if pm ships as one binary.

## Why

Nothing here is slow because it is hand-written.
"""

TECH_DETAIL = """## Question

Does the project need a library or Rust?

## Deliverable

Deliverable: docs/spikes/tech-stack.md

## Done when

- The doc exists."""


class TestLinkedPageIsNotTheTarget(SpikeCase):
    """kb-spike-overwrites-linked-page: a spike task linked to an older
    spike's page (the request assistant's "related reading") merged, and
    its write-up replaced that page. The page a write-up goes to is the
    one holding this task's write-up, or the task's slug; never a link."""

    def old_page(self, legacy=False):
        """db-postgres-spike, done, with its page. ``legacy``: saved before
        saves recorded their task (as on the real board): only its
        creator's provenance names the task."""
        self.ok(*self.P, "task", "add", "db-postgres-spike",
                "Spike: Postgres?", "--label", "spike", "--detail",
                OLD_DETAIL)
        self.ok(*self.P, "task", "move", "db-postgres-spike", "done")
        if legacy:
            self.ok(*self.P, "kb", "add", "db-postgres-spike",
                    "Spike: Postgres?", "--kind", "page", "--summary",
                    "Decision: stay on SQLite.", "--body", DOC, "--tag",
                    "spike", "--link", "db-postgres-spike", "--task",
                    "db-postgres-spike", "--author", "pm")
        else:
            path = os.path.join(self.tmp, "db-spike.md")
            with open(path, "w") as f:
                f.write(DOC)
            self.ok(*self.P, "kb", "spike", "db-postgres-spike", "--from",
                    path)
        return self.snapshot()

    def snapshot(self, slug="db-postgres-spike"):
        e = self.entry(slug)
        return {k: e[k] for k in ("title", "summary", "body", "tags",
                                  "kind", "removed")}

    def tech(self, slug="tech-stack-spike", link=True):
        self.spike(slug, detail=TECH_DETAIL, doc=TECH_DOC,
                   path="docs/spikes/tech-stack.md")
        if link:  # what the request assistant does (kb_brief's instructions)
            self.ok(*self.P, "kb", "link", "db-postgres-spike", slug,
                    "--author", "assistant")

    def test_the_incident_merge(self):
        for legacy in (True, False):
            with self.subTest(legacy=legacy):
                if not legacy:
                    self.setUp()
                old = self.old_page(legacy=legacy)
                self.tech()
                rc, out, err = self.run_pm(*self.P, "merge",
                                           "tech-stack-spike", "--no-tests")
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.snapshot(), old)
                self.assertIn("knowledge base: saved spike tech-stack-spike's"
                              " write-up (docs/spikes/tech-stack.md at ", out)
                self.assertIn("as page tech-stack-spike", out)
                e = self.entry("tech-stack-spike")
                self.assertEqual((e["tags"], e["tasks"]),
                                 (["spike"], ["tech-stack-spike"]))
                self.assertTrue(e["summary"].startswith("Decision: keep the"))
                self.assertEqual(kb_spike.owner(self.conn, "demo",
                                                "tech-stack-spike"),
                                 "tech-stack-spike")
                self.assertEqual(kb_spike.owner(self.conn, "demo",
                                                "db-postgres-spike"),
                                 "db-postgres-spike")
                # The link stays: related reading.
                self.assertIn("tech-stack-spike",
                              self.entry("db-postgres-spike")["tasks"])
                # By hand afterwards (what the PM did next): the same page.
                r = self.j(*self.P, "kb", "spike", "tech-stack-spike")
                self.assertEqual((r["results"][0]["action"],
                                  r["results"][0]["entry"]),
                                 ("unchanged", "tech-stack-spike"))
                path = os.path.join(self.tmp, "tech.md")
                with open(path, "w") as f:
                    f.write(TECH_DOC.replace("keep the stack", "keep it"))
                r = self.j(*self.P, "kb", "spike", "tech-stack-spike",
                           "--from", path)["results"][0]
                self.assertEqual((r["action"], r["entry"]),
                                 ("update", "tech-stack-spike"))
                self.assertEqual(self.snapshot(), old)

    def test_by_hand_in_the_same_state(self):
        old = self.old_page()
        # A spike with no deliverable line: its move to done saves nothing.
        self.ok(*self.P, "task", "add", "tech", "Spike: stack", "--label",
                "spike", "--detail", "Answer it. Done when written.")
        self.ok(*self.P, "kb", "link", "db-postgres-spike", "tech",
                "--author", "assistant")
        self.ok(*self.P, "task", "move", "tech", "done")
        self.assertEqual(self.snapshot(), old)
        path = os.path.join(self.tmp, "tech.md")
        with open(path, "w") as f:
            f.write(TECH_DOC)
        out = self.ok(*self.P, "kb", "spike", "tech", "--from", path)
        self.assertIn("as page tech", out)
        self.assertEqual(self.snapshot(), old)
        self.assertEqual(self.entry("tech")["summary"][:18],
                         "Decision: keep the")

    def test_refusals(self):
        old = self.old_page()
        self.tech(link=False)
        self.ok(*self.P, "task", "move", "tech-stack-spike", "done")
        path = os.path.join(self.tmp, "tech.md")
        with open(path, "w") as f:
            f.write(TECH_DOC)
        # --entry naming another task's page: an error, with the command.
        rc, out, err = self.run_pm(*self.P, "kb", "spike",
                                   "tech-stack-spike", "--entry",
                                   "db-postgres-spike", "--from", path)
        self.assertEqual(rc, 2)
        self.assertIn("the entry db-postgres-spike holds spike "
                      "db-postgres-spike's write-up", err)
        self.assertIn("`pm kb spike tech-stack-spike --entry "
                      "tech-stack-spike-result --from %s`" % path, err)
        self.assertIn("add --replace", err)
        self.assertEqual(self.snapshot(), old)
        # A page that isn't a spike page.
        self.ok(*self.P, "kb", "add", "conv-x", "A convention", "--kind",
                "page", "--body", "Do it so.", "--tag", "convention")
        conv = self.snapshot("conv-x")
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "tech-stack-spike",
                                 "--entry", "conv-x", "--from", path)
        self.assertEqual(rc, 2)
        self.assertIn("conv-x is not a spike page", err)
        self.assertEqual(self.snapshot("conv-x"), conv)
        # The dry run refuses too (not "would update").
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "tech-stack-spike",
                                 "--entry", "db-postgres-spike", "--from",
                                 path, "--dry-run")
        self.assertEqual(rc, 2)
        self.assertIn("was not saved", err)

    def test_task_slug_held_by_another_task_is_refused_at_merge(self):
        # Spike "a" saved its write-up under "b" (by hand, --entry b); then
        # spike "b" merges: page b holds a's write-up.
        self.ok(*self.P, "task", "add", "a", "Spike A", "--label", "spike",
                "--detail", "Done when written.")
        self.ok(*self.P, "task", "move", "a", "done")
        path = os.path.join(self.tmp, "a.md")
        with open(path, "w") as f:
            f.write(DOC)
        self.ok(*self.P, "kb", "spike", "a", "--entry", "b", "--from", path)
        held = self.snapshot("b")
        self.tech("b", link=False)
        rc, out, err = self.run_pm(*self.P, "merge", "b", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertEqual(db.get_task(self.conn, "demo", "b")["status"],
                         "done")
        self.assertIn("warning: knowledge base: spike b's write-up was not "
                      "saved: the entry b holds spike a's write-up", out)
        self.assertIn("`pm kb spike b --entry b-result`", out)
        self.assertEqual(self.snapshot("b"), held)
        # By hand: an error.
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "b")
        self.assertEqual(rc, 2)
        self.assertIn("b holds spike a's write-up", err)
        # Spike a still owns it: a's re-save updates it.
        with open(path, "w") as f:
            f.write(DOC.replace("as files", "as rows"))
        r = self.j(*self.P, "kb", "spike", "a", "--from", path)["results"][0]
        self.assertEqual((r["action"], r["entry"]), ("update", "b"))
        # As told: b's own page.
        self.ok(*self.P, "kb", "spike", "b", "--entry", "b-result")
        self.assertEqual(self.entry("b-result")["summary"][:18],
                         "Decision: keep the")
        # And its next save finds it without --entry.
        r = self.j(*self.P, "kb", "spike", "b")["results"][0]
        self.assertEqual((r["action"], r["entry"]), ("unchanged",
                                                     "b-result"))

    def test_merge_json_names_the_refusal(self):
        self.ok(*self.P, "task", "add", "a", "Spike A", "--label", "spike",
                "--detail", "Done when written.")
        self.ok(*self.P, "task", "move", "a", "done")
        path = os.path.join(self.tmp, "a.md")
        with open(path, "w") as f:
            f.write(DOC)
        self.ok(*self.P, "kb", "spike", "a", "--entry", "b", "--from", path)
        self.tech("b", link=False)
        r = self.merge("b")["kb_spike"]
        self.assertEqual((r["action"], r["entry"], r["warn"], r["suggest"]),
                         ("refused", "b", True, "pm kb spike b --entry "
                          "b-result"))
        self.assertEqual(r["reason"], "holds spike a's write-up")

    def test_replace(self):
        old = self.old_page()
        self.tech()
        self.merge("tech-stack-spike")
        path = os.path.join(self.tmp, "tech.md")
        with open(path, "w") as f:
            f.write(TECH_DOC)
        out = self.ok(*self.P, "kb", "spike", "tech-stack-spike", "--entry",
                      "db-postgres-spike", "--from", path, "--replace")
        self.assertIn("replaced page db-postgres-spike (it holds spike "
                      "db-postgres-spike's write-up) with spike "
                      "tech-stack-spike's write-up", out)
        self.assertIn("pm kb show db-postgres-spike --history", out)
        self.assertIn("pm kb edit db-postgres-spike", out)
        e = self.entry("db-postgres-spike")
        self.assertTrue(e["summary"].startswith("Decision: keep the"))
        edit = [h for h in e["history"] if h["action"] == "edit"][-1]
        self.assertEqual(edit["before"]["body"], old["body"])
        self.assertEqual(kb_spike.owner(self.conn, "demo",
                                        "db-postgres-spike"),
                         "tech-stack-spike")
        # Its old task's save is now the one refused.
        db_path = os.path.join(self.tmp, "db-spike.md")
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "db-postgres-spike",
                                 "--from", db_path)
        self.assertEqual(rc, 2)
        self.assertIn("holds spike tech-stack-spike's write-up", err)
        # A restore by hand (pm kb edit of the body) gives it back to the
        # task that created it.
        self.ok(*self.P, "kb", "edit", "db-postgres-spike", "--title",
                old["title"], "--summary", old["summary"], "--body",
                old["body"])
        self.assertEqual(self.snapshot(), old)
        self.assertEqual(kb_spike.owner(self.conn, "demo",
                                        "db-postgres-spike"),
                         "db-postgres-spike")
        # --replace never overwrites an entry that isn't a page.
        self.pm("kb", "add", "prob", "A problem", "--summary", "x")
        rc, _, err = self.run_pm(*self.P, "kb", "spike", "tech-stack-spike",
                                 "--entry", "prob", "--from", path,
                                 "--replace")
        self.assertEqual(rc, 2)
        self.assertIn("prob is a problem, not a page", err)
        self.assertNotIn("--replace", err)

    def test_own_page_under_another_slug_is_updated(self):
        # The task's slug is a problem entry: its page went to att-result;
        # a corrected doc after the merge updates that page.
        self.pm("kb", "add", "att", "A problem", "--summary", "x")
        self.spike()
        self.merge()
        self.ok(*self.P, "kb", "spike", "att", "--entry", "att-result")
        path = os.path.join(self.tmp, "fixed.md")
        with open(path, "w") as f:
            f.write(DOC.replace("as files", "as rows"))
        r = self.j(*self.P, "kb", "spike", "att", "--from", path)["results"][0]
        self.assertEqual((r["action"], r["entry"]), ("update", "att-result"))
        self.assertEqual(self.entry("att")["kind"], "problem")
        self.assertEqual(self.entry("att")["summary"], "x")

    def test_merge_train_prints_the_saved_line(self):
        self.old_page()
        self.tech()
        self.spike("s2")
        rc, out, err = self.run_pm(*self.P, "merge", "tech-stack-spike",
                                   "s2", "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn("    knowledge base: saved spike tech-stack-spike's "
                      "write-up", out)
        self.assertIn("    knowledge base: saved spike s2's write-up", out)

    def test_saved_once_on_the_attempt_that_merges(self):
        # The first attempt fails on a (flaky) test; the second merges.
        flag = os.path.join(self.tmp, "second")
        self.ok(*self.P, "project", "set", "--test-cmd",
                "test -f %s || { touch %s; exit 1; }" % (flag, flag))
        self.old_page()
        old = self.snapshot()
        self.tech()
        rc, out, err = self.run_pm(*self.P, "merge", "tech-stack-spike")
        self.assertNotEqual(rc, 0)
        self.assertNotIn("as page tech-stack-spike", out + err)
        self.assertEqual([e for e in kb.list_entries(self.conn, "demo")
                          if e["slug"] == "tech-stack-spike"], [])
        d = self.j(*self.P, "merge", "tech-stack-spike")
        self.assertEqual((d["kb_spike"]["action"], d["kb_spike"]["entry"]),
                         ("add", "tech-stack-spike"))
        self.assertIn("as page tech-stack-spike", d["kb_spike"]["text"])
        adds = [x for k, x in self.events() if k == "kb_add"
                and x["entry"] == "tech-stack-spike"]
        self.assertEqual(len(adds), 1)
        self.assertEqual(self.snapshot(), old)


class TestBoardMove(SpikeCase):
    """A spike moved to Done on the board saves its page, as ``pm task move
    SLUG done`` does: the task route and a drag to the Done lane."""

    def setUp(self):
        super().setUp()
        import threading
        from pmtool import server
        from tests import server_threads
        self.srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        self.srv.quiet = True
        self.srv.repo_hint = self.repo
        requests = server_threads.track(self.srv)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
            self.assertEqual(server_threads.join(requests), [])
        self.addCleanup(stop)

    def post(self, path, body, status=200):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        self.addCleanup(c.close)
        data = json.dumps(body).encode()
        c.request("POST", path, body=data, headers={
            "Host": "127.0.0.1:%d" % self.srv.port,
            "Content-Type": "application/json",
            "X-PM-Token": self.srv.write_token})
        r = c.getresponse()
        out = json.loads(r.read())
        self.assertEqual(r.status, status, out)
        return out

    def test_task_route_saves_the_page(self):
        self.spike()
        t = self.post("/api/tasks/demo/att", {"status": "done"})
        self.assertEqual(t["status"], "done")
        self.assertEqual((t["kb_spike"]["action"], t["kb_spike"]["path"]),
                         ("add", "docs/spikes/att.md"))
        self.assertTrue(self.entry()["summary"].startswith("Decision:"))
        # Not again for a task already done, nor for another field.
        self.assertNotIn("kb_spike", self.post("/api/tasks/demo/att",
                                               {"status": "done"}))
        self.assertNotIn("kb_spike", self.post("/api/tasks/demo/att",
                                               {"priority": "P1"}))

    def test_drag_to_done_saves_the_page(self):
        self.spike()
        self.ok(*self.P, "task", "add", "plain", "Not a spike")
        out = self.post("/api/tasks/demo/att/rank",
                        {"top": True, "status": "done", "group": ["plain"]})
        self.assertEqual([(r["task"], r["action"]) for r in out["kb_spike"]],
                         [("att", "add")])
        self.assertEqual(self.entry()["tags"], ["spike"])

    def test_no_doc_warns_but_the_move_stands(self):
        self.spike(doc=None)
        t = self.post("/api/tasks/demo/att", {"status": "done"})
        self.assertEqual(t["status"], "done")
        self.assertTrue(t["kb_spike"]["warn"])
        self.assertIn("pm kb spike att --from", t["kb_spike"]["text"])
        # A non-spike task gets no key.
        self.assertNotIn("kb_spike", self.post("/api/tasks/demo/flaky",
                                               {"status": "done"}))


class TestLongPages(SpikeCase):
    def long_doc(self, n):
        parts = ["# Spike: long\n\nDecision: do the long thing.\n"]
        parts.append("## Why\n\n" + "Because it is so. " * 100)
        i = 0
        while sum(map(len, parts)) < n:
            i += 1
            parts.append("## Evidence %d\n\n%s" % (i, "measured x. " * 300))
        return "\n\n".join(parts)

    def test_long_write_up_is_stored_whole_and_briefed_short(self):
        doc = self.long_doc(30000)
        self.spike(doc=doc)
        self.merge()
        e = self.entry()
        self.assertGreater(len(e["body"]), 30000)
        self.assertTrue(e["body"].startswith(doc.strip()))
        shown = self.ok(*self.P, "kb", "show", "att")
        self.assertIn("## Evidence %d" % (doc.count("## Evidence")), shown)
        b = kb_brief.build(self.conn, "demo", task="att", log=False)
        self.assertEqual([x["slug"] for x in b["entries"]], ["att"])
        self.assertLess(len(b["text"]), 16000)
        self.assertIn("Decision: do the long thing.", b["text"])
        self.assertIn("## Why", b["text"])
        self.assertIn("Left out of this brief:", b["text"])
        self.assertIn("Read the whole page with `pm kb show att`", b["text"])
        # The kb_edit event doesn't carry 30,000 characters twice.
        self.ok(*self.P, "kb", "edit", "att", "--body", doc + "\n\nMore.")
        ev = [d for k, d in self.events() if k == "kb_edit"][-1]
        self.assertIn("characters;", ev["after"]["body"])
        self.assertLess(len(json.dumps(ev)), 2000)
        self.assertTrue(self.entry()["history"][-1]["after"]["body"]
                        .endswith("measured x. \n\nMore."))

    def test_too_long_is_refused_plainly(self):
        self.spike(doc=self.long_doc(kb.MAX_PAGE_BODY + 100))
        r = self.merge()["kb_spike"]
        self.assertTrue(r["warn"])
        self.assertIn("a page holds at most %d" % kb.MAX_PAGE_BODY,
                      r["text"])
        self.assertEqual(kb.list_entries(self.conn, "demo"), [])

    def test_caps(self):
        big = "x" * (kb.MAX_TEXT + 10)
        self.pm("kb", "add", "pg", "Page", "--kind", "page", "--body", big)
        err = self.pm_err("kb", "add", "pr", "Problem", "--body", big)
        self.assertIn("body is too long", err)
        err = self.pm_err("kb", "edit", "pg", "--kind", "problem")
        self.assertIn("too long for a problem", err)

    def test_spike_label_alone_does_not_match(self):
        self.pm("kb", "add", "other", "Spike: queues", "--kind", "page",
                "--summary", "Decision: no queue.", "--tag", "spike")
        self.ok(*self.P, "task", "add", "new-spike", "Spike: caching",
                "--label", "spike", "--detail", "Done when written.")
        self.pm("kb", "add", "big", "Unrelated", "--body", "z" * 16000)
        b = kb_brief.build(self.conn, "demo", task="new-spike", log=False)
        self.assertEqual(b["mode"], "selected")
        self.assertEqual(b["entries"], [])

    def test_brief_body(self):
        body = "Intro.\n\n## Evidence\n\n" + "e" * 5000 + \
            "\n\n## Recommendation\n\nDo B.\n\n## More\n\n" + "m" * 900
        text, left = kb.brief_body(body, limit=2000)
        self.assertEqual(text, "Intro.\n\n## Recommendation\n\nDo B.\n\n"
                               "## More\n\n" + "m" * 900)
        self.assertEqual(left, ["Evidence"])
        self.assertEqual(kb.brief_body("short"), ("short", []))


class TestMasking(SpikeCase):
    def test_doc_text_is_masked(self):
        secret, mark = planted(0)
        self.spike(doc=DOC + "\nkey: " + secret + "\n")
        self.merge()
        self.assertNotIn(mark, self.entry()["body"])
        self.assertIn(text_mask.MASK, self.entry()["body"])


# ---------------------------------------------------------------- the board

class TestBoardFiles(SpikeCase):
    def test_spike_module_is_declared_and_used(self):
        from tests.test_kb_board import KB_DIR, plugin_file
        with open(os.path.join(KB_DIR, "pm-plugin.json"), encoding="utf-8") as f:
            self.assertIn("kb-spike.js", json.load(f)["provides"]["static"])
        self.assertIn('from "./kb-spike.js"', plugin_file("kb-sheet.js"))
        self.assertIn('from "./kb-spike.js"', plugin_file("kb-list.js"))
        self.assertIn('from "./kb-spike.js"', plugin_file("kb-entry.js"))
        # The board's deliverable rule is the CLI's.
        self.assertIn(kb_spike.DELIVERABLE_RE.pattern.split("deliverable")[1][:20],
                      plugin_file("kb-spike.js"))


from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
import unittest  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def seed_spikes(conn):
    """Three spike tasks on the demo board: one done with its page (the
    real docs/db-spike.md), one done without, one still running."""
    with open(os.path.join(ROOT, "docs", "db-spike.md"), encoding="utf-8") as f:
        doc = f.read()
    db.add_task(conn, "demo", "sqlite-spike", "Spike: is SQLite good enough, or should we migrate to Postgres?",
                detail="## Deliverable\n\nDeliverable: docs/db-spike.md\n\n## Done when\n\n- x", labels=["spike"])
    db.update_task(conn, "demo", "sqlite-spike", status="done")
    t = db.get_task(conn, "demo", "sqlite-spike")
    kb_spike.save(conn, "demo", t, doc, "docs/db-spike.md", "0a776ae0c3b1", writer=text_mask.AGENT,
                  author="pm")
    db.add_task(conn, "demo", "old-spike", "Spike: what the board needs", labels=["spike"],
                detail="Deliverable: docs/board-ui-spike.md\n\nDone when written.")
    db.update_task(conn, "demo", "old-spike", status="done")
    db.add_task(conn, "demo", "open-spike", "Spike: can we store attachments?", labels=["spike"],
                detail="Deliverable: docs/spikes/attachments.md\n\nDone when written.")
    db.update_task(conn, "demo", "open-spike", status="in_progress")
    kb.add_entry(conn, "demo", "conventions", "How changes are made here", kind="page",
                 summary="Stdlib only.", body="A feature is new files.", tags=["convention"],
                 writer=text_mask.AGENT, prov={"writer": text_mask.AGENT, "author": "pm", "host": "claude-code"})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSpikesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=12, prepare=seed_spikes)

    def setUp(self):
        from tests.test_kb_board import scheme
        self.b.size(1440, 900)
        scheme(self.b, "light")

    def sheet(self, slug):
        b = self.b
        b.open("/?project=demo")
        b.js("import('/detail.js').then(m => m.openDetail('demo--%s'))" % slug)
        b.wait("!!document.querySelector('.plugin-detail[data-plugin=kb] .kb-spike-result')", 10)
        return "document.querySelector('.plugin-detail[data-plugin=kb] .kb-spike-result')"

    def test_list_spikes_button(self):
        from tests.test_kb_board import open_kb
        b = self.b
        open_kb(b)
        self.assertEqual(b.js("document.querySelectorAll('.kb-row').length"), 2)
        btn = "document.querySelector('[data-k=spikes]')"
        self.assertEqual(b.js(btn + ".getAttribute('aria-pressed')"), "false")
        b.js(btn + ".focus()")
        b.key("Enter")
        b.wait("document.querySelectorAll('.kb-row').length === 1")
        self.assertEqual(b.js(btn + ".getAttribute('aria-pressed')"), "true")
        self.assertEqual(b.js("document.getElementById('kb-tag').value"), "spike")
        self.assertIn("1 of 2 entries match", b.js("document.querySelector('.kb-count').textContent"))
        self.assertEqual(b.js("document.activeElement.dataset.k"), "spikes")
        b.key("Enter")
        b.wait("document.querySelectorAll('.kb-row').length === 2")

    def test_entry_shows_decision_and_full_write_up(self):
        from tests.test_kb_board import open_kb
        b = self.b
        open_kb(b, "entry=sqlite-spike")
        heads = b.js("[...document.querySelectorAll('.kb-entry h4')].map(n => n.textContent)")
        self.assertEqual(heads[:2], ["Decision", "Full write-up"])
        text = b.js("document.querySelector('.kb-page-text').innerText")
        self.assertIn("What I couldn't measure", text)
        self.assertIn("Source: docs/db-spike.md at commit 0a776ae0c3b1", text)
        self.assertTrue(b.js("!!document.querySelector('[data-k=\"etask:sqlite-spike\"]')"))

    def test_sheet_shows_the_result(self):
        b = self.b
        box = self.sheet("sqlite-spike")
        self.assertEqual(b.js(box + ".dataset.state"), "saved")
        self.assertIn("Spike result", b.js(box + ".innerText"))
        self.assertIn("Decision: stay on SQLite.", b.js(box + ".querySelector('.kb-spike-decision').textContent"))
        # Not listed twice: the other linked entries only.
        self.assertEqual(b.js("document.querySelectorAll('.plugin-detail[data-plugin=kb] .kb-sheet-entry').length"), 0)
        b.js(box + ".querySelector('.kb-spike-title').click()")
        b.wait("location.hash === '#entry=sqlite-spike' && !document.getElementById('detail').open")
        box = self.sheet("open-spike")
        self.assertEqual(b.js(box + ".dataset.state"), "none")
        self.assertIn("When this spike is merged or moved to Done, its write-up (docs/spikes/attachments.md) "
                      "becomes a knowledge base page, shown here.", b.js(box + ".innerText"))
        box = self.sheet("old-spike")
        self.assertIn("No knowledge base page for this spike yet. Add it from a terminal: pm kb spike old-spike",
                      b.js(box + ".innerText"))

    def test_layouts_and_screenshots(self):
        from tests.test_kb_board import open_kb, scheme
        b = self.b
        for w, h in ((390, 844), (1024, 768), (1440, 900)):
            for sch in ("light", "dark"):
                with self.subTest(width=w, scheme=sch):
                    b.size(w, h)
                    scheme(b, sch)
                    open_kb(b)
                    b.js("document.querySelector('[data-k=spikes]').click()")
                    b.wait("document.querySelectorAll('.kb-row').length === 1")
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                    b.shot("spike-list-%d-%s" % (w, sch))
                    b.js("document.querySelector('[data-k=spikes]').click()")
                    open_kb(b, "entry=sqlite-spike")
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                    b.shot("spike-entry-%d-%s" % (w, sch))
                    box = self.sheet("sqlite-spike")
                    b.js(box + ".scrollIntoView()")
                    b.wait("document.getAnimations().every(a => a.playState !== 'running')", 10)
                    time.sleep(0.3)
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                    b.shot("spike-sheet-%d-%s" % (w, sch))
                    if w == 390:
                        small = b.js("[...document.querySelectorAll('.kb-spike-result a, .kb [data-k=spikes]')]"
                                     ".filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5)"
                                     ".map(n => n.className)")
                        self.assertEqual(small, [])
                    b.js("document.getElementById('detail').close()")
        scheme(b, "light")
