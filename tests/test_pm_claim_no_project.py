"""``pm pm claim`` in a repo whose project doesn't exist yet answers
``{won: null, how: "no-project"}`` with exit 0, so the skill's orient step
reads it like any other answer (docs/hosts.md)."""

import json
import os
import unittest

from pmtool import db
from tests.test_hosts import Base


class ClaimBeforeProject(Base):
    def test_no_project_is_not_an_error(self):
        for who in ("pm", "codex", "agy", "lead"):
            rc, out, err = self.run_as(who, "-p", "fresh", "pm", "claim",
                                       "--json")
            self.assertEqual(rc, 0, err)
            data = json.loads(out)
            self.assertEqual((data["won"], data["how"], data["project"]),
                             (None, "no-project", "fresh"))
        rc, out, err = self.run_as("pm", "-p", "fresh", "pm", "claim")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), "no project fresh yet: nothing to "
                         "claim; claim again after `pm project set`")
        # Nothing was created or recorded.
        self.assertIsNone(db.get_project(self.conn, "fresh"))
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.events(), [])

    def test_then_the_claim_after_project_set_wins(self):
        rc, _, err = self.run_as("pm", "-p", "fresh", "project", "set",
                                 "--goal", "g")
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_as("pm", "-p", "fresh", "pm", "claim",
                                   "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["won"], True)

    def test_the_user_is_unchanged(self):
        # The user never claims: an unknown project is still an error.
        rc, _, err = self.run_as("user", "-p", "fresh", "pm", "claim")
        self.assertEqual(rc, 2)
        self.assertIn("unknown project", err)

    def test_skill_orient_step_has_no_special_case(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "skills", "pm", "SKILL.md"),
                  encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn('Exit 2 with "unknown project"', text)
        self.assertIn('"no-project"', text)


if __name__ == "__main__":
    unittest.main()
