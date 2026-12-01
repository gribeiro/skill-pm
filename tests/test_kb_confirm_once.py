"""pm kb confirm records one observation once (task
qa-bug-kb-confirm-twice-adds-duplicate-outcome).

The same confirm run twice (a retried script, a QA rerun: the same author,
status and observed text as the attempt's current outcome) adds nothing,
says it was already recorded and exits 0. Anything that differs is still
recorded as before.
"""

from pmtool import db, kb
from tests.test_kb import KBTestCase, as_user, clean_env


class ConfirmOnce(KBTestCase):

    def setUp(self):
        super().setUp()
        db.add_task(self.conn, "demo", "fix-lock", "fix-lock")
        self.pm("kb", "add", "lock", "Merge lock")
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-lock"):
            self.n = self.pj("kb", "attempt", "lock", "--change", "retry",
                             "--outcome", "worked", "--observed",
                             "20/20")["seq"]

    def confirm(self, *argv):
        with as_user():
            return self.run_pm("-p", "demo", "kb", "confirm", "lock",
                               str(self.n), *argv)

    def state(self):
        a = [x for x in kb.get_entry(self.conn, "demo", "lock")["attempts"]
             if x["seq"] == self.n][0]
        return (len(self.rows("kb_outcomes")),
                sum(1 for k, _d in self.events() if k == "kb_outcome"),
                [(o["status"], o["basis"]) for o in a["outcomes"]])

    def test_the_same_confirm_twice_adds_nothing(self):
        argv = ("--observed", "QA saw 20/20", "--author", "qa")
        rc, out, err = self.confirm(*argv)
        self.assertEqual(rc, 0, err)
        self.assertIn("confirms worked", out)
        once = self.state()
        self.assertEqual(once[2], [("worked", "claimed"),
                                   ("worked", "observed")])
        rc, out, err = self.confirm(*argv)
        self.assertEqual(rc, 0, err)
        self.assertIn("already recorded, nothing added", out)
        self.assertEqual(self.state(), once)
        with as_user():
            data = self.pj("kb", "confirm", "lock", str(self.n), *argv)
        self.assertTrue(data["already_recorded"])
        self.assertEqual(self.state(), once)

    def test_a_different_observation_is_still_recorded(self):
        self.confirm("--observed", "QA saw 20/20", "--author", "qa")
        for argv in (("--observed", "QA saw 40/40", "--author", "qa"),
                     ("--observed", "QA saw 40/40", "--author", "qa",
                      "--status", "failed"),
                     ("--observed", "QA saw 40/40")):     # author "you"
            with self.subTest(argv=argv):
                before = self.state()
                rc, out, err = self.confirm(*argv)
                self.assertEqual(rc, 0, err)
                self.assertNotIn("already recorded", out)
                self.assertEqual(self.state()[0], before[0] + 1)
        with as_user():
            data = self.pj("kb", "confirm", "lock", str(self.n),
                           "--observed", "QA saw 50/50", "--author", "qa")
        self.assertFalse(data["already_recorded"])

    def test_repeating_a_claim_is_still_refused(self):
        """The worker's own words again are another claim, not a repeat of
        an observation: refused as before, nothing written."""
        before = self.state()
        with clean_env(PM_AGENT="1", PM_WORKER_TASK="fix-lock"):
            rc, _out, err = self.run_pm("-p", "demo", "kb", "confirm", "lock",
                                        str(self.n), "--observed", "20/20")
        self.assertNotEqual(rc, 0)
        self.assertIn("would be another claim", err)
        self.assertEqual(self.state(), before)


if __name__ == "__main__":
    import unittest
    unittest.main()
