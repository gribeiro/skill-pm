"""Git answers cached for one ``pm`` command (gitops.invocation_cache).

``pm status`` asked git three times for the project (top level, the
``pm.project`` config, the common git dir) and ``pm merge`` 22 times,
repeating the top level, the base branch and ``git version``; about
16,500 git processes per check run. Each command now asks once per
answer that can't change while it runs, and the next command asks again.
"""

import os
import subprocess
from unittest import mock

from pmtool import cli, gitops
from tests.test_cli import CLITestCase, commit, git


class Counted(CLITestCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        real = gitops._git_once

        def counted(repo, args, timeout):
            self.calls.append(list(args))
            return real(repo, args, timeout)
        p = mock.patch.object(gitops, "_git_once", counted)
        p.start()
        self.addCleanup(p.stop)

    def count(self, *argv):
        del self.calls[:]
        self.ok(*argv)
        return [" ".join(a) for a in self.calls]

    def repo_with_branch(self):
        repo = self.make_repo("demo")
        os.chdir(repo)
        self.ok("task", "add", "t1", "Task one")
        git(repo, "checkout", "-q", "-b", "pm/t1")
        commit(repo, "b.txt", "b\n")
        git(repo, "checkout", "-q", "main")
        self.ok("task", "move", "t1", "in_progress")
        self.ok("task", "move", "t1", "review")
        return repo


class OneCallForTheProject(Counted):
    def test_status_next_and_list_ask_git_once(self):
        self.repo_with_branch()
        for argv in (("status",), ("next",), ("task", "list")):
            with self.subTest(argv=argv):
                self.assertEqual(self.count(*argv), [
                    "rev-parse --show-toplevel --path-format=absolute "
                    "--git-common-dir"])

    def test_merge_asks_each_lasting_answer_once(self):
        self.repo_with_branch()
        calls = self.count("merge", "t1", "--no-tests")
        self.assertLessEqual(len(calls), 16, calls)
        for prefix in ("rev-parse --show-toplevel", "version",
                       "symbolic-ref --quiet refs/remotes/origin/HEAD"):
            with self.subTest(prefix=prefix):
                self.assertEqual(
                    len([c for c in calls if c.startswith(prefix)]), 1, calls)
        # Refs and worktrees are asked fresh: before and after the merge.
        self.assertEqual(calls.count("worktree list --porcelain"), 2, calls)

    def test_each_command_asks_again(self):
        repo = self.repo_with_branch()
        self.count("status")
        self.assertEqual(len(self.count("status")), 1)
        # pm.project set between two commands is seen by the second.
        git(repo, "config", "--local", "pm.project", "renamed")
        self.assertEqual(self.j("status")["project"], "renamed")
        git(repo, "config", "--local", "--unset", "pm.project")
        self.assertEqual(self.j("status")["project"], "demo")


class TheConfigFileDecides(Counted):
    def test_git_config_is_read_only_when_it_may_hold_the_value(self):
        repo = self.make_repo("demo")
        self.assertEqual(cli.detect_project(repo), "demo")
        self.assertNotIn(["config", "--local", "--get", "pm.project"],
                         self.calls)
        # `git config --local` doesn't follow includes: neither does this.
        inc = os.path.join(self.tmp, "inc.cfg")
        with open(inc, "w") as f:
            f.write("[pm]\n\tproject = Included\n")
        git(repo, "config", "--local", "include.path", inc)
        self.assertEqual(cli.detect_project(repo), "demo")
        git(repo, "config", "--local", "--unset", "include.path")
        # A [pm] section: git is asked.
        git(repo, "config", "--local", "pm.project", "Lower")
        del self.calls[:]
        self.assertEqual(cli.detect_project(repo), "lower")
        self.assertIn(["config", "--local", "--get", "pm.project"],
                      self.calls)
        git(repo, "config", "--local", "--remove-section", "pm")
        # A [PM] section in any case.
        git(repo, "config", "--local", "PM.Project", "Upper")
        self.assertEqual(cli.detect_project(repo), "upper")

    def test_a_linked_worktree_reads_the_main_config(self):
        repo = self.make_repo("demo")
        git(repo, "config", "--local", "pm.project", "shared")
        wt = os.path.join(self.tmp, "wt-elsewhere")
        git(repo, "worktree", "add", "-q", "-b", "pm/x", wt)
        self.assertEqual(cli.detect_project(wt), "shared")
        git(repo, "config", "--local", "--unset", "pm.project")
        self.assertEqual(cli.detect_project(wt), "demo")


class OnlyInsideACommand(Counted):
    def test_no_cache_outside_an_invocation(self):
        repo = self.make_repo("demo")
        for _ in range(2):
            gitops.repo_root(repo)
            gitops.default_branch(repo)
        self.assertEqual(len([c for c in self.calls
                              if c[:2] == ["rev-parse", "--show-toplevel"]]),
                         2)

    def test_inside_one_cache_and_out_again(self):
        repo = self.make_repo("demo")
        with gitops.invocation_cache():
            with gitops.invocation_cache():  # nested: shares the outer
                gitops.repo_root(repo)
            self.assertEqual(gitops.repo_root(repo), repo)
            self.assertEqual(gitops.default_branch(repo), "main")
            self.assertEqual(gitops.default_branch(repo), "main")
        self.assertEqual(len(self.calls), 3, self.calls)  # where + 2 refs
        gitops.repo_root(repo)
        self.assertEqual(len(self.calls), 4)

    def test_a_removed_worktree_is_asked_again(self):
        repo = self.make_repo("demo")
        wt = os.path.join(self.tmp, "wt")
        git(repo, "worktree", "add", "-q", "-b", "pm/x", wt)
        with gitops.invocation_cache():
            self.assertEqual(gitops.repo_root(wt), wt)
            git(repo, "worktree", "remove", "--force", wt)
            self.assertIsNone(gitops.repo_root(wt))

    def test_an_unborn_base_is_not_kept(self):
        path = os.path.join(self.tmp, "fresh")
        os.makedirs(path)
        subprocess.run(["git", "init", "-q", "-b", "trunk", path], check=True)
        with gitops.invocation_cache():
            self.assertEqual(gitops.default_branch(path), "trunk")
            git(path, "checkout", "-q", "-b", "other")
            self.assertEqual(gitops.default_branch(path), "other")

    def test_outside_a_repo(self):
        self.assertIsNone(gitops.repo_root(self.plain))
        self.assertEqual(gitops.common_dir(self.plain), "")
        self.assertIsNone(gitops.repo_root(os.path.join(self.tmp, "nope")))
