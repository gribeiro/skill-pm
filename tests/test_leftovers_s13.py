"""Sprint 13 leftovers (leftovers-s13): small fixes, one test class each."""

from tests.test_qa import P, QATestCase


class QADeliveredUsesDuplicateRule(QATestCase):
    """qa.py's delivered list leaves out only a done duplicate
    (db.done_duplicate), so a reopened duplicate is listed."""

    def close_then_mark_duplicate(self):
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "task", "relate", "logout", "duplicate", "login")

    def test_done_duplicate_left_out(self):
        self.close_then_mark_duplicate()
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(q["delivered"], ["login"])

    def test_reopened_duplicate_listed(self):
        self.close_then_mark_duplicate()
        self.ok(*P, "task", "move", "logout", "backlog")
        q = self.pm_j("qa", "plan", "Sprint 1")
        self.assertEqual(sorted(q["delivered"]), ["login", "logout"])
