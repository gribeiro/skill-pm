"""``pm test [PATH]``: run the project's test_cmd in a work tree."""

import json
import os

from tests.test_cli import CLITestCase, git

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Writes its cwd to $PM_TEST_OUT (absolute), then exits with $PM_TEST_RC.
CWD_CMD = 'pwd -P > "$PM_TEST_OUT"; echo ran-tests; exit "${PM_TEST_RC:-0}"'


class PmTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.out = os.path.join(self.tmp, "cwd.txt")
        os.environ["PM_TEST_OUT"] = self.out
        os.environ.pop("PM_TEST_RC", None)
        self.addCleanup(os.environ.pop, "PM_TEST_RC", None)
        self.ok("--repo", self.repo, "project", "set", "--base", "main",
                "--test-cmd", CWD_CMD)
        self.wt = os.path.join(self.tmp, "wt-a")
        git(self.repo, "worktree", "add", "-q", self.wt, "-b", "pm/a",
            "main")

    def ran_in(self):
        with open(self.out) as f:
            return os.path.realpath(f.read().strip())

    def events(self):
        return self.j("--repo", self.repo, "log", "--limit", "200")["events"]

    def test_runs_in_worktree_not_main_checkout(self):
        before = len(self.events())
        d = self.j("test", self.wt)
        self.assertEqual(self.ran_in(), os.path.realpath(self.wt))
        self.assertNotEqual(self.ran_in(), os.path.realpath(self.repo))
        self.assertEqual(d["project"], "proj")
        self.assertEqual(d["cwd"], os.path.realpath(self.wt))
        self.assertEqual(d["test_cmd"], CWD_CMD)
        self.assertEqual(d["returncode"], 0)
        self.assertIn("ran-tests", d["output"])
        self.assertIsInstance(d["seconds"], float)
        self.assertEqual(len(self.events()), before)  # read-only

    def test_from_main_checkout_cwd_with_worktree_path(self):
        # The lead's situation: cwd is the main checkout, PATH a worktree.
        os.chdir(self.repo)
        d = self.j("test", self.wt)
        self.assertEqual(d["project"], "proj")
        self.assertEqual(self.ran_in(), os.path.realpath(self.wt))

    def test_default_path_is_cwd_and_resolves_project_in_worktree(self):
        sub = os.path.join(self.wt, "sub")
        os.makedirs(sub)
        os.chdir(sub)
        d = self.j("test")
        self.assertEqual(d["project"], "proj")
        self.assertEqual(d["cwd"], os.path.realpath(sub))
        self.assertEqual(self.ran_in(), os.path.realpath(sub))

    def test_text_output_pass(self):
        rc, out, err = self.run_pm("test", self.wt)
        self.assertEqual(rc, 0, err)
        self.assertIn("$ " + CWD_CMD, out)
        self.assertIn(os.path.realpath(self.wt), out)
        self.assertIn("ran-tests", out)
        self.assertEqual(out.strip().splitlines()[-1], "PASS")

    def test_failing_tests_exit_1(self):
        os.environ["PM_TEST_RC"] = "3"
        rc, out, err = self.run_pm("--json", "test", self.wt)
        self.assertEqual(rc, 1, err)
        d = json.loads(out)
        self.assertEqual(d["returncode"], 3)
        rc, out, err = self.run_pm("test", self.wt)
        self.assertEqual(rc, 1)
        self.assertEqual(out.strip().splitlines()[-1], "FAIL (rc 3)")

    def test_timeout_is_a_failure(self):
        self.ok("--repo", self.repo, "project", "set",
                "--test-cmd", "sleep 5")
        rc, out, err = self.run_pm("--json", "test", self.wt,
                                   "--timeout", "0.3")
        self.assertEqual(rc, 1, err)
        d = json.loads(out)
        self.assertEqual(d["returncode"], -1)
        self.assertIn("timed out", d["output"])

    def test_no_test_cmd(self):
        self.ok("--repo", self.repo, "project", "set", "--test-cmd", "")
        out, err = self.pm_fail("--json", "test", self.wt)
        self.assertIn("no test_cmd", json.loads(out)["error"])

    def test_path_outside_any_repo(self):
        out, err = self.pm_fail("test", self.plain)
        self.assertIn("is not a git repository", err)
        self.assertIn("`pm project init-repo`", err)
        self.assertFalse(os.path.exists(self.out))

    def test_path_in_another_repo(self):
        other = self.make_repo("other")
        out, err = self.pm_fail("--repo", self.repo, "test", other)
        self.assertIn("not in a work tree of project 'proj'", err)
        self.assertFalse(os.path.exists(self.out))

    def test_missing_path(self):
        out, err = self.pm_fail("test", os.path.join(self.tmp, "nope"))
        self.assertIn("not a directory", err)

    def test_unknown_project(self):
        out, err = self.pm_fail("-p", "nope", "test", self.wt)
        self.assertIn("unknown project", err)


class SkillNamesPmTestTest(CLITestCase):
    def test_skill_and_readme_name_pm_test(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = f.read()
        self.assertIn("| `pm test [PATH]", skill)
        self.assertIn("run `pm test <your worktree>`", skill)
        self.assertNotIn("Run `<test_cmd>` before finishing", skill)
        lead = skill.split("### Squad-lead mode", 1)[1]
        for bullet in ("- **Workers:**", "- **Headless limits:**"):
            line = lead.split(bullet, 1)[1].split("\n", 1)[0]
            self.assertIn("pm test", line, bullet)
        with open(os.path.join(ROOT, "README_AGENTS.md")) as f:
            self.assertIn("| `pm test [PATH]", f.read())
