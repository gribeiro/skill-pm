"""needs-you-count-follows-owner-rule: the Needs you list and every count
follow db.needs_you, which counts a task in review only when it is owned by
you. Before, the list asked only those ("Merge this?") while pm status, the
board's badge and the squads' counts still counted every task in review.
The rule table and its JS mirror are in tests/test_needs_rule.py."""
import unittest

from pmtool import db, needs_ask as na
from tests.changelog_entry import entry
from tests.test_cli import CLITestCase


class TestOneRuleForTheListAndTheCount(CLITestCase):
    def test_status_counts_what_the_list_asks(self):
        for slug, owner in (("p", "pm"), ("w", "worker"), ("y", "you")):
            self.ok("-p", "demo", "task", "add", slug, slug.upper())
            self.ok("-p", "demo", "task", "move", slug, "review", "--owner", owner)
        d = self.j("-p", "demo", "status")
        self.assertEqual([t["slug"] for t in d["needs_you"]], ["y"])
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        items = na.items(conn, "demo")["items"]
        self.assertEqual([i["task"]["slug"] for i in items if i["task"]], ["y"])
        al = self.j("status", "--all")
        self.assertEqual([t["slug"] for t in al["needs_you"]], ["y"])
        self.assertEqual(al["projects"][0]["needs_you"], 1)

    def test_no_second_copy_of_the_rule(self):
        self.assertFalse(hasattr(na, "asks_you"))

    def test_changelog_fragment(self):
        self.assertIn("owned by you", entry("needs-you-count-follows-owner-rule"))


if __name__ == "__main__":
    unittest.main()
