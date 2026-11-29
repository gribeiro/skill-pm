"""Leftovers from the roadmap end-to-end test (s20-small-design,
leftovers-roadmap-settings):

3. ``pm sprint delete`` by the user at a terminal deletes as "you", as the
   board does, so a roadmap goal planned into the sprint goes back to
   approved and waits on the PM again (it logged ``by: pm``, which counts
   as the PM's own acknowledgement).
5. ``needs_pm.pm_checked`` looked up ``request_waiting.record_pm_check``,
   which does not exist: it calls ``note_pm_check``.
6. ``pm sprint delete``'s refusal for a sprint with tasks names the two
   ways out: ``pm task update SLUG --sprint`` and ``pm task drop``."""
import argparse
import os
import tempfile
import unittest
from unittest import mock

from pmtool import db, needs_pm, request_waiting, sprint_delete, sprint_delete_cli
from pmtool import roadmap as rm


class _DB(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conn = db.connect(os.path.join(tmp.name, "pm.db"))
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="", base="main")


class PmCheckedTest(_DB):
    def test_calls_the_real_record(self):
        seen = []
        with mock.patch.object(request_waiting, "note_pm_check",
                               lambda conn, project: seen.append(project)):
            needs_pm.pm_checked(self.conn, "p", {"count": 0})
        self.assertEqual(seen, ["p"])
        self.assertFalse(hasattr(request_waiting, "record_pm_check"))
        with open(needs_pm.__file__, encoding="utf-8") as f:
            self.assertNotIn("record_pm_check", f.read())


class SprintDeleteTest(_DB):
    def ctx(self):
        c = mock.Mock(conn=self.conn, project="p")
        c.require_project = lambda: None
        return c

    def planned_goal(self, sprint):
        db.add_sprint(self.conn, "p", sprint)
        it = rm.add_item(self.conn, "p", "Phones", goal="Every view at 390 px.", by=rm.OWNER)
        rm.approve(self.conn, "p", [it["id"]], by=rm.YOU)
        rm.mark_planned(self.conn, "p", it["id"], sprint, by=rm.PM)
        self.assertIsNone(rm.get_item(self.conn, "p", it["id"])["pm_waiting"])
        return it["id"]

    def delete_as(self, who, sprint):
        args = argparse.Namespace(name=sprint, force=False)
        with mock.patch.object(needs_pm, "for_pm", lambda conn, project, environ=None: who):
            return sprint_delete_cli.cmd_delete(self.ctx(), args)

    def test_the_user_at_a_terminal_wakes_the_pm(self):
        iid = self.planned_goal("Phones")
        self.delete_as("user", "Phones")
        item = rm.get_item(self.conn, "p", iid)
        self.assertEqual(item["state"], "approved")
        self.assertIsNotNone(item["pm_waiting"])

    def test_the_pm_deleting_its_own_sprint_does_not(self):
        iid = self.planned_goal("Phones")
        self.delete_as("pm", "Phones")
        item = rm.get_item(self.conn, "p", iid)
        self.assertEqual(item["state"], "approved")
        self.assertIsNone(item["pm_waiting"])

    def test_refusal_names_the_ways_out(self):
        db.add_sprint(self.conn, "p", "Full")
        db.add_task(self.conn, "p", "t1", "A task", sprint="Full")
        with self.assertRaises(ValueError) as e:
            sprint_delete.delete_sprint(self.conn, "p", "Full")
        msg = str(e.exception)
        self.assertIn("it has 1 task (archived ones count); move them out first", msg)
        self.assertIn("pm task update SLUG --sprint OTHER", msg)
        self.assertIn("pm task drop SLUG", msg)


if __name__ == "__main__":
    unittest.main()
