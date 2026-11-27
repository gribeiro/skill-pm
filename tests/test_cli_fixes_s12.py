"""Fixes of QA's Sprint 12 pass (cli-fixes-s12): ``pm request list`` lists
every request (``--limit N`` says how many it left out), ``pm request
close``'s rows in the Activity feed and the Inbox, the README's API table
against the route registry, and one rule for reopened duplicates in every
counter.
"""
import unittest

from tests.test_request_assistant import CLICase


class RequestListShowsThemAll(CLICase):
    def add_many(self, n):
        for i in range(n):
            self.add("Request %d" % i, "--no-assistant")

    def test_every_request_by_default(self):
        self.add_many(52)
        out = self.pj("request", "list")
        self.assertEqual(len(out["requests"]), 52)
        self.assertEqual(out["more"], 0)
        ids = [r["id"] for r in out["requests"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        text = self.ok(*self.P, "request", "list")
        self.assertEqual(text.count("Request "), 52)
        self.assertNotIn("not listed", text)

    def test_limit_says_how_many_more(self):
        self.add_many(5)
        out = self.pj("request", "list", "--limit", "2")
        self.assertEqual([r["id"] for r in out["requests"]], [5, 4])
        self.assertEqual(out["more"], 3)
        text = self.ok(*self.P, "request", "list", "--limit", "2")
        self.assertIn("3 older requests not listed: raise --limit (now 2) "
                      "or drop it to list them all.", text)
        one = self.ok(*self.P, "request", "list", "--limit", "4")
        self.assertIn("1 older request not listed", one)
        self.assertEqual(self.pj("request", "list", "--limit", "5")["more"],
                         0)
        # --status counts only that status.
        out = self.pj("request", "list", "--status", "new", "--limit", "1")
        self.assertEqual(out["more"], 4)

    def test_bad_limit(self):
        for argv in (("--limit", "0"), ("--open", "--limit", "3")):
            rc, _, err = self.run_pm(*self.P, "request", "list", *argv)
            self.assertNotEqual(rc, 0, argv)
            self.assertIn("--limit", err)


if __name__ == "__main__":
    unittest.main()
