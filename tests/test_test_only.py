"""``pm test --only NAME``: some of the project's tests, never a command
(ps-rule-leftovers; pmtool/test_only.py, scripts/check.sh).

The names are checked, reach the stored command only in $PM_TEST_ONLY
(never in its text), and only for a project that says its command reads
it. An inherited $PM_TEST_ONLY never narrows a run that didn't ask.
"""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from pmtool import db, gitops, prefs, test_only
from tests.test_cli import CLITestCase, git

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check.sh"

# Writes what it got in $PM_TEST_ONLY (or "-" for none) to $OUT_FILE.
CMD = 'printf "%s" "${PM_TEST_ONLY--}" > "$OUT_FILE"; echo ran'

BAD = ["a;touch x", "$(id)", "`id`", "-h", "--qa", "../etc", "a/../b",
       "/abs/test_x.py", ".hidden", "a b", "a*", "a|b", "a>b", "a&b",
       "a\nb", "a'b", 'a"b', "a\\b", "", "x" * 201, "tést", "a//b"]
GOOD = ["test_cli", "test_cli.CLITest.test_version", "tests/test_cli.py",
        "tests/qa/test_cli_s19.py", "tests.qa.test_cli_s19", "_x9"]


class NameCheck(unittest.TestCase):
    def test_good_names(self):
        self.assertEqual(test_only.check(GOOD), GOOD)
        self.assertEqual(test_only.check(["a", "a"]), ["a"])

    def test_bad_names(self):
        for n in BAD:
            with self.assertRaises(ValueError, msg=repr(n)) as e:
                test_only.check([n])
            self.assertIn("--only takes a test module", str(e.exception))
        with self.assertRaises(ValueError):
            test_only.check(["t%d" % i for i in range(test_only.MAX_NAMES + 1)])

    def test_env_never_inherits_it(self):
        base = {"PATH": "/bin", test_only.ENV: "test_one"}
        self.assertEqual(test_only.env(base=base), {"PATH": "/bin"})
        self.assertEqual(test_only.env(["a", "b.C"], base=base),
                         {"PATH": "/bin", test_only.ENV: "a b.C"})
        with self.assertRaises(ValueError):
            test_only.env(["a;b"], base=base)


class PmTestOnly(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.out = os.path.join(self.tmp, "only.txt")
        env = mock.patch.dict(os.environ, {"OUT_FILE": self.out})
        env.start()
        self.addCleanup(env.stop)
        self.ok("--repo", self.repo, "project", "set", "--base", "main",
                "--test-cmd", CMD)
        self.wt = os.path.join(self.tmp, "wt-a")
        git(self.repo, "worktree", "add", "-q", self.wt, "-b", "pm/a", "main")

    def got(self):
        with open(self.out) as f:
            return f.read()

    def allow(self):
        c = db.connect()
        self.addCleanup(c.close)
        prefs.set_pref(c, "project", test_only.PREF, True, "proj")

    def test_refused_until_the_project_says_its_command_reads_it(self):
        _, err = self.pm_fail("--repo", self.repo, "test", self.wt,
                              "--only", "test_cli")
        self.assertIn("project 'proj''s test command does not say it takes a "
                      "list of tests", err)
        self.assertIn("pm prefs set test.only true", err)
        self.assertFalse(os.path.exists(self.out))   # nothing ran

    def test_names_reach_the_command_in_the_environment_only(self):
        self.allow()
        d = self.j("--repo", self.repo, "test", self.wt, "--only", "test_cli",
                   "--only", "tests/test_x.py")
        self.assertEqual(self.got(), "test_cli tests/test_x.py")
        self.assertEqual(d["only"], ["test_cli", "tests/test_x.py"])
        self.assertEqual(d["test_cmd"], CMD)          # the stored text, as is
        self.assertEqual(d["returncode"], 0)
        out = self.ok("--repo", self.repo, "test", self.wt, "--only", "t1")
        self.assertIn("only: t1 (in $PM_TEST_ONLY)", out)

    def test_bad_names_run_nothing(self):
        self.allow()
        marker = os.path.join(self.tmp, "pwned")
        for n in ("x;touch %s" % marker, "$(touch %s)" % marker, "-h",
                  "../x"):
            _, err = self.pm_fail("--repo", self.repo, "test", self.wt,
                                  "--only=" + n)
            self.assertIn("--only takes a test module", err)
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(self.out))

    def test_an_inherited_value_never_narrows_a_run(self):
        self.allow()
        with mock.patch.dict(os.environ, {test_only.ENV: "test_one"}):
            d = self.j("--repo", self.repo, "test", self.wt)
            self.assertEqual(self.got(), "-")
            self.assertNotIn("only", d)
            # pm review / pm merge run the command the same way.
            r = gitops._run_cmd(self.wt, CMD, 60)
            self.assertEqual((r["returncode"], self.got()), (0, "-"))


class CheckShNames(unittest.TestCase):
    """scripts/check.sh checks every name again and runs only those."""

    def run_check(self, value, timeout=120):
        env = dict(os.environ, PM_TEST_ONLY=value, CHECK_JOBS="1")
        env.pop("CHECK_VERBOSE", None)
        return subprocess.run(["bash", str(CHECK)], cwd="/", env=env,
                              capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL)

    def test_bad_names_stop_it_at_once(self):
        for v in ("a;id", "$(id)", "-h", "../x", "a*", "a\nb", "`id`"):
            p = self.run_check(v, timeout=60)
            self.assertEqual(p.returncode, 2, (v, p.stdout, p.stderr))
            self.assertIn("PM_TEST_ONLY", p.stderr)
            self.assertNotIn("ok  compile", p.stdout)

    def test_runs_only_the_named_test(self):
        p = self.run_check("test_test_only.CheckShNames.test_named_target",
                           timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("check.sh: only test_test_only.CheckShNames."
                      "test_named_target (PM_TEST_ONLY): compile, then those "
                      "tests", p.stdout)
        self.assertIn("Ran 1 tests in ", p.stdout)
        self.assertNotIn("ok  smoke", p.stdout)

    def test_named_target(self):
        """What test_runs_only_the_named_test runs: nothing to it."""


if __name__ == "__main__":
    unittest.main()
