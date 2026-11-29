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
        self.assertIn("r.escalation_tasks", self.js)

    def test_count_list_and_summary(self):
        # Singular/plural label, the list's head naming who it waits on
        # (pass 2 copy sheet: "Waiting on the supervisor PM", no dotted
        # "Escalations · ..."), and the Squads page head's total.
        self.assertIn('"escalation"', self.js)
        self.assertIn('"escalations"', self.js)
        self.assertIn('"Waiting on the supervisor PM"', self.js)
        self.assertNotIn(" · ", self.js)
        self.assertRegex(self.js, r'plural\(esc, "escalation"\)')
        # "1 needs you", "2 need you" (not "1 need you").
        self.assertIn('needs + (needs === 1 ? " needs you" : " need you")',
                      self.js)
        # List items open the task's sheet like the running tasks do.
        self.assertIn("openDetail(task.id)", self.js)

    def test_class_names_are_styled(self):
        for cls in ("escalated", "squad-escalations"):
            self.assertIn('"' + cls + '"', self.js.replace(
                '"running squad-escalations"', '"squad-escalations"'))
            self.assertRegex(self.css, r"\." + re.escape(cls) + r"\b")

    def test_uses_tokens_not_literal_colours(self):
        rules = [l for l in self.css.splitlines()
                 if "escalat" in l and "{" in l]
        self.assertTrue(rules)
        for rule in rules:
            self.assertNotRegex(rule, r"#[0-9a-fA-F]{3,8}\b|rgb\(", rule)


if __name__ == "__main__":
    unittest.main()
