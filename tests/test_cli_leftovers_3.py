"""Small CLI fixes from Sprint 9 triage (cli-leftovers-3)."""
import unittest

from pmtool import db
from tests.test_cli import CLITestCase
from tests.test_task_auto_archive import backdate, days_ago

P = ("-p", "demo")


class ParentReadyToCloseTest(CLITestCase):
    def seed(self):
        self.ok(*P, "task", "add", "feat", "Feature")
        self.ok(*P, "task", "add", "a", "Part A", "--parent", "feat")
        self.ok(*P, "task", "add", "other", "Other")
        self.ok(*P, "task", "move", "a", "done")

    def test_status_all_lists_ready_to_close(self):
        self.seed()
        d = self.j("status", "--all")
        demo = [p for p in d["projects"] if p["name"] == "demo"][0]
        self.assertEqual(demo["ready_to_close"], ["feat"])
        self.assertIn("demo: ", self.ok("status", "--all"))
        self.assertIn("; ready to close: feat", self.ok("status", "--all"))

    def test_status_squads_lists_ready_to_close(self):
        self.seed()
        self.ok(*P, "squad", "add", "api")
        self.ok(*P, "squad", "assign", "feat", "api")
        rows = {r["name"]: r for r in self.j(*P, "status", "--squads")["squads"]}
        self.assertEqual(rows["api"]["ready_to_close"], ["feat"])
        self.assertEqual(rows["(supervisor)"]["ready_to_close"], [])
        out = self.ok(*P, "status", "--squads")
        api = [l for l in out.splitlines() if l.strip().startswith("api")][0]
        self.assertIn("ready to close: feat", api)

    def test_next_does_not_offer_a_parent_whose_subtasks_are_done(self):
        self.seed()
        d = self.j(*P, "next")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["other"])
        self.assertEqual(d["ready_to_close"], ["feat"])
        self.assertIn("ready to close (all sub-tasks done): feat",
                      self.ok(*P, "next"))
        # Still closable by hand, and then nothing is left to close.
        self.ok(*P, "task", "move", "feat", "done")
        self.assertEqual(self.j(*P, "next")["ready_to_close"], [])


class StatusAllArchivedTest(CLITestCase):
    def test_all_leaves_archived_out_like_plain_status(self):
        self.ok(*P, "task", "add", "old", "Old")
        self.ok(*P, "task", "add", "new", "New")
        self.ok(*P, "task", "add", "open", "Open")
        self.ok(*P, "task", "move", "old", "done")
        self.ok(*P, "task", "move", "new", "done")
        conn = db.connect(self.dbfile)
        backdate(conn, "demo", "old", days_ago(30))
        conn.close()
        plain = self.j(*P, "status")
        d = self.j("status", "--all")
        demo = [p for p in d["projects"] if p["name"] == "demo"][0]
        self.assertEqual(demo["counts"]["done"], plain["counts"]["done"])
        self.assertEqual(demo["counts"]["done"], 1)
        self.assertEqual((demo["archived"], d["archived"]), (1, 1))
        self.assertEqual(d["totals"]["done"], 1)
        self.assertIn("Archived: 1 done task left out (pm status --all "
                      "--archived counts them)", self.ok("status", "--all"))
        d = self.j("status", "--all", "--archived")
        self.assertEqual(d["totals"]["done"], 2)
        self.assertNotIn("Archived:", self.ok("status", "--all", "--archived"))


if __name__ == "__main__":
    unittest.main()
