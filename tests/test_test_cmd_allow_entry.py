"""No agent's allow list holds a Bash entry for the project's test
command (test-cmd-allow-entry-no-wildcard).

The lead's and a ``pm worker launch`` worker's ``--allowedTools`` held
``Bash(<test_cmd>*)``; its trailing ``*`` matches any text after the
command, so ``make test`` also allowed ``make test-other`` or
``make test FOO=x``. The squad type's check lost its entry for that
reason; the test command now has none either, whatever the host's exact
pattern rules are, and agents run the tests with ``pm test <worktree>``
(allowed by ``Bash(pm *)``). Checked with ``--dry-run`` against a fake
binary: nothing starts. The texts that tell an agent how to run the
tests say the same.
"""

import os
import re
import unittest

from tests.test_squad_runtime import SquadRuntimeCase
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMD = "make test"


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def bash_entries(allowed):
    return [a for a in allowed if a.startswith("Bash(")]


class LeadAllowListTest(SquadRuntimeCase):
    def test_no_entry_for_the_test_command(self):
        self.ok(*self.P, "project", "set", "--test-cmd", CMD)
        for trust, bash in (("broad", ["Bash(git *)", "Bash(python3 *)",
                                       "Bash(pm *)"]),
                            ("tight", ["Bash(git *)", "Bash(pm *)"])):
            with self.subTest(trust=trust):
                argv = self.pj("squad", "launch", "api", "--dry-run",
                               "--trust", trust)["argv"]
                self.assertEqual(bash_entries(self.allowed(argv)), bash)
                text = self.pm("squad", "launch", "api", "--dry-run",
                               "--trust", trust)
                self.assertNotIn(CMD, text.split("--allowedTools")[1])
        self.assertEqual(self.pj("squad", "show", "api")["status"], "idle")
        self.assertFalse(os.path.exists(self.record))


class WorkerAllowListTest(WorkerCase):
    def test_no_entry_for_the_test_command(self):
        self.pm("project", "set", "--test-cmd", CMD)
        d = self.pj("worker", "launch", "t1", "--model", "opus", "--runner",
                    "claude", "--brief", self.brief, "--dry-run")
        allowed = d["argv"][d["argv"].index("--allowedTools") + 1:]
        self.assertEqual(bash_entries(allowed), ["Bash(git *)", "Bash(pm *)"])
        self.assertEqual(self.pj("worker", "ps")["workers"], [])


class NoTestCommandPattern(unittest.TestCase):
    def test_pmtool_builds_no_command_prefix_entry(self):
        # A "Bash(%s*)"-style entry built from a stored command.
        for base, dirs, files in os.walk(os.path.join(ROOT, "pmtool")):
            dirs[:] = [d for d in dirs if d not in ("static", "__pycache__")]
            for fn in files:
                if fn.endswith(".py"):
                    src = read(base, fn)
                    self.assertFalse(re.search(r'"Bash\(%s\*\)"', src),
                                     os.path.join(base, fn))


class TestsRunThroughPmTest(unittest.TestCase):
    """Every text telling an agent how to run the tests says pm test, and
    none says the test command is pre-approved."""

    def test_the_skill(self):
        skill = read("skills", "pm", "SKILL.md")
        for line in skill.splitlines():
            if "pre-approves" in line:
                self.assertIn("never the project's `test_cmd`", line)
            if line.startswith("- **Headless limits:**"):
                self.assertNotIn("`pm`, `test_cmd`", line)
                self.assertIn("`pm test <worktree>`", line)
        self.assertNotIn("resolve, run `test_cmd`", skill)
        self.assertIn("Before finishing, run `pm test <your worktree>`",
                      skill)
        self.assertIn("Workers run the tests with `pm test <worktree>`",
                      skill)

    def test_the_squad_types_and_docs(self):
        self.assertIn("`pm test <worktree>`",
                      read("pmtool", "templates", "squads", "build.md"))
        self.assertIn("`pm test <worktree>`",
                      read("pmtool", "templates", "qa_checklist.md"))
        for path in (("README_AGENTS.md",), ("docs", "squad-types.md")):
            text = read(*path)
            self.assertNotIn("still has its `Bash(<test_cmd>*)` entry", text)
            self.assertNotIn("'Bash(<test_cmd>*)' Read", text)
            self.assertNotIn("`Bash(<test_cmd>*)` if the project", text)
