"""``pm orient`` says when the repository's git folder can't be written
(pmtool/git_writable.py; docs/hosts.md, "Codex: a PM needs .git
writable").

A host sandbox (Codex's workspace-write) keeps ``.git`` read-only; here a
temp repository's ``.git`` is made read-only with ``chmod`` instead, and
its mode is restored in cleanup."""

import os
import stat
import unittest

from pmtool import git_writable
from tests.test_cli import CLITestCase, git

ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def listing(folder):
    return sorted(os.listdir(folder))


@unittest.skipIf(ROOT, "root writes a read-only folder anyway")
class GitFolderWritableTest(CLITestCase):

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("repo")
        self.git_dir = os.path.join(self.repo, ".git")
        self.ok("-p", "demo", "project", "set", "--goal", "ship")

    def lock(self, path):
        mode = stat.S_IMODE(os.stat(path).st_mode)
        os.chmod(path, 0o555)
        self.addCleanup(os.chmod, path, mode)

    def test_a_writable_repository_says_nothing_and_leaves_nothing(self):
        before = listing(self.git_dir)
        d = self.j("-p", "demo", "--repo", self.repo, "orient")
        self.assertIsNone(d["git_not_writable"])
        text = self.ok("-p", "demo", "--repo", self.repo, "orient")
        self.assertNotIn("can't write", text)
        self.assertEqual(listing(self.git_dir), before)

    def test_a_read_only_git_folder_is_named_with_the_fix(self):
        self.lock(self.git_dir)
        d = self.j("-p", "demo", "--repo", self.repo, "orient")
        got = d["git_not_writable"]
        self.assertEqual(got["path"], os.path.realpath(self.git_dir))
        self.assertTrue(got["reason"])
        msg = got["message"]
        self.assertNotIn("\n", msg)
        for words in ("pm can't write this repository's git folder",
                      "host sandbox", "worktrees, commits, review and merge",
                      "restart the session with .git writable",
                      "never work in clones"):
            self.assertIn(words, msg)
        # The orient step still works: the rest of the answer is there.
        self.assertEqual(d["project"]["name"], "demo")
        text = self.ok("-p", "demo", "--repo", self.repo, "orient")
        line = [x for x in text.splitlines() if "can't write" in x]
        self.assertEqual(len(line), 1, text)
        self.assertIn(os.path.realpath(self.git_dir), line[0])
        # No file was left in the git folder by the check.
        os.chmod(self.git_dir, 0o755)
        self.assertFalse([n for n in listing(self.git_dir)
                          if n.startswith(git_writable.PREFIX)])

    def test_from_a_worktree_the_common_git_folder_is_checked(self):
        wt = os.path.join(self.tmp, "wt")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/x")
        self.assertIsNone(self.j("-p", "demo", "--repo", wt,
                                 "orient")["git_not_writable"])
        self.lock(self.git_dir)
        got = self.j("-p", "demo", "--repo", wt, "orient")["git_not_writable"]
        self.assertEqual(got["path"], os.path.realpath(self.git_dir))

    def test_the_cause_names_codex_in_a_codex_session(self):
        self.lock(self.git_dir)
        got = git_writable.check(self.repo, environ={"CODEX_THREAD_ID": "t1"})
        self.assertEqual(got["host"], "codex")
        self.assertIn("Codex's workspace-write sandbox keeps .git read-only",
                      got["message"])
        other = git_writable.check(self.repo, environ={})
        self.assertIsNone(other["host"])
        self.assertIn("the likely cause is a host sandbox", other["message"])

    def test_probe(self):
        self.assertIsNone(git_writable.probe(self.git_dir))
        self.lock(self.git_dir)
        self.assertTrue(git_writable.probe(self.git_dir))

    def test_a_plain_folder_has_no_check(self):
        d = self.j("-p", "demo", "orient")
        self.assertIsNone(d["git"])
        self.assertIsNone(d["git_not_writable"])


if __name__ == "__main__":
    unittest.main()
