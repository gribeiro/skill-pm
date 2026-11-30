"""The /squads overview shows escalations (blocked tasks owned by pm)."""
import os
import re
import unittest

from pmtool import server


from tests import board_files  # noqa: E402


def _read(name):
    with open(os.path.join(server.STATIC_DIR, name), encoding="utf-8") as f:
        return f.read()


class TestSquadsEscalationsMarkup(unittest.TestCase):
    def setUp(self):
        self.js = _read("squads.js")
        self.css = board_files.css()  # every stylesheet, in cascade order

    def test_reads_the_api_fields(self):
        self.assertIn("r.escalations", self.js)
        self.assertIn("r.needs_you", self.js)

    def test_count_in_the_meta_line(self):
        # The squads-list-rows design (docs/design/squads.md section 14):
        # "1 task waits on the PM" / "2 tasks wait on the PM" in the row's
        # meta line, next to "1 task needs you", not a list; no dotted
        # "Escalations · ...".
        self.assertIn('plural(esc, "task waits", "tasks wait") + " on the PM"', self.js)
        self.assertIn('plural(r.needs_you, "task needs you", "tasks need you")', self.js)
        self.assertNotIn(" · ", self.js)
        self.assertNotIn("Waiting on the supervisor PM", self.js)
        # Task titles in a row's sentence open the task's sheet.
        self.assertIn("openDetail(task.id)", self.js)

    def test_class_names_are_styled(self):
        self.assertIn('"sq-esc"', self.js)
        self.assertRegex(self.css, r"\.sq-esc\b")

    def test_uses_tokens_not_literal_colours(self):
        rules = [l for l in self.css.splitlines()
                 if "escalat" in l and "{" in l]
        self.assertTrue(rules)
        for rule in rules:
            self.assertNotRegex(rule, r"#[0-9a-fA-F]{3,8}\b|rgb\(", rule)


if __name__ == "__main__":
    unittest.main()
