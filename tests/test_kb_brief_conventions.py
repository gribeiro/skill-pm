"""Convention pages in a brief that must select (pmtool/kb_brief.py,
CONVENTION_SHARE; docs/kb/design.md): a share of the room goes to them
first, the safety page before the others and role-relevant ones next, and
the ones left out are named in an index line."""

import os
import tempfile
import unittest
from unittest import mock

from pmtool import db, kb, kb_brief, text_mask

PROV = {"writer": text_mask.AGENT, "author": "pm", "host": "claude-code"}
FILLER = ("The merge lock and the worker launch race again under load. " * 40)


class BriefConventions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp.name, "pm.db"), "PM_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")
        db.add_task(self.conn, "p", "race", "Fix the worker launch race",
                    detail="The merge lock and the worker launch race.")
        # Many problems that match the task's words, newest last, so the
        # conventions would come after all of them in rank order.
        for i in range(14):
            self.add("problem-%02d" % i, "Launch race %d" % i, "problem",
                     ["launch"], FILLER)
        self.add("conv-safety", "Safety: never the real DB", "page",
                 ["convention", "safety"], "Use a temp PM_DB. " * 30)
        self.add("conv-tests", "Running the checks", "page",
                 ["convention", "test"], "Run one module. " * 30)
        self.add("conv-merge", "Merging", "page", ["convention", "merge"],
                 "Merge with pm merge. " * 30)

    def add(self, slug, title, kind, tags, body):
        kb.add_entry(self.conn, "p", slug, title, kind=kind,
                     summary=title + ".", body=body, tags=tags,
                     writer=text_mask.AGENT, prov=PROV)

    def brief(self, role, **kw):
        return kb_brief.build(self.conn, "p", task="race", role=role,
                              log=False, **kw)

    def order(self, role):
        ctx = kb_brief.task_context(self.conn, "p", "race")
        matching = [(r, why) for r, why, _ in kb_brief.rank(
            self.conn, "p", ctx) if why]
        return [r["slug"] for r, _ in kb_brief._convention_order(matching,
                                                                  role)]

    def test_order_safety_first_then_the_role(self):
        self.assertEqual(self.order("worker")[:2], ["conv-safety",
                                                    "conv-tests"])
        self.assertEqual(self.order("qa")[:2], ["conv-safety", "conv-tests"])
        self.assertEqual(self.order("lead")[:2], ["conv-safety",
                                                  "conv-merge"])
        self.assertEqual(self.order("assistant")[0], "conv-safety")

    def test_worker_and_lead_briefs_carry_safety_and_their_page(self):
        b = self.brief("worker")
        self.assertEqual(b["mode"], "selected")
        slugs = [e["slug"] for e in b["entries"]]
        self.assertIn("conv-safety", slugs)
        self.assertIn("conv-tests", slugs)
        self.assertLessEqual(len(b["text"]), b["max_chars"])
        slugs = [e["slug"] for e in self.brief("lead", max_chars=12000)[
            "entries"]]
        self.assertIn("conv-safety", slugs)
        self.assertIn("conv-merge", slugs)
        # Before the share, every convention came after every problem
        # that matched the task's words, and none fit.

    def test_conventions_take_a_share_not_the_brief(self):
        b = self.brief("worker")
        conv = sum(e["chars"] for e in b["entries"]
                   if e["slug"].startswith("conv-"))
        self.assertLess(conv, b["max_chars"] * 0.4)
        self.assertTrue(any(e["slug"].startswith("problem-")
                            for e in b["entries"]))

    def test_small_brief_names_every_convention_it_leaves_out(self):
        b = self.brief("qa", max_chars=3000)
        # Room for two of the three: safety and the role's page.
        self.assertEqual(sorted(e["slug"] for e in b["entries"]),
                         ["conv-safety", "conv-tests"])
        left = [x["slug"] for x in b["left_out"]
                if x["slug"].startswith("conv-")]
        self.assertTrue(left, b["entries"])
        for slug in left:
            self.assertIn("`%s`" % slug, b["text"].split(
                "Conventions not included here:")[1])

    def test_whole_base_that_fits_is_unchanged(self):
        db.upsert_project(self.conn, "small", goal="g")
        db.add_task(self.conn, "small", "t", "A task")
        kb.add_entry(self.conn, "small", "conv-a", "A", kind="page",
                     summary="A.", body="a", tags=["convention"],
                     writer=text_mask.AGENT, prov=PROV)
        b = kb_brief.build(self.conn, "small", task="t", log=False)
        self.assertEqual(b["mode"], "all")
        self.assertNotIn("Conventions not included", b["text"])


if __name__ == "__main__":
    unittest.main()
