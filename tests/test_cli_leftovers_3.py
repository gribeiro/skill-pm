"""Small CLI fixes from Sprint 9 triage (cli-leftovers-3)."""
import unittest

from tests.test_cli import CLITestCase

P = ("-p", "demo")


class ParentReadyToCloseTest(CLITestCase):
    def seed(self):
        self.ok(*P, "task", "add", "feat", "Feature")
        self.ok(*P, "task", "add", "a", "Part A", "--parent", "feat")
        self.ok(*P, "task", "add", "other", "Other")
        self.ok(*P, "task", "move", "a", "done")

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


if __name__ == "__main__":
    unittest.main()
