"""Regression tests for the second batch of Sprint 9 QA bugs
(task qa-fixes-s9-b): relation messages and rules, the transcript tail
for a task without runs, one Activity row per board quick edit, and the
board server staying quiet when a browser drops a connection."""
import json
import unittest

from pmtool import db, relations
from tests.test_server import ServerTestCase


class RelCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        for s in ("d1", "d2", "par", "c1", "c2", "c3", "orig"):
            db.add_task(self.conn, "p", s, s.upper())

    def t(self, slug):
        return db.get_task(self.conn, "p", slug)

    def events(self, slug, kind):
        return [e["data"] for e in db.list_events(
            self.conn, "p", task_id=db.task_id("p", slug))
            if e["kind"] == kind]


class TestReverseDuplicateMessage(RelCase):
    """qa-bug-relate-reverse-duplicate-message"""

    def test_reverse_duplicate_names_the_cycle(self):
        relations.relate(self.conn, "p", "d1", "duplicate", "d2")
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "d2", "duplicate", "d1")
        msg = str(cm.exception)
        self.assertNotIn("d2 a duplicate of d2", msg)
        self.assertEqual(msg, "d1 is already a duplicate of d2, so d2 can't "
                              "be a duplicate of d1 (that would be a cycle)")
        self.assertEqual(self.t("d2")["status"], "backlog")

    def test_chain_still_suggests_the_original(self):
        relations.relate(self.conn, "p", "d1", "duplicate", "d2")
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "orig", "duplicate", "d1")
        self.assertIn("mark orig a duplicate of d2 instead",
                      str(cm.exception))


if __name__ == "__main__":
    unittest.main()
