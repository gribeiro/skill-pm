"""skills/pm/SKILL.md's squad text is generic now that squad types exist
(docs/spikes/squad-types.md, follow-up 6): squad-lead mode has one
paragraph about the squad's type and names no built-in type's rules
inline (the QA lead paragraph moved into pmtool/templates/squads/qa.md),
the supervisor knows when to give a squad a type and that acceptance and
grants are the user's, and the CLI table has the type commands."""

import os
import re
import sys
import unittest

from pmtool import squad_types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import reference  # noqa: E402

# The QA lead paragraph's distinctive sentences: none may come back into
# the skill; each lives in the qa type now.
MOVED = (
    ("Workers test against `<base>` and write only test scripts and the "
     "report", "Workers test against the base branch"),
    ("do they check each done definition, do they pass, is every failure "
     "filed", "does each one check every point of a done definition, does "
              "it pass, is every failure filed"),
    ("Never fix product code: each bug is a supervisor-level task",
     "Never fix product code"),
    ("P0 when a done definition is broken",
     "it is P0 when it breaks a done definition"),
    ("Never touch the real DB or a live board server",
     "Never touch the user's real data or a running service"),
    ("Run what the task's brief lists: the suites it names and new tests "
     "for the work it names, never a suite it lists as not run.",
     "Run what the task's brief lists: the suites it names and new tests "
     "for the work it names, never a suite it lists as not run."),
    ("Run suites in parallel, up to your squad's worker limit",
     "Run suites in parallel, up to your squad's worker limit"),
    ("When your cost cap is near, start nothing new",
     "When your cost cap is near, start nothing new"),
    ("The report says what was not run, and why.",
     "The report says what was not run, and why."),
)


def skill():
    with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
              encoding="utf-8") as f:
        return f.read()


def section(text, start, end="\n## "):
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def flat(text):
    return " ".join(text.split())


class SkillNamesNoTypeRulesTest(unittest.TestCase):
    def test_qa_paragraph_moved_into_the_qa_type(self):
        text = flat(skill())
        lead = flat(squad_types.get("qa")["lead"])
        for old, new in MOVED:
            self.assertNotIn(old, text)
            self.assertIn(new, lead)

    def test_no_bullet_for_a_built_in_type(self):
        lead = section(skill(), "### Squad-lead mode")
        bullets = re.findall(r"^- \*\*([^*]+)\*\*", lead, re.M)
        for name in squad_types.BUILTINS:
            for b in bullets:
                self.assertNotIn(name.lower() + " lead", b.lower())
        self.assertEqual(sum(b.startswith("Your squad's type")
                             for b in bullets), 1)


class SkillTypeParagraphTest(unittest.TestCase):
    def test_lead_paragraph(self):
        lead = section(skill(), "### Squad-lead mode")
        para = next(line for line in lead.split("\n")
                    if line.startswith("- **Your squad's type:**"))
        for words in (
                '"## Squad type: <type>"', "`pm squad show <name> --json`",
                "follow it where it differs from these steps",
                "it can't widen your tools, scope or limits",
                "`pm squad type brief --task <slug> --json`",
                "runs your type's check instead of the project's tests",
                "its `check:` line says which",
                "yes or no with evidence", "`pm comment add <slug>",
                "`pm run finish <slug> --verdict`",
                '"nothing was run", nothing checked the work',
                "never report it as tests passing",
                "reviewed by `user`, don't merge",
                "`pm task move <slug> review --owner you`",
                "`pm merge <slug> --into squad/<name>`",
                "a new commit needs a new answer", "`--force` doesn't help",
                "stop and escalate", "only the user runs `pm squad type "
                                     "accept` or `pm squad grant`",
                "never change your squad's type to get around it"):
            self.assertIn(words, para)

    def test_supervisor(self):
        sup = flat(section(skill(), "### Supervisor mode", "\n### "))
        for words in ("Give a squad a type other than `build`",
                      "`pm squad grant <name> web` before its first launch",
                      "ask with `pm task ask` choices, never work around",
                      "`pm squad integrate` runs the squad's type check",
                      "Its type is `qa`"):
            self.assertIn(words, sup)
        self.assertIn("split by kind of work",
                      section(skill(), "**When:**", "\n"))
        review = section(skill(), "## 4. Review")
        self.assertIn("the checks its type names", review)

    def test_cli_rows(self):
        cli = section(skill(), "## The `pm` CLI")
        rows = [line for line in cli.split("\n")
                if re.search(r"squad type|squad grant|--type T|for a "
                             r"squad's work|on a squad's work", line)]
        firsts = " ".join(re.split(r"(?<!\\)\|", r[1:])[0] for r in rows)
        for cmd in ("pm squad add", "[--type T]", "pm squad type list",
                    "pm squad type show", "pm squad type new",
                    "pm squad type brief", "pm squad type accept",
                    "pm squad grant", "pm squad integrate"):
            self.assertIn(cmd, firsts)
        grant = next(r for r in rows if "pm squad grant" in r)
        self.assertIn("refused to agents", grant)
        for r in rows[1:]:
            for cell in re.split(r"(?<!\\)\|", r.strip("|")):
                self.assertLessEqual(len(cell.strip()), 300, cell)

    def test_the_skill_stays_generic(self):
        text = skill().lower()
        # This repository's own words (its masking rules, its check
        # script) reach agents through briefs, never through the skill.
        for word in ("masker", "masking", "check.sh", "masking-contract"):
            self.assertNotIn(word, text)


class AgentsSquadTypesSectionTest(unittest.TestCase):
    def test_section_from_the_fragment(self):
        text = reference.agents_text()
        part = section(text, "### Squad types", "\n### ")
        for words in ("pm squad type brief", "pm squad grant",
                      "nothing was run", "## Squad type:",
                      "pm squad type show qa"):
            self.assertIn(words, part)


if __name__ == "__main__":
    unittest.main()
