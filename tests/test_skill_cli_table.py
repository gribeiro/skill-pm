"""skills/pm/SKILL.md's CLI table is the PM's command reference: every
top-level ``pm`` subcommand must be named in one of its rows, or in the
explicit "Not for the PM" line under it, so a new command can't be left
out of the PM's view silently."""

import os
import re
import unittest

from pmtool import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "pm", "SKILL.md")


def skill_text():
    with open(SKILL, encoding="utf-8") as f:
        return f.read()


def cli_section(text):
    start = text.index("## The `pm` CLI")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def table_commands(section):
    """Top-level commands named in the first cell of the table's rows."""
    names = set()
    for line in section.splitlines():
        if not line.startswith("| `pm "):
            continue
        first = re.split(r"(?<!\\)\|", line[1:])[0]
        names.update(re.findall(r"`pm ([a-z][a-z-]*)", first))
    return names


def not_for_pm(section):
    m = re.search(r"^Not for the PM[^:]*:(.*)$", section, re.M)
    return set(re.findall(r"`pm ([a-z][a-z-]*)`", m.group(1))) if m else set()


def top_level_commands():
    parser = cli.build_parser()
    for action in parser._actions:
        if hasattr(action, "choices") and isinstance(action.choices, dict):
            return set(action.choices)
    raise AssertionError("no subcommands")


class SkillCliTableTest(unittest.TestCase):
    def setUp(self):
        self.section = cli_section(skill_text())

    def test_every_top_level_command_is_listed(self):
        listed = table_commands(self.section) | not_for_pm(self.section)
        missing = sorted(top_level_commands() - listed)
        self.assertEqual(missing, [], "add a row to SKILL.md's CLI table "
                         "or name it in its 'Not for the PM' line")

    def test_not_for_pm_names_real_commands_not_in_table(self):
        extra = not_for_pm(self.section)
        self.assertTrue(extra)
        self.assertEqual(sorted(extra - top_level_commands()), [])
        self.assertEqual(sorted(extra & table_commands(self.section)), [])

    def test_sprint_delete_and_request_rows(self):
        rows = [l for l in self.section.splitlines() if l.startswith("| `pm ")]
        firsts = " ".join(re.split(r"(?<!\\)\|", l[1:])[0] for l in rows)
        for cmd in ("pm sprint delete", "pm request list", "pm request show",
                    "pm request reply", "pm request ack", "pm request close",
                    "pm request add"):
            self.assertIn(cmd, firsts)

    def test_declined_goal_names_sprint_delete(self):
        text = skill_text()
        step = text[text.index("6. To decline it instead"):]
        step = step[:step.index("\n\n")]
        self.assertIn("pm sprint delete", step)


if __name__ == "__main__":
    unittest.main()
