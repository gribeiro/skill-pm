"""Squad type checks: the allow list and three leftovers (task
type-check-allow-list-and-leftovers; pmtool/squad_checks.py,
docs/squad-types.md, "What checks a squad's work").

- No agent gets a Bash entry for a type's check: not the lead (a
  ``Bash(CHECK*)`` entry let ``make test`` also allow ``make
  test-other``, and only in the lead's cwd, the wrong tree) and not a
  ``pm worker launch`` worker; both run it with ``pm test <worktree>``,
  allowed by ``Bash(pm *)``. The argv is checked with ``--dry-run`` and a
  stub binary named by ``PM_CLAUDE_BIN``: nothing starts.
- ``pm merge --prepare`` takes a squad task's command from
  ``squad_checks.plan``: a type with no check runs the project's command,
  and a type with nothing to run says so.
- ``pm test --task SLUG`` finds the squad from the task, for a PATH whose
  checkout doesn't say; PATH holding another squad's work is refused.
"""

import os
from unittest import mock

from tests.test_cli import git
from tests.test_squad_type_checks import ChecksCase


class TypeCheckAllowListTest(ChecksCase):
    def stub(self):
        stub = os.path.join(self.tmp, "claude")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(stub, 0o755)
        return stub

    def allowed(self, argv):
        """The ``--allowedTools`` entries of a ``claude`` argv."""
        at = argv.index("--allowedTools") + 1
        out = []
        for a in argv[at:]:
            if a.startswith("--"):
                break
            out.append(a)
        return out

    def lead_argv(self, squad="api"):
        return self.pmj("squad", "launch", squad, "--dry-run", "--goal",
                        "g")["argv"]

    def test_the_lead_gets_no_entry_for_the_check(self):
        with mock.patch.dict(os.environ, {"PM_CLAUDE_BIN": self.stub()}):
            before = self.lead_argv()
            self.use_type()
            after = self.lead_argv()
        self.assertEqual(self.allowed(after), self.allowed(before))
        self.assertFalse([a for a in self.allowed(after)
                          if "echo check" in a], self.allowed(after))
        self.assertIn("Bash(pm *)", self.allowed(after))
        # Nor for the project's test command (test-cmd-allow-entry-no-
        # wildcard): agents run both with pm test.
        self.assertNotIn("Bash(%s*)" % self.project_cmd, self.allowed(after))

    def test_a_worker_gets_no_entry_for_the_check(self):
        self.use_type()
        self.task("a", ["src/api/a.py"])
        brief = os.path.join(self.tmp, "brief.txt")
        with open(brief, "w") as f:
            f.write("Do a.\n")
        with mock.patch.dict(os.environ, {"PM_CLAUDE_BIN": self.stub()}):
            d = self.pmj("worker", "launch", "a", "--brief", brief,
                         "--model", "sonnet", "--runner", "claude",
                         "--dry-run")
        allowed = self.allowed(d["argv"])
        self.assertIn("Bash(pm *)", allowed)
        self.assertFalse([a for a in allowed if "echo check" in a], allowed)


class PrepareThroughThePlanTest(ChecksCase):
    def prepared(self, *slugs):
        return self.pmj("merge", "--prepare", *slugs)

    def test_a_type_with_no_check_runs_the_project_command(self):
        self.use_type(check=None)
        self.task("a", ["src/api/a.py"])
        d = self.prepared("a")
        row = d["tasks"][0]
        self.assertEqual(row["status"], "clean")
        self.assertEqual(self.ran(), ["project"])
        self.assertNotIn("check", row)  # as before: nothing new to say

    def test_nothing_to_run_says_so(self):
        self.pm("project", "set", "--test-cmd", "")
        self.pm("squad", "update", "api", "--type", "research")
        self.task("a", ["src/api/a.py"])
        d = self.prepared("a")
        row = d["tasks"][0]
        self.assertEqual((row["status"], row["check"]["source"],
                          row["check"]["ran"]), ("clean", "none", False))
        text = self.user("merge", "--prepare", "a")
        self.assertIn("check: nothing was run: type research of squad api",
                      text)
        self.assertEqual(self.ran(), [])

    def test_a_type_with_a_check_is_still_refused(self):
        self.use_type()
        self.task("a", ["src/api/a.py"])
        err = self.fails("merge", "--prepare", "a")
        self.assertIn("has its own check", err)
        self.assertEqual(self.ran(), [])


class PmTestTaskOptionTest(ChecksCase):
    def detached(self, slug):
        """A detached checkout of ``pm/<slug>``: its branch says nothing."""
        wt = os.path.join(self.tmp, "detached-" + slug)
        git(self.repo, "worktree", "add", "-q", "--detach", wt, "pm/" + slug)
        return wt

    def test_task_names_the_squad(self):
        self.use_type()
        self.task("a", ["src/api/a.py"])
        wt = self.detached("a")
        d = self.pmj("test", wt)
        self.assertEqual(self.ran(), ["project"])  # no branch: no squad
        self.assertNotIn("check", d)
        self.reset_log()
        d = self.pmj("test", wt, "--task", "a")
        self.assertEqual(self.ran(), ["check"])
        self.assertEqual((d["check"]["source"], d["check"]["squad"]),
                         ("type", "api"))

    def test_another_squads_checkout_is_refused(self):
        self.use_type()
        wt = self.task("a", ["src/api/a.py"])
        self.task("u", ["src/ui/u.py"], squad="ui")
        err = self.fails("test", wt, "--task", "u")
        self.assertIn("has the work of squad api checked out, and task u is in "
                      "squad ui", err)
        self.assertEqual(self.ran(), [])

    def test_unknown_task(self):
        wt = self.task("a", ["src/api/a.py"])
        err = self.fails("test", wt, "--task", "nope")
        self.assertIn("nope", err)
        self.assertEqual(self.ran(), [])
