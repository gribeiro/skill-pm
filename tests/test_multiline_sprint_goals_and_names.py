"""multiline-sprint-goals-and-names: a sprint is one line of pm sprint
list / show and pm status whatever its stored goal and name hold, and a
new name with ESC or a bidi control is refused, a new goal put on one line
(pmtool/sprint_text.py, db.add_sprint)."""
import unittest

from pmtool import cli, db, sprint_text
from tests.changelog_entry import entry
from tests.test_cli import CLITestCase

ESC = "\x1b[31m"
RLO = "‮"
GOAL = "Ship the calendar\nNo milestone: fake line\n  and more"


class TestSprintText(unittest.TestCase):
    def test_one_line(self):
        self.assertEqual(sprint_text.one_line(GOAL),
                         "Ship the calendar No milestone: fake line and more")
        self.assertEqual(sprint_text.one_line("a" + ESC + "b" + RLO + "c"), "a[31mbc")
        # An emoji's zero-width joiner is not a bidi control: it stays.
        self.assertEqual(sprint_text.one_line("team \U0001F469‍\U0001F4BB"),
                         "team \U0001F469‍\U0001F4BB")

    def test_has_unsafe(self):
        self.assertTrue(sprint_text.has_unsafe("S" + ESC))
        self.assertTrue(sprint_text.has_unsafe("S" + RLO + "1"))
        self.assertFalse(sprint_text.has_unsafe("Sprint 3 été"))

    def test_agent_reader_still_gets_quotes(self):
        line = cli._fmt_sprint_head({"name": "S" + RLO + "1", "status": "planned",
                                     "goal": GOAL}, user=False)
        self.assertEqual(len(line.splitlines()), 1)
        self.assertNotIn(RLO, line)


class TestStoredValues(CLITestCase):
    """Sprints already in a database with a multi-line goal and odd
    characters in a name (written before the door checked them)."""

    def setUp(self):
        super().setUp()
        P = ("-p", "demo")
        self.ok(*P, "milestone", "add", "M1")
        self.ok(*P, "sprint", "add", "S1", "--milestone", "M1", "--goal", "first")
        self.ok(*P, "sprint", "add", "S2", "--goal", "second")
        self.ok(*P, "sprint", "add", "S3")
        conn = db.connect(self.dbfile)
        with conn:
            conn.execute("UPDATE sprints SET goal = ? WHERE name = 'S1'", (GOAL,))
            conn.execute("UPDATE sprints SET goal = ?, name = ? WHERE name = 'S2'",
                         ("two\nlines", "S2" + ESC + RLO))
        conn.close()

    def test_sprint_list_one_line_per_sprint(self):
        text = self.ok("-p", "demo", "sprint", "list")
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("Milestone "), lines)
        self.assertEqual(lines[1], "  S1 (planned): Ship the calendar No milestone: fake "
                                   "line and more  0 task(s), 0 done")
        self.assertEqual(lines[2], "No milestone:")
        self.assertTrue(lines[3].startswith("  S2[31m (planned): two lines"), lines)
        self.assertTrue(lines[4].startswith("  S3 (planned)"), lines)
        self.assertNotIn("\x1b", text)
        self.assertNotIn(RLO, text)

    def test_sprint_show_milestone_line_after_the_head(self):
        lines = self.ok("-p", "demo", "sprint", "show", "S1").splitlines()
        self.assertEqual(lines[0], "S1 (planned): Ship the calendar No milestone: fake line and more")
        self.assertTrue(lines[1].startswith("  milestone: "), lines)
        self.assertTrue(lines[2].startswith("  0 blocked"), lines)

    def test_status_head(self):
        self.ok("-p", "demo", "sprint", "start", "S1")
        lines = self.ok("-p", "demo", "status").splitlines()
        self.assertEqual(lines[0], "S1 (active): Ship the calendar No milestone: fake line and more")
        self.assertTrue(lines[1].startswith("Milestone "), lines)


class TestAtTheDoor(CLITestCase):
    def test_name_with_esc_or_bidi_refused(self):
        for bad in ("S" + ESC, "Sprint " + RLO + "9"):
            with self.subTest(name=bad):
                out = "".join(self.pm_fail("-p", "demo", "sprint", "add", bad))
                self.assertIn(sprint_text.NAME_REFUSAL, out)
                self.assertNotIn("\x1b", out)
                self.assertNotIn(RLO, out)
        self.assertEqual(self.j("-p", "demo", "sprint", "list")["sprints"], [])

    def test_goal_put_on_one_line_and_said(self):
        text = self.ok("-p", "demo", "sprint", "add", "S1", "--goal", "a\nb" + RLO)
        self.assertIn("The goal was put on one line", text)
        self.assertEqual(self.j("-p", "demo", "sprint", "show", "S1")["goal"], "a b")
        plain = self.ok("-p", "demo", "sprint", "add", "S2", "--goal", "one line")
        self.assertNotIn("one line (", plain)

    def test_changelog_fragment(self):
        self.assertIn("one line", entry("multiline-sprint-goals-and-names"))


if __name__ == "__main__":
    unittest.main()
